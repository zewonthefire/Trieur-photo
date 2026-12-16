"""Dry-run pipeline: scan, cache, ExifTool, dates, duplicates, plan.

Nothing here writes outside the application's state database: no destination
folder is created and source files are only opened for reading.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from typing import Any

from trieur.core import paths
from trieur.core.config import Config, validate
from trieur.core.dates import decide, settings_from
from trieur.core.duplicates import MTIME_TOLERANCE_NS, detect, index_destination
from trieur.core.events import (
    Cancelled,
    ControlToken,
    EventSink,
    LogEvent,
    Phase,
    PhaseEvent,
    Progress,
)
from trieur.core.exiftool import ExifToolPool, MetaResult
from trieur.core.models import MediaKind, Mode, RunState, Stats
from trieur.core.planner import assign
from trieur.core.scanner import Scanner
from trieur.core.store import Store, format_date

PoolFactory = Callable[[Config], ExifToolPool | None]


class ConfigError(ValueError):
    def __init__(self, errors: list[str]):
        super().__init__("\n".join(errors))
        self.errors = errors


def default_pool_factory(cfg: Config) -> ExifToolPool | None:
    return ExifToolPool(workers=cfg.workers(), batch_size=cfg.exiftool_batch_size)


def _insert_scan(store: Store, run_id: str, scanner: Scanner, token: ControlToken,
                 sink: EventSink) -> int:
    next_id = 1
    rows: list[dict[str, Any]] = []
    for batch in scanner.scan(token, sink):
        batch.sort(key=lambda f: paths.name_key(os.path.basename(f.path)))
        ids = {}
        for f in batch:
            ids[f.path] = next_id
            next_id += 1
        for f in batch:
            name = os.path.basename(f.path)
            parent = os.path.dirname(f.path)
            rows.append({
                "run_id": run_id, "item_id": ids[f.path], "path": f.path,
                "path_key": paths.key(f.path), "dir_key": paths.key(parent), "name": name,
                "stem_key": paths.name_key(paths.split_name(name)[0]), "ext": f.ext,
                "kind": f.kind.value, "size": f.size, "mtime_ns": f.mtime_ns,
                "offline": int(f.offline), "master_id": ids.get(f.master) if f.master else None,
            })
        if len(rows) >= 2000:
            store.insert_items(rows)
            rows = []
    store.insert_items(rows)
    for issue in scanner.stats.issues:
        sink(LogEvent("warning", issue.message, issue.path))
    return next_id - 1


def _read_metadata(store: Store, run_id: str, cfg: Config, pool: ExifToolPool | None,
                   token: ControlToken, sink: EventSink) -> dict[int, str]:
    """Make sure every media file and XMP sidecar has cached tags. Return read errors."""
    version = pool.version if pool is not None else ""
    total = store.conn.execute(
        "SELECT COUNT(*) FROM plan_items WHERE run_id=? AND offline=0 AND "
        "(kind<>'sidecar' OR ext='.xmp')", (run_id,)).fetchone()[0]
    progress = Progress(sink, Phase.METADATA, total=int(total))
    errors: dict[int, str] = {}
    last = -1
    while True:
        token.checkpoint()
        rows = store.conn.execute(
            "SELECT item_id, path, path_key, size, mtime_ns FROM plan_items WHERE run_id=? "
            "AND item_id>? AND offline=0 AND (kind<>'sidecar' OR ext='.xmp') "
            "ORDER BY item_id LIMIT 2000", (run_id, last)).fetchall()
        if not rows:
            break
        last = rows[-1]["item_id"]
        cached = store.cache_get_many([r["path_key"] for r in rows])
        todo: dict[str, Any] = {}
        hits = 0
        for r in rows:
            c = cached.get(r["path_key"])
            if (c is not None and c["tags_json"] and c["size"] == r["size"]
                    and abs(c["mtime_ns"] - r["mtime_ns"]) <= MTIME_TOLERANCE_NS
                    and c["tool_version"] == version):
                hits += 1
                continue
            todo[r["path"]] = r
        progress.advance(hits)
        if not todo:
            continue
        if pool is None:
            progress.advance(len(todo))
            continue

        def store_batch(results: list[MetaResult], todo: dict[str, Any] = todo) -> None:
            puts = []
            for res in results:
                r = todo[res.path]
                if res.tags is not None:
                    puts.append((r["path_key"], r["size"], r["mtime_ns"], version, res.tags))
                if res.error:
                    errors[r["item_id"]] = res.error
            store.cache_put_tags(puts)
            progress.advance(len(results), current=results[-1].path if results else "")

        for _ in pool.read(list(todo), token, on_batch=store_batch):
            pass
    return errors


_IMAGE_MIME_PREFIXES = ("image/", "application/")


def _resolve_dates(store: Store, run_id: str, cfg: Config, read_errors: dict[int, str],
                   token: ControlToken, sink: EventSink) -> None:
    settings = settings_from(cfg.min_year, cfg.video_timezone)
    total = store.conn.execute("SELECT COUNT(*) FROM plan_items WHERE run_id=? "
                               "AND kind<>'sidecar'", (run_id,)).fetchone()[0]
    progress = Progress(sink, Phase.DATES, total=int(total))
    last = -1
    while True:
        token.checkpoint()
        rows = store.conn.execute(
            "SELECT item_id, path, path_key, name, kind, size, mtime_ns, offline FROM plan_items "
            "WHERE run_id=? AND item_id>? AND kind<>'sidecar' ORDER BY item_id LIMIT 2000",
            (run_id, last)).fetchall()
        if not rows:
            break
        last = rows[-1]["item_id"]
        ids = [r["item_id"] for r in rows]
        q = ",".join("?" * len(ids))
        side = {s["master_id"]: s["path_key"] for s in store.conn.execute(
            f"SELECT master_id, path_key FROM plan_items WHERE run_id=? AND kind='sidecar' "
            f"AND ext='.xmp' AND master_id IN ({q}) ORDER BY item_id DESC", (run_id, *ids))}
        cached = store.cache_get_many([r["path_key"] for r in rows] + list(side.values()))
        updates: list[tuple[int, dict[str, Any]]] = []
        for r in rows:
            c = cached.get(r["path_key"])
            tags: dict[str, Any] = json.loads(c["tags_json"]) if c and c["tags_json"] else {}
            sc = cached.get(side.get(r["item_id"], ""))
            stags = json.loads(sc["tags_json"]) if sc and sc["tags_json"] else None
            d = decide(tags, r["name"], r["mtime_ns"] / 1e9, settings, stags)
            warnings = list(d.warnings)
            err = read_errors.get(r["item_id"]) or str(tags.get("ExifTool:Error", "") or "")
            if err:
                warnings.append(f"Métadonnées illisibles : {err}")
            mime = str(tags.get("File:MIMEType", ""))
            if (r["kind"] == MediaKind.PHOTO.value and mime
                    and not mime.startswith(_IMAGE_MIME_PREFIXES)):
                warnings.append(f"Contenu inattendu ({mime})")
            if r["offline"]:
                warnings.append("Fichier en ligne uniquement (OneDrive)")
            if r["size"] == 0:
                warnings.append("Fichier vide")
            date_text = format_date(d.date)
            updates.append((r["item_id"], {
                "date": date_text, "date_source": d.source.value,
                "reliability": int(d.reliability), "date_field": d.field,
                "raw_value": d.raw_value, "date_offset": d.offset, "time_known": int(d.time_known),
                "rejected_json": json.dumps([[x.field, x.value, x.reason] for x in d.rejected],
                                            ensure_ascii=False),
                "auto_date": date_text, "auto_source": d.source.value,
                "auto_reliability": int(d.reliability), "auto_field": d.field,
                "make": _txt(tags, "Make"), "model": _txt(tags, "Model"),
                "width": _int(tags, "ImageWidth"), "height": _int(tags, "ImageHeight"),
                "file_type": _txt(tags, "FileType"), "warnings": " | ".join(warnings),
            }))
        store.update_items(run_id, updates)
        progress.advance(len(rows))


def _pick(tags: dict[str, Any], tag: str) -> Any:
    for k, v in tags.items():
        if k.split(":", 1)[-1] == tag:
            return v
    return None


def _txt(tags: dict[str, Any], tag: str) -> str:
    v = _pick(tags, tag)
    return str(v).strip() if v is not None else ""


def _int(tags: dict[str, Any], tag: str) -> int:
    v = _pick(tags, tag)
    try:
        return int(str(v).split()[0]) if v is not None else 0
    except (ValueError, IndexError):
        return 0


def run_preview(store: Store, cfg: Config, token: ControlToken | None = None,
                sink: EventSink | None = None,
                pool_factory: PoolFactory = default_pool_factory) -> tuple[str, Stats]:
    """Full dry run. Returns the run id and the dashboard statistics."""
    token = token or ControlToken()
    sink = sink or (lambda _e: None)
    validation = validate(cfg)
    if not validation.ok:
        raise ConfigError(validation.errors)
    run_id = store.create_run(Mode.DRY_RUN, cfg.to_json(), cfg.fingerprint())
    pool: ExifToolPool | None = None
    try:
        sink(PhaseEvent(Phase.SCAN, "Analyse des dossiers"))
        scanner = Scanner(cfg)
        n = _insert_scan(store, run_id, scanner, token, sink)
        sink(LogEvent("info", f"{n} fichiers trouvés"))
        sink(PhaseEvent(Phase.METADATA, "Lecture des métadonnées"))
        pool = pool_factory(cfg)
        errors = _read_metadata(store, run_id, cfg, pool, token, sink)
        if pool is not None:
            pool.close()
        sink(PhaseEvent(Phase.DATES, "Détermination des dates"))
        _resolve_dates(store, run_id, cfg, errors, token, sink)
        sink(PhaseEvent(Phase.HASH, "Recherche des doublons"))
        index_destination(store, run_id, cfg.destination, token)
        detect(store, run_id, token, sink, cfg.hash_workers)
        sink(PhaseEvent(Phase.PLAN, "Calcul du plan"))
        stats = assign(store, run_id, cfg)
        store.set_run_state(run_id, RunState.COMPLETED, _stats_dict(stats))
        sink(PhaseEvent(Phase.DONE, "Aperçu terminé"))
        return run_id, stats
    except Cancelled:
        store.set_run_state(run_id, RunState.CANCELLED)
        raise
    except BaseException:
        store.set_run_state(run_id, RunState.FAILED)
        raise
    finally:
        if pool is not None:
            pool.close()


def _stats_dict(stats: Stats) -> dict[str, int]:
    from dataclasses import asdict

    return {k: int(v) for k, v in asdict(stats).items()}
