"""Import of cloud items missing locally into the permanent library.

The operation is a regular sort in Copy mode whose source is a staging copy of the
exported files: the sorting engine's executor copies, verifies by SHA-256 after
writing, never overwrites, and records the run in the sort history, where it can be
undone like any copy. Date order: EXIF, then the Takeout capture date
(``photoTakenTime``), then embedded video metadata, other metadata, file dates.
"""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime

from trieur.core import paths
from trieur.core.api import Engine
from trieur.core.config import Config
from trieur.core.events import ControlToken, EventSink, LogEvent, Phase, PhaseEvent, null_sink
from trieur.core.models import DateSource, Mode
from trieur.core.store import ItemQuery
from trieur.gphotos import staging
from trieur.gphotos.db import GPStore
from trieur.gphotos.importer import current_exports_sql
from trieur.gphotos.matching import SourceCache
from trieur.gphotos.models import Decision
from trieur.gphotos.takeout import TakeoutError

KEEP_SOURCES = frozenset({DateSource.EXIF_ORIGINAL.value, DateSource.EXIF_CREATE.value,
                          DateSource.MANUAL.value})


@dataclass
class RecoveryResult:
    preview_run: str = ""
    execution_run: str = ""
    staged: int = 0
    takeout_dated: int = 0
    copied: int = 0
    already_present: int = 0
    failed: int = 0
    messages: list[str] = field(default_factory=list)


def recover_missing(engine: Engine, gp: GPStore, item_ids: Sequence[int], sort_cfg: Config,
                    destination: str, token: ControlToken | None = None,
                    sink: EventSink = null_sink) -> RecoveryResult:
    token = token or ControlToken()
    res = RecoveryResult()
    if not item_ids:
        return res
    q = ",".join("?" * len(item_ids))
    rows = gp.all(f"SELECT e.*, ci.taken_ts FROM gp_export_file e JOIN gp_cloud_item ci ON "
                  f"ci.item_id=e.item_id WHERE e.item_id IN ({q}) AND "
                  f"{current_exports_sql('e')} ORDER BY e.item_id, e.export_id", list(item_ids))
    sink(PhaseEvent(Phase.SCAN, "Préparation des fichiers à importer"))
    stage = staging.new_dir()
    sources = SourceCache(gp)
    taken_by_name: dict[str, int] = {}
    seen: set[tuple[int, str]] = set()
    try:
        for r in rows:
            token.checkpoint()
            key = (int(r["item_id"]), r["sha256"] or r["inner_path"])
            if key in seen:  # same file listed in a year folder and in albums
                continue
            seen.add(key)
            try:
                src = sources.get(int(r["archive_id"]))
                p = staging.extract(src, r["inner_path"], stage, r["name"])
            except (OSError, TakeoutError, staging.StagingError) as exc:
                res.failed += 1
                res.messages.append(f"{r['name']} : {exc}")
                continue
            res.staged += 1
            if r["taken_ts"]:
                taken_by_name[paths.key(str(p))] = int(r["taken_ts"])
        sources.close()
        if not res.staged:
            return res
        cfg = sort_cfg.copy(sources=[str(stage)], destination=destination, excluded_dirs=[],
                            exclude_patterns=[])
        run_id, _stats = engine.preview(cfg, token, sink)
        res.preview_run = run_id
        manual: dict[datetime, list[int]] = {}
        total = engine.count_items(run_id)
        for item in engine.items(run_id, ItemQuery(), 0, max(1, total)):
            if item.date_source in KEEP_SOURCES:
                continue
            ts = taken_by_name.get(paths.key(item.path))
            if ts is None:
                continue
            when = datetime.fromtimestamp(ts)  # Takeout stores UTC: shown in local time
            manual.setdefault(when, []).append(item.item_id)
        for when, ids in manual.items():
            engine.set_manual_date(run_id, ids, when)
            res.takeout_dated += len(ids)
        sink(LogEvent("info", f"{res.takeout_dated} fichier(s) datés par Google Takeout"))
        exec_id = engine.execute(run_id, cfg, Mode.COPY, token, sink)
        res.execution_run = exec_id
        run = engine.run(exec_id)
        totals = json.loads(run.totals_json) if run is not None and run.totals_json else {}
        res.copied = int(totals.get("done", 0))
        res.already_present = int(totals.get("skipped", 0))
        res.failed += int(totals.get("failed", 0))
        with gp.tx() as c:
            for i in item_ids:
                c.execute("UPDATE gp_cloud_item SET decision=?, decision_at=datetime('now') "
                          "WHERE item_id=?", (str(Decision.IMPORT), i))
        return res
    finally:
        sources.close()
        staging.remove_tree(stage)
        if os.path.exists(stage):  # pragma: no cover - should never happen
            res.messages.append(f"dossier de transit non supprimé : {stage}")
