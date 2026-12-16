"""Public engine API used by the GUI and the CLI.

Every long operation accepts a :class:`ControlToken` (pause / cancel) and an event
sink. Nothing in this module writes user files itself: only the executor and the
undo module do, through :mod:`trieur.core.fsops`.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

from trieur.core import paths
from trieur.core.cleanup import CleanupResult, EmptyDir, find_empty_dirs, remove_empty_dirs
from trieur.core.config import Config, data_dir
from trieur.core.events import ControlToken, EventSink, Phase, PhaseEvent, null_sink
from trieur.core.models import (
    DateSource,
    Mode,
    PlanItem,
    Reliability,
    RunInfo,
    RunState,
    Stats,
    TreeNode,
)
from trieur.core.planner import assign, compute_stats, destination_tree
from trieur.core.preview import ConfigError, PoolFactory, default_pool_factory, run_preview
from trieur.core.reports import write_reports
from trieur.core.store import ItemQuery, Store, format_date, row_to_item

__all__ = [
    "CleanupResult", "ConfigError", "EmptyDir", "Engine", "ExecutionRefused",
    "InsufficientSpace", "ItemQuery", "PlanOutdated",
]

from trieur.core.executor import ExecutionRefused, InsufficientSpace, PlanOutdated


def exiftool_info() -> tuple[str, str] | None:
    """(path, version) of the ExifTool that will be used, or None if missing."""
    from trieur.core.exiftool import ExifToolError, exiftool_version, locate_exiftool

    try:
        exe = locate_exiftool()
        return exe, exiftool_version(exe)
    except (ExifToolError, OSError, ValueError):
        return None
    except Exception:  # noqa: BLE001 - subprocess failures of any kind mean "unusable"
        return None


class Engine:
    """Facade over the store, the preview pipeline, the executor and the reports."""

    def __init__(self, root: Path | None = None, pool_factory: PoolFactory = default_pool_factory):
        self.root = Path(root) if root else data_dir()
        self.root.mkdir(parents=True, exist_ok=True)
        self.store = Store(self.root / "state.db")
        self.pool_factory = pool_factory

    def close(self) -> None:
        self.store.close()

    @property
    def reports_root(self) -> Path:
        return self.root / "reports"

    def report_dir(self, run_id: str) -> Path:
        return self.reports_root / run_id

    # ------------------------------------------------------------------ preview
    def preview(self, cfg: Config, token: ControlToken | None = None,
                sink: EventSink = null_sink) -> tuple[str, Stats]:
        run_id, stats = run_preview(self.store, cfg, token, sink, self.pool_factory)
        self.write_reports(run_id, cfg)
        return run_id, stats

    def plan_is_current(self, run_id: str, cfg: Config) -> bool:
        run = self.store.get_run(run_id)
        return (run is not None and run.mode == Mode.DRY_RUN
                and run.state == RunState.COMPLETED and run.fingerprint == cfg.fingerprint())

    def stats(self, run_id: str) -> Stats:
        return compute_stats(self.store, run_id, self._run_config(run_id))

    def tree(self, run_id: str) -> TreeNode:
        cfg = self._run_config(run_id)
        return destination_tree(self.store, run_id, cfg.destination)

    def count_items(self, run_id: str, query: ItemQuery | None = None) -> int:
        return self.store.count_items(run_id, self._keyed(query))

    def items(self, run_id: str, query: ItemQuery, offset: int, limit: int) -> list[PlanItem]:
        return self.store.query_items(run_id, self._keyed(query) or ItemQuery(), offset, limit)

    def item_detail(self, run_id: str, item_id: int) -> dict[str, Any]:
        row = self.store.get_item(run_id, item_id)
        if row is None:
            raise KeyError(item_id)
        detail = dict(row)
        detail["rejected"] = json.loads(row["rejected_json"] or "[]")
        detail["item"] = row_to_item(row)
        group = []
        if row["dup_group"]:
            group = [dict(r) for r in self.store.conn.execute(
                "SELECT item_id, path, dup_status, action FROM plan_items "
                "WHERE run_id=? AND dup_group=? ORDER BY item_id", (run_id, row["dup_group"]))]
        detail["group"] = group
        detail["sidecars"] = [dict(r) for r in self.store.conn.execute(
            "SELECT item_id, path, action FROM plan_items WHERE run_id=? AND master_id=?",
            (run_id, item_id))]
        return detail

    def set_excluded(self, run_id: str, item_ids: list[int], excluded: bool) -> Stats:
        self._editable(run_id)
        self.store.update_items(run_id, [(i, {"manual_excluded": int(excluded)})
                                         for i in item_ids])
        return self._replan(run_id)

    def set_manual_date(self, run_id: str, item_ids: list[int], when: datetime | None) -> Stats:
        """Set (or clear with None) a manual capture date. Files are never modified."""
        self._editable(run_id)
        updates: list[tuple[int, dict[str, Any]]] = []
        for i in item_ids:
            if when is None:
                row = self.store.get_item(run_id, i)
                if row is None:
                    continue
                updates.append((i, {"date": row["auto_date"], "date_source": row["auto_source"],
                                    "reliability": row["auto_reliability"],
                                    "date_field": row["auto_field"], "manual_date": 0}))
            else:
                updates.append((i, {"date": format_date(when),
                                    "date_source": DateSource.MANUAL.value,
                                    "reliability": int(Reliability.HIGH),
                                    "date_field": "manuel", "manual_date": 1}))
        self.store.update_items(run_id, updates)
        return self._replan(run_id)

    def _replan(self, run_id: str) -> Stats:
        cfg = self._run_config(run_id)
        stats = assign(self.store, run_id, cfg)
        self.store.set_run_state(run_id, RunState.COMPLETED,
                                 {k: int(v) for k, v in asdict(stats).items()})
        return stats

    def _editable(self, run_id: str) -> None:
        run = self.store.get_run(run_id)
        if run is None or run.mode != Mode.DRY_RUN or run.state != RunState.COMPLETED:
            raise ExecutionRefused("Seul un aperçu terminé peut être modifié")

    # ------------------------------------------------------------------ execution
    def execute(self, preview_run: str, cfg: Config, mode: Mode,
                token: ControlToken | None = None, sink: EventSink = null_sink) -> str:
        """Copy or move according to a current preview. Returns the execution run id."""
        from trieur.core.executor import Executor, check_free_space

        token = token or ControlToken()
        if mode not in (Mode.COPY, Mode.MOVE):
            raise ExecutionRefused("Le mode Dry Run n'exécute rien")
        if not self.plan_is_current(preview_run, cfg):
            raise PlanOutdated("La configuration a changé : un nouvel aperçu est requis")
        run_id = self.store.create_run(mode, cfg.to_json(), cfg.fingerprint(), preview_run)
        rdir = self.report_dir(run_id)
        self.store.set_run_report_dir(run_id, str(rdir))
        self.store.copy_plan(preview_run, run_id)
        try:
            check_free_space(self.store, run_id, mode, cfg)
        except ExecutionRefused:
            self.store.set_run_state(run_id, RunState.FAILED)
            raise
        ex = Executor(self.store, run_id, cfg, mode, token, sink, rdir)
        ex.seed_journal()
        return self._finish(ex.run(), cfg)

    def resume(self, run_id: str, token: ControlToken | None = None,
               sink: EventSink = null_sink, retry_failed: bool = False) -> str:
        from trieur.core.executor import Executor

        run = self.store.get_run(run_id)
        if run is None:
            raise ExecutionRefused("Exécution inconnue")
        if run.mode == Mode.UNDO:
            return self.undo(run.parent_run, token, sink)
        if run.mode not in (Mode.COPY, Mode.MOVE):
            raise ExecutionRefused("Seules les copies et les déplacements se reprennent")
        if run.state == RunState.CLOSED:
            raise ExecutionRefused("Cette exécution a été clôturée")
        cfg = Config.from_json(run.config_json)
        self.store.set_run_state(run_id, RunState.RUNNING)
        ex = Executor(self.store, run_id, cfg, run.mode, token or ControlToken(), sink,
                      Path(run.report_dir))
        return self._finish(ex.run(retry_failed=retry_failed), cfg)

    def undo(self, run_id: str, token: ControlToken | None = None,
             sink: EventSink = null_sink) -> str:
        from trieur.core.undo import undo_run

        run = self.store.get_run(run_id)
        if run is None:
            raise ExecutionRefused("Exécution inconnue")
        cfg = Config.from_json(run.config_json)
        undo_id = self.store.create_run(Mode.UNDO, run.config_json, run.fingerprint, run_id)
        rdir = self.report_dir(undo_id)
        self.store.set_run_report_dir(undo_id, str(rdir))
        res = undo_run(self.store, run_id, undo_id, token or ControlToken(), sink, rdir)
        self.store.set_run_state(undo_id, res.state, res.totals())
        self._undo_report(undo_id, rdir, cfg)
        return undo_id

    def close_run(self, run_id: str) -> int:
        from trieur.core.executor import close_run

        return close_run(self.store, run_id)

    def unfinished_runs(self) -> list[RunInfo]:
        """Copies or moves that stopped before the end (crash, cancel, disk full)."""
        out = []
        for st in (RunState.RUNNING, RunState.INTERRUPTED, RunState.CANCELLED):
            out += [r for r in self.store.runs_in_state(st)
                    if r.mode in (Mode.COPY, Mode.MOVE)]
        return out

    def mark_crashed_runs(self) -> list[RunInfo]:
        """At start-up, runs still marked RUNNING were interrupted by a crash."""
        crashed = [r for r in self.store.runs_in_state(RunState.RUNNING)]
        for r in crashed:
            self.store.set_run_state(r.run_id, RunState.INTERRUPTED)
        return crashed

    def _finish(self, res: Any, cfg: Config) -> str:
        totals = res.totals()
        self.store.set_run_state(res.run_id, res.state, totals)
        self.write_reports(res.run_id, cfg)
        return str(res.run_id)

    # ------------------------------------------------------------------ history & reports
    def history(self, limit: int = 500) -> list[RunInfo]:
        return self.store.list_runs(limit)

    def run(self, run_id: str) -> RunInfo | None:
        return self.store.get_run(run_id)

    def write_reports(self, run_id: str, cfg: Config | None = None) -> dict[str, str]:
        cfg = cfg or self._run_config(run_id)
        rdir = self.report_dir(run_id)
        out = write_reports(self.store, run_id, rdir, cfg.csv_separator, cfg.html_report)
        self.store.set_run_report_dir(run_id, str(rdir))
        return out

    def _undo_report(self, undo_id: str, rdir: Path, cfg: Config) -> None:
        import csv

        rdir.mkdir(parents=True, exist_ok=True)
        with open(rdir / "rapport.csv", "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f, delimiter=cfg.csv_separator)
            w.writerow(["Fichier en destination", "Emplacement d'origine", "État", "Message"])
            for j in self.store.journal_rows(undo_id):
                w.writerow([j["src"], j["dst"], j["state"], j["error"]])

    def _run_config(self, run_id: str) -> Config:
        run = self.store.get_run(run_id)
        if run is None:
            raise KeyError(run_id)
        return Config.from_json(run.config_json)

    def _keyed(self, q: ItemQuery | None) -> ItemQuery | None:
        if q is None or not q.dest_prefix:
            return q
        from dataclasses import replace

        return replace(q, dest_prefix=paths.key(q.dest_prefix))

    def purge_cache(self) -> int:
        import os

        return self.store.cache_purge_missing(lambda k: os.path.exists(paths.fs(k)))

    # ------------------------------------------------------------------ empty folders
    def find_empty_dirs(self, cfg: Config, token: ControlToken | None = None,
                        sink: EventSink = null_sink) -> list[EmptyDir]:
        """Folders left empty below the sources (clutter files ignored). Reads only."""
        sink(PhaseEvent(Phase.SCAN, "Recherche des dossiers vides"))
        return find_empty_dirs(cfg, token)

    def remove_empty_dirs(self, cfg: Config, dirs: list[EmptyDir],
                          token: ControlToken | None = None,
                          sink: EventSink = null_sink) -> CleanupResult:
        """Remove the folders found by :meth:`find_empty_dirs`, checking each again.

        A plain-text log of what was removed and kept goes to the reports folder.
        """
        res = remove_empty_dirs(cfg, dirs, token, sink)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        log = self.reports_root / f"dossiers-vides-{stamp}.txt"
        log.parent.mkdir(parents=True, exist_ok=True)
        lines = [f"Supprimés ({len(res.removed)}) :"]
        lines += [f"  {d.path}" + (f"  [{', '.join(d.junk)}]" if d.junk else "")
                  for d in res.removed]
        lines += ["", f"Conservés ({len(res.kept)}) :"]
        lines += [f"  {p} : {why}" for p, why in res.kept]
        log.write_text("\n".join(lines) + "\n", encoding="utf-8")
        res.log_path = str(log)
        return res

    def notify(self, sink: EventSink, message: str) -> None:
        sink(PhaseEvent(Phase.DONE, message))
