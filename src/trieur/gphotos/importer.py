"""Import of Google Takeout exports into the ``gp_*`` tables (read-only on the exports).

An import gathers every archive or folder of one account and treats them as a single
tree. When all of them were already imported (same fingerprints) nothing happens;
otherwise the whole set is imported again as a new import, and cloud items keep their
identity through their Google Photos URL. Items missing from a complete export become
"gone" and leave every deletion list.
"""

from __future__ import annotations

import hashlib
import json
import posixpath
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from trieur.core.config import data_dir
from trieur.core.events import (
    ControlToken,
    EventSink,
    LogEvent,
    Phase,
    PhaseEvent,
    Progress,
    null_sink,
)
from trieur.core.store import now_iso
from trieur.gphotos import sidecar as sc
from trieur.gphotos.db import GPStore
from trieur.gphotos.models import AssocState, CloudState, FileRole, is_media_ext
from trieur.gphotos.takeout import (
    Entry,
    TakeoutError,
    TakeoutSource,
    in_products,
    photos_products,
    strip_product,
)


class ImportRefused(Exception):
    """The import would mix accounts or cannot be read: nothing was written."""


@dataclass
class ImportResult:
    import_id: int | None
    skipped: bool = False
    counters: dict[str, int] = field(default_factory=dict)
    messages: list[str] = field(default_factory=list)


def metadata_dir() -> Path:
    return data_dir() / "gphotos" / "metadata"


def metadata_copy_path(account_id: int, ckey: str) -> Path:
    digest = hashlib.sha256(ckey.encode("utf-8")).hexdigest()
    return metadata_dir() / str(account_id) / digest[:2] / f"{digest}.json"


@dataclass
class _Media:
    key: int
    source: int
    entry: Entry
    rel: str
    folder: str
    name: str


@dataclass
class _Json:
    key: int
    source: int
    entry: Entry
    rel: str
    folder: str
    name: str
    data: sc.SidecarData


def import_takeout(gp: GPStore, email: str, sources: Sequence[str],
                   edited_suffixes: Sequence[str], token: ControlToken | None = None,
                   sink: EventSink = null_sink, full_export: bool = True,
                   viewers: Sequence[str] = ()) -> ImportResult:
    """*viewers*: accounts that see this one's photos through partner sharing."""
    token = token or ControlToken()
    account_id = gp.ensure_account(email)
    if not sources:
        raise ImportRefused("Aucune source Takeout pour ce compte.")
    sink(PhaseEvent(Phase.SCAN, f"Lecture des exports Takeout de {email}"))
    opened: list[TakeoutSource] = []
    try:
        for i, s in enumerate(sources):
            try:
                opened.append(TakeoutSource(s, i))
            except TakeoutError as exc:
                raise ImportRefused(str(exc)) from exc
        listings: list[list[Entry]] = []
        progress = Progress(sink, Phase.SCAN)
        for src in opened:
            token.checkpoint()
            try:
                entries = list(src.entries())
            except TakeoutError as exc:
                raise ImportRefused(str(exc)) from exc
            listings.append(entries)
            progress.advance(len(entries), current=src.path)
        fingerprints = [src.fingerprint(lst) for src, lst in zip(opened, listings, strict=True)]
        known = {r[0] for r in gp.all("SELECT fingerprint FROM gp_archive WHERE account_id=?",
                                      (account_id,))}
        if all(fp in known for fp in fingerprints):
            sink(LogEvent("info", "Exports déjà importés : rien à faire."))
            return ImportResult(None, skipped=True,
                                messages=["Exports déjà importés : rien à faire."])
        viewer_ids = sorted(gp.ensure_account(v) for v in viewers)
        return _import(gp, account_id, email, opened, listings, fingerprints, edited_suffixes,
                       token, sink, full_export, viewer_ids)
    finally:
        for src in opened:
            src.close()


def _import(gp: GPStore, account_id: int, email: str, opened: list[TakeoutSource],
            listings: list[list[Entry]], fingerprints: list[str],
            edited_suffixes: Sequence[str], token: ControlToken, sink: EventSink,
            full_export: bool, viewer_ids: Sequence[int] = ()) -> ImportResult:
    counters: dict[str, int] = {}

    def bump(k: str, n: int = 1) -> None:
        counters[k] = counters.get(k, 0) + n

    everything = [e for lst in listings for e in lst]
    products = photos_products(everything)
    kept = [e for e in everything if in_products(e.inner_path, products)]
    _prefix, rel_map = strip_product([e.inner_path for e in kept], products)
    medias: list[_Media] = []
    raw_jsons: list[tuple[Entry, str]] = []
    for e in kept:
        rel = rel_map[e.inner_path]
        folder, name = posixpath.split(rel)
        if name.lower().endswith(".json"):
            raw_jsons.append((e, rel))
        elif is_media_ext(e.ext):
            medias.append(_Media(len(medias), e.source_index, e, rel, folder, name))
        else:
            bump("ignored_files")
    # read and parse every JSON (small files)
    sink(PhaseEvent(Phase.METADATA, "Analyse des métadonnées JSON"))
    progress = Progress(sink, Phase.METADATA, total=len(raw_jsons))
    jsons: list[_Json] = []
    for e, rel in raw_jsons:
        token.checkpoint()
        folder, name = posixpath.split(rel)
        try:
            data = sc.parse(opened[e.source_index].read_bytes(e.inner_path, 8 << 20))
        except (OSError, TakeoutError) as exc:
            data = sc.SidecarData("invalid", raw=f"<illisible: {exc}>")
        jsons.append(_Json(len(jsons), e.source_index, e, rel, folder, name, data))
        progress.advance(current=rel)
    # account isolation: refuse URLs owned by another account
    urls = {j.data.url for j in jsons if j.data.url}
    if urls:
        foreign: set[str] = set()
        url_list = sorted(urls)
        for i in range(0, len(url_list), 500):
            chunk = url_list[i : i + 500]
            q = ",".join("?" * len(chunk))
            skip = (f" AND account_id NOT IN ({','.join('?' * len(viewer_ids))})"
                    if viewer_ids else "")
            for r in gp.all(f"SELECT url FROM gp_cloud_item WHERE account_id<>? AND "
                            f"state='present'{skip} AND url IN ({q})",
                            [account_id, *viewer_ids, *chunk]):
                foreign.add(r[0])
        if foreign:
            raise ImportRefused(
                f"Cet export contient {len(foreign)} élément(s) déjà rattaché(s) à un autre "
                f"compte Google : import refusé pour {email}.")
    # association, folder by folder
    by_folder_m: dict[str, list[_Media]] = {}
    by_folder_j: dict[str, list[_Json]] = {}
    for m in medias:
        by_folder_m.setdefault(m.folder, []).append(m)
    for j in jsons:
        by_folder_j.setdefault(j.folder, []).append(j)
    album_folders = {f for f, js in by_folder_j.items() if any(j.data.is_album_meta for j in js)}
    assoc: dict[int, sc.Association] = {}
    for folder, ms in by_folder_m.items():
        refs = [sc.MediaRef(m.key, m.name) for m in ms]
        jrefs = [sc.JsonRef(j.key, j.name, j.data.title, j.data.parse_state == "ok",
                            j.data.is_album_meta) for j in by_folder_j.get(folder, [])]
        for a in sc.associate(refs, jrefs, edited_suffixes):
            assoc[a.media_key] = a
    # write
    sink(PhaseEvent(Phase.PLAN, "Enregistrement de l'inventaire cloud"))
    with gp.tx() as c:
        import_id = int(c.execute(
            "INSERT INTO gp_takeout_import(account_id,started) VALUES(?,?)",
            (account_id, now_iso())).lastrowid or 0)
        archive_ids: list[int] = []
        for src, fp in zip(opened, fingerprints, strict=True):
            archive_ids.append(int(c.execute(
                "INSERT INTO gp_archive(import_id,account_id,path,kind,size,fingerprint) "
                "VALUES(?,?,?,?,?,?)",
                (import_id, account_id, src.path, src.kind, src.size, fp)).lastrowid or 0))
    previous_sha = _previous_hashes(gp, account_id, import_id)
    json_ids: dict[int, int] = {}
    rows: list[tuple[Any, ...]] = []
    for j in jsons:
        d = j.data
        rows.append((import_id, archive_ids[j.source], j.entry.inner_path, j.folder, j.name,
                     d.raw, d.parse_state, d.title, d.taken_ts, d.created_ts, d.description,
                     d.lat, d.lon, d.url, d.origin, int(d.is_album_meta)))
    with gp.tx() as c:
        for vals, j in zip(rows, jsons, strict=True):
            json_ids[j.key] = int(c.execute(
                "INSERT INTO gp_sidecar(import_id,archive_id,inner_path,folder,name,raw,"
                "parse_state,title,taken_ts,created_ts,description,lat,lon,url,origin,"
                "is_album_meta) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", vals).lastrowid or 0)
    jsons_by_key = {j.key: j for j in jsons}
    # cloud items
    item_ids: dict[str, int] = {}
    item_json: dict[str, _Json] = {}
    item_flags: dict[str, set[str]] = {}

    def ckey_for(m: _Media, a: sc.Association) -> str:
        if a.state == AssocState.OK and a.json_key is not None:
            j = jsons_by_key[a.json_key]
            if j.data.url:
                return j.data.url
            return f"nourl:{j.folder}/{j.data.title}".casefold()
        return f"file:{m.rel}".casefold()

    export_rows: list[tuple[Any, ...]] = []
    media_ckeys: list[str] = []
    for m in medias:
        a = assoc.get(m.key) or sc.Association(m.key, None, AssocState.NO_JSON)
        ck = ckey_for(m, a)
        media_ckeys.append(ck)
        flags = item_flags.setdefault(ck, set())
        if a.state != AssocState.OK:
            flags.add(str(a.state))
        if a.json_key is not None and a.state == AssocState.OK:
            item_json.setdefault(ck, jsons_by_key[a.json_key])
        bump(f"assoc_{a.state}")
        bump(f"role_{a.role}")
    with gp.tx() as c:
        for ck in dict.fromkeys(media_ckeys):
            ij = item_json.get(ck)
            url = ij.data.url if ij else ""
            title = ij.data.title if ij else ""
            taken = ij.data.taken_ts if ij else None
            flag_text = ",".join(sorted(item_flags.get(ck, set())))
            row = c.execute("SELECT item_id FROM gp_cloud_item WHERE account_id=? AND ckey=?",
                            (account_id, ck)).fetchone()
            if row is None:
                item_ids[ck] = int(c.execute(
                    "INSERT INTO gp_cloud_item(account_id,ckey,url,title,taken_ts,first_import,"
                    "last_import,state,flags) VALUES(?,?,?,?,?,?,?,?,?)",
                    (account_id, ck, url, title, taken, import_id, import_id,
                     str(CloudState.PRESENT), flag_text)).lastrowid or 0)
                bump("items_new")
            else:
                item_ids[ck] = int(row[0])
                c.execute("UPDATE gp_cloud_item SET last_import=?, url=?, title=?, taken_ts=?, "
                          "flags=?, state=CASE WHEN state IN ('gone') THEN 'present' "
                          "ELSE state END WHERE item_id=?",
                          (import_id, url, title, taken, flag_text, item_ids[ck]))
                bump("items_known")
        for m, ck in zip(medias, media_ckeys, strict=True):
            a = assoc.get(m.key) or sc.Association(m.key, None, AssocState.NO_JSON)
            jid = json_ids.get(a.json_key) if a.json_key is not None else None
            prev = previous_sha.get((m.entry.inner_path, m.entry.size, m.entry.crc), "")
            export_rows.append((
                import_id, archive_ids[m.source], m.entry.inner_path, m.folder, m.name,
                m.entry.ext, m.entry.size, m.entry.crc, prev, str(a.role), jid, str(a.state),
                item_ids[ck], int(m.folder in album_folders)))
        c.executemany(
            "INSERT INTO gp_export_file(import_id,archive_id,inner_path,folder,name,ext,size,"
            "crc,sha256,role,json_id,assoc_state,item_id,in_album) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", export_rows)
        for m, ck in zip(medias, media_ckeys, strict=True):
            if m.folder in album_folders:
                c.execute("INSERT OR IGNORE INTO gp_album_entry(item_id,album) VALUES(?,?)",
                          (item_ids[ck], posixpath.basename(m.folder) or m.folder))
    # preserved metadata: one copy of the JSON per cloud item, per account
    written = 0
    archived: list[tuple[str, int]] = []
    made: set[Path] = set()

    def flush() -> None:
        with gp.tx() as c:
            c.executemany("UPDATE gp_sidecar SET archived_path=? WHERE json_id=?", archived)
        archived.clear()

    for ck, j in item_json.items():
        target = metadata_copy_path(account_id, ck)
        if target.parent not in made:
            target.parent.mkdir(parents=True, exist_ok=True)
            made.add(target.parent)
        target.write_text(j.data.raw, encoding="utf-8")
        written += 1
        archived.append((str(target), json_ids[j.key]))
        if len(archived) >= 1000:
            flush()
    flush()
    counters["metadata_copies"] = written
    counters["media_files"] = len(medias)
    counters["json_files"] = len(jsons)
    counters["albums"] = len(album_folders)
    counters["items"] = len(item_ids)
    if full_export:
        with gp.tx() as c:
            cur = c.execute(
                "UPDATE gp_cloud_item SET state=? WHERE account_id=? AND last_import<? "
                "AND state=?", (str(CloudState.GONE), account_id, import_id,
                                str(CloudState.PRESENT)))
            counters["items_gone"] = cur.rowcount
    with gp.tx() as c:
        c.execute("UPDATE gp_takeout_import SET finished=?, state='done', counters_json=? "
                  "WHERE import_id=?", (now_iso(), json.dumps(counters), import_id))
    sink(LogEvent("info", f"Import Takeout terminé pour {email}"))
    return ImportResult(import_id, counters=counters)


def _previous_hashes(gp: GPStore, account_id: int, import_id: int,
                     ) -> dict[tuple[str, int, int], str]:
    out: dict[tuple[str, int, int], str] = {}
    for r in gp.all("SELECT e.inner_path, e.size, e.crc, e.sha256 FROM gp_export_file e "
                    "JOIN gp_takeout_import i ON i.import_id=e.import_id "
                    "WHERE i.account_id=? AND e.import_id<>? AND e.sha256<>''",
                    (account_id, import_id)):
        out[(r[0], int(r[1]), int(r[2]))] = r[3]
    return out


def current_exports_sql(alias: str = "e") -> str:
    """SQL condition keeping the export files of the latest import of each item."""
    return (f"{alias}.import_id = (SELECT ci.last_import FROM gp_cloud_item ci "
            f"WHERE ci.item_id={alias}.item_id)")


def role_of(value: str) -> FileRole:
    return FileRole(value)
