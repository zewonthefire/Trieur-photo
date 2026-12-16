"""Plan computation from stored facts: duplicate roles, actions, destinations, stats.

``assign`` only reads facts already in the store (dates, hashes, destination index),
so it can be re-run instantly after the user excludes a file or corrects a date.
The result is deterministic: the same facts always give the same plan.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from trieur.core import paths
from trieur.core.config import DUPLICATES_DIR, UNKNOWN_DATE_DIR, Config
from trieur.core.models import (
    Action,
    DateSource,
    DuplicatePolicy,
    DuplicateStatus,
    Hierarchy,
    Reliability,
    Stats,
    TreeNode,
)
from trieur.core.store import Store, parse_date

_METADATA_SOURCES = (DateSource.EXIF_ORIGINAL.value, DateSource.EXIF_CREATE.value,
                     DateSource.XMP_IPTC.value, DateSource.VIDEO.value)


def folder_for(cfg: Config, date_text: str | None, reliability: int, duplicate: bool = False,
               ) -> str:
    """Destination folder of a file (display form)."""
    base = cfg.destination
    if duplicate:
        base = os.path.join(base, DUPLICATES_DIR)
    dt = parse_date(date_text)
    if dt is None or reliability < int(cfg.min_reliability):
        return os.path.join(base, UNKNOWN_DATE_DIR)
    year = f"{dt.year:04d}"
    if duplicate:
        return os.path.join(base, year, f"{dt.month:02d}")
    if cfg.hierarchy == Hierarchy.YEAR_MONTH_DAY:
        return os.path.join(base, year, f"{dt.month:02d}", f"{dt.day:02d}")
    if cfg.hierarchy == Hierarchy.YEAR_MONTH_NAME:
        return os.path.join(base, year, cfg.month_folder(dt.month))
    return os.path.join(base, year, f"{dt.month:02d}")


def _pages(store: Store, run_id: str, columns: str, where: str,
           page: int = 5000) -> Iterator[list[Any]]:
    last = -1
    while True:
        rows = store.conn.execute(
            f"SELECT {columns} FROM plan_items WHERE run_id=? AND item_id>? AND ({where}) "
            f"ORDER BY item_id LIMIT ?", (run_id, last, page)).fetchall()
        if not rows:
            return
        last = rows[-1]["item_id"]
        yield rows


def _assign_roles(store: Store, run_id: str) -> None:
    """Duplicate status of every media file from the stored SHA-256 values."""
    c = store.conn
    with store.tx() as tx:
        tx.execute("UPDATE plan_items SET dup_status='unique', dup_group='', variant=0 "
                   "WHERE run_id=?", (run_id,))
    in_dest = {r[0] for r in c.execute(
        "SELECT DISTINCT sha256 FROM dest_index WHERE run_id=? AND sha256<>''", (run_id,))}
    rows = c.execute(
        "SELECT item_id, sha256, reliability, length(path) AS plen, path_key FROM plan_items "
        "WHERE run_id=? AND sha256<>'' AND kind<>'sidecar' AND manual_excluded=0 "
        "AND error='' AND offline=0 ORDER BY sha256", (run_id,)).fetchall()
    updates: list[tuple[int, dict[str, Any]]] = []
    i = 0
    while i < len(rows):
        j = i
        while j < len(rows) and rows[j]["sha256"] == rows[i]["sha256"]:
            j += 1
        group = rows[i:j]
        sha = group[0]["sha256"]
        tag = sha[:12]
        if sha in in_dest:
            updates += [(r["item_id"], {"dup_status": DuplicateStatus.IN_DESTINATION.value,
                                        "dup_group": tag}) for r in group]
        elif len(group) > 1:
            ordered = sorted(group, key=lambda r: (-r["reliability"], r["plen"], r["path_key"]))
            updates.append((ordered[0]["item_id"], {
                "dup_status": DuplicateStatus.ORIGINAL.value, "dup_group": tag}))
            updates += [(r["item_id"], {"dup_status": DuplicateStatus.IDENTICAL.value,
                                        "dup_group": tag}) for r in ordered[1:]]
        i = j
    store.update_items(run_id, updates)
    _mark_variants(store, run_id)


def _mark_variants(store: Store, run_id: str) -> None:
    """Same second, same camera, same dimensions, different content: flag only."""
    c = store.conn
    q = ",".join("?" * len(_METADATA_SOURCES))
    groups = c.execute(
        f"SELECT date, make, model, width, height FROM plan_items WHERE run_id=? "
        f"AND kind<>'sidecar' AND date IS NOT NULL AND date_source IN ({q}) "
        f"AND (make<>'' OR model<>'' OR width>0) AND manual_excluded=0 "
        f"GROUP BY date, make, model, width, height HAVING COUNT(*)>1",
        (run_id, *_METADATA_SOURCES)).fetchall()
    ids: list[int] = []
    for g in groups:
        members = c.execute(
            f"SELECT item_id, size, sha256 FROM plan_items WHERE run_id=? AND kind<>'sidecar' "
            f"AND date=? AND make=? AND model=? AND width=? AND height=? "
            f"AND date_source IN ({q})",
            (run_id, g["date"], g["make"], g["model"], g["width"], g["height"],
             *_METADATA_SOURCES)).fetchall()
        contents = {m["sha256"] or f"size:{m['size']}:{m['item_id']}" for m in members}
        if len(contents) > 1:
            ids += [m["item_id"] for m in members]
    store.update_items(run_id, [(i, {"variant": 1}) for i in ids])


def _master_action(cfg: Config, row: Any) -> tuple[Action, bool]:
    """(action, goes to duplicates folder) for a media file."""
    if row["manual_excluded"]:
        return Action.EXCLUDED, False
    if row["error"]:
        return Action.ERROR, False
    if row["offline"] and cfg.skip_offline:
        return Action.SKIP_OFFLINE, False
    status = row["dup_status"]
    if status == DuplicateStatus.IN_DESTINATION.value:
        return Action.SKIP_PRESENT, False
    if status == DuplicateStatus.IDENTICAL.value:
        if cfg.duplicate_policy == DuplicatePolicy.SKIP_IDENTICAL:
            return Action.SKIP_DUPLICATE, False
        if cfg.duplicate_policy == DuplicatePolicy.SEPARATE_FOLDER:
            return Action.TRANSFER_DUPLICATE, True
    return Action.TRANSFER, False


def assign(store: Store, run_id: str, cfg: Config) -> Stats:
    """(Re)compute roles, actions and destinations of a whole plan."""
    _assign_roles(store, run_id)

    # Pass 1: action and destination folder of media files.
    updates: list[tuple[int, dict[str, Any]]] = []
    for page in _pages(store, run_id, "item_id, dir_key, stem_key, date, reliability, "
                       "manual_excluded, error, offline, dup_status", "kind<>'sidecar'"):
        for r in page:
            action, to_dups = _master_action(cfg, r)
            folder = ""
            if action in (Action.TRANSFER, Action.TRANSFER_DUPLICATE):
                folder = folder_for(cfg, r["date"], r["reliability"], to_dups)
                if paths.key(folder) == r["dir_key"]:
                    # Already in its folder (sorting in place, or a re-run): left as is.
                    action, folder = Action.SKIP_IN_PLACE, ""
            updates.append((r["item_id"], {
                "action": action.value, "dest_folder": folder,
                "folder_key": paths.key(folder) if folder else "",
                "group_key": f"{r['dir_key']}\x00{r['stem_key']}", "dest_path": "",
                "dest_key": "", "renamed": 0, "status": "planned"}))
        store.update_items(run_id, updates)
        updates = []

    # Sidecars follow their master; orphans stay in place.
    with store.tx() as tx:
        tx.execute(
            """UPDATE plan_items AS s SET
                 action = CASE
                   WHEN s.manual_excluded=1 THEN 'excluded'
                   WHEN s.error<>'' THEN 'error'
                   WHEN s.master_id IS NULL THEN 'skip_orphan'
                   ELSE (SELECT m.action FROM plan_items m
                         WHERE m.run_id=s.run_id AND m.item_id=s.master_id) END,
                 dest_folder = COALESCE((SELECT m.dest_folder FROM plan_items m
                         WHERE m.run_id=s.run_id AND m.item_id=s.master_id), ''),
                 folder_key = COALESCE((SELECT m.folder_key FROM plan_items m
                         WHERE m.run_id=s.run_id AND m.item_id=s.master_id), ''),
                 group_key = COALESCE((SELECT m.group_key FROM plan_items m
                         WHERE m.run_id=s.run_id AND m.item_id=s.master_id), ''),
                 dup_status = COALESCE((SELECT m.dup_status FROM plan_items m
                         WHERE m.run_id=s.run_id AND m.item_id=s.master_id), 'unique'),
                 dest_path='', dest_key='', renamed=0, status='planned'
               WHERE s.run_id=? AND s.kind='sidecar'""", (run_id,))
        tx.execute("UPDATE plan_items SET dest_folder='', folder_key='' WHERE run_id=? "
                   "AND action NOT IN ('transfer','transfer_duplicate')", (run_id,))

    _assign_names(store, run_id)
    return compute_stats(store, run_id, cfg)


def _assign_names(store: Store, run_id: str) -> None:
    """File names inside each destination folder, with _001 suffixes on conflicts."""
    masters_stem: dict[int, str] = {}
    updates: list[tuple[int, dict[str, Any]]] = []
    with store.reader() as rc:
        cur = rc.execute(
            "SELECT s.item_id, s.name, s.kind, s.folder_key, s.dest_folder, s.group_key, "
            "s.master_id, m.name AS master_name FROM plan_items s "
            "LEFT JOIN plan_items m ON m.run_id=s.run_id AND m.item_id=s.master_id "
            "WHERE s.run_id=? AND s.action IN ('transfer','transfer_duplicate') "
            "ORDER BY s.folder_key, s.group_key, s.kind='sidecar', s.name COLLATE NOCASE, "
            "s.item_id", (run_id,))
        folder = None
        reserved: set[str] = set()
        group_key = None
        group: list[Any] = []

        def flush_group() -> None:
            if not group:
                return
            n = 0
            while True:
                names = []
                for g in group:
                    stem = None
                    if g["kind"] == "sidecar" and g["master_name"]:
                        stem = paths.split_name(g["master_name"])[0]
                    elif g["kind"] != "sidecar":
                        stem = paths.split_name(g["name"])[0]
                    names.append(paths.numbered_name(g["name"], n, stem))
                keys = [paths.name_key(x) for x in names]
                if len(set(keys)) == len(keys) and not any(k in reserved for k in keys):
                    break
                n += 1
            for g, name, k in zip(group, names, keys, strict=True):
                reserved.add(k)
                dest = os.path.join(g["dest_folder"], name)
                updates.append((g["item_id"], {"dest_path": dest, "dest_key": paths.key(dest),
                                               "renamed": int(n > 0)}))
            group.clear()

        while True:
            rows = cur.fetchmany(2000)
            if not rows:
                break
            for r in rows:
                if r["folder_key"] != folder:
                    flush_group()
                    folder = r["folder_key"]
                    reserved = store.dest_names(run_id, folder)
                    group_key = None
                if r["group_key"] != group_key:
                    flush_group()
                    group_key = r["group_key"]
                group.append(r)
                if r["kind"] != "sidecar":
                    masters_stem[r["item_id"]] = r["name"]
            if len(updates) > 5000:
                store.update_items(run_id, updates)
                updates.clear()
        flush_group()
    store.update_items(run_id, updates)


def compute_stats(store: Store, run_id: str, cfg: Config) -> Stats:
    c = store.conn
    r = c.execute(
        """SELECT
             COUNT(*) AS total,
             SUM(kind='photo') AS photos, SUM(kind='video') AS videos,
             SUM(kind='sidecar') AS sidecars, COALESCE(SUM(size),0) AS bytes,
             SUM(kind<>'sidecar' AND date_source IN ('exif_datetimeoriginal','exif_createdate'))
               AS exif,
             SUM(kind<>'sidecar' AND date_source IN ('xmp_iptc','video_metadata','manual'))
               AS other,
             SUM(kind<>'sidecar' AND date_source='filename') AS fname,
             SUM(kind<>'sidecar' AND date_source='filesystem_mtime') AS fs,
             SUM(kind<>'sidecar' AND (date IS NULL OR reliability < ?)) AS undated,
             SUM(kind<>'sidecar' AND dup_status IN ('identical','in_destination')) AS dups,
             SUM(renamed=1) AS conflicts,
             SUM(error<>'') AS errors, SUM(warnings<>'') AS warnings,
             SUM(action='excluded') AS excluded,
             SUM(action IN ('transfer','transfer_duplicate')) AS transfer,
             COALESCE(SUM(CASE WHEN action IN ('transfer','transfer_duplicate')
                          THEN size ELSE 0 END),0) AS required
           FROM plan_items WHERE run_id=?""", (int(cfg.min_reliability), run_id)).fetchone()

    def n(k: str) -> int:
        return int(r[k] or 0)

    return Stats(
        total_files=n("total"), photos=n("photos"), videos=n("videos"), sidecars=n("sidecars"),
        total_bytes=n("bytes"), exif_dated=n("exif"), other_metadata_dated=n("other"),
        filename_dated=n("fname"), filesystem_dated=n("fs"), undated=n("undated"),
        duplicates=n("dups"), name_conflicts=n("conflicts"), errors=n("errors"),
        warnings=n("warnings"), excluded=n("excluded"), to_transfer=n("transfer"),
        required_bytes=n("required"))


@dataclass
class _Node:
    name: str
    path: str
    files: int = 0
    size: int = 0
    children: dict[str, _Node] | None = None


def destination_tree(store: Store, run_id: str, destination: str) -> TreeNode:
    """Proposed hierarchy with file counts and volume per folder."""
    root = _Node(os.path.basename(destination.rstrip("\\/")) or destination, destination,
                 children={})
    dest_norm = destination.rstrip("\\/")
    for row in store.conn.execute(
            "SELECT dest_folder, COUNT(*) AS n, SUM(size) AS s FROM plan_items "
            "WHERE run_id=? AND action IN ('transfer','transfer_duplicate') "
            "GROUP BY folder_key ORDER BY folder_key", (run_id,)):
        folder: str = row["dest_folder"]
        rel = folder[len(dest_norm):].lstrip("\\/") if paths.is_within(folder, dest_norm) \
            else folder
        node = root
        node.files += row["n"]
        node.size += row["s"] or 0
        acc = dest_norm
        for part in [p for p in rel.replace("\\", "/").split("/") if p]:
            acc = os.path.join(acc, part)
            assert node.children is not None
            child = node.children.get(part)
            if child is None:
                child = _Node(part, acc, children={})
                node.children[part] = child
            node = child
            node.files += row["n"]
            node.size += row["s"] or 0

    def freeze(nd: _Node) -> TreeNode:
        kids = tuple(freeze(ch) for _, ch in sorted((nd.children or {}).items()))
        return TreeNode(nd.path, nd.name, nd.files, nd.size, kids)

    return freeze(root)


def reliability_label(r: int) -> str:
    return {Reliability.HIGH: "Élevée", Reliability.GOOD: "Bonne", Reliability.MEDIUM: "Moyenne",
            Reliability.LOW: "Faible", Reliability.NONE: "Aucune"}.get(Reliability(r), "?")
