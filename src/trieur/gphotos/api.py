"""Public API of the Google Photos module, used by the GUI and the command line.

Several Google accounts are handled together: one analysis imports every account's
exports, indexes the local libraries once, matches everything and produces one dry
run per account (own statistics, own reports, own approval). Cleanup campaigns can run
for several accounts at the same time, each with its own browser profile.
"""

from __future__ import annotations

import contextlib
import json
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

from trieur.core.api import Engine
from trieur.core.config import Config, data_dir
from trieur.core.events import (
    ControlToken,
    EventSink,
    LogEvent,
    Phase,
    PhaseEvent,
    null_sink,
)
from trieur.core.store import now_iso
from trieur.gphotos import staging
from trieur.gphotos.browser.driver import CloudDriver, DriverStop, StopKind
from trieur.gphotos.cleanup.runner import (
    CampaignResult,
    CleanupRunner,
    RecoveryReport,
    confirm_pilot,
    declare_manual_done,
    manual_items,
    mark_crashed_runs,
    pilot_needed,
    recover,
)
from trieur.gphotos.config import GPhotosConfig, validate
from trieur.gphotos.db import GPStore
from trieur.gphotos.devices import DeviceResolver, default_resolver
from trieur.gphotos.direct import (
    DIRECT_KIND,
    DirectResult,
    inventory_direct,
    reconcile_partners,
)
from trieur.gphotos.dryrun import (
    ApprovalError,
    DryRunResult,
    approval_is_current,
    approve,
    expected_phrase,
    run_dry_run,
    stats_of,
)
from trieur.gphotos.eligibility import Evaluator, load_items
from trieur.gphotos.importer import ImportResult, current_exports_sql, import_takeout
from trieur.gphotos.indexer import IndexResult, index_libraries
from trieur.gphotos.matching import (
    MatchResult,
    MetaReaderFactory,
    read_local_meta,
    run_matching,
)
from trieur.gphotos.meta import MetaReader
from trieur.gphotos.models import Color, Decision, MatchLevel
from trieur.gphotos.recovery import RecoveryResult, recover_missing
from trieur.gphotos.reports import (
    account_dir_name,
    export_audit,
    export_results,
    write_dryrun_reports,
)

__all__ = ["AnalysisResult", "ApprovalError", "GPhotosEngine", "ResultQuery", "expected_phrase"]

DriverFactoryFor = Callable[[str], CloudDriver]

RESULT_SORTS = frozenset({"item_id", "title", "taken_ts", "level", "color", "export_bytes",
                          "url"})


@dataclass
class AnalysisResult:
    imports: dict[str, ImportResult] = field(default_factory=dict)
    import_errors: dict[str, str] = field(default_factory=dict)
    index: IndexResult | None = None
    match: MatchResult | None = None
    dry_runs: list[DryRunResult] = field(default_factory=list)
    direct: dict[str, DirectResult] = field(default_factory=dict)


_KEPT = "(g.color='grey' OR ci.decision IN ('protect','exclude'))"
# SQL of each plain category (same rules as dryrun.category_of)
CATEGORY_SQL = {
    "cat_kept": _KEPT,
    "cat_ready": f"(g.color='green' AND NOT {_KEPT})",
    "cat_unchecked": f"(g.color<>'green' AND NOT {_KEPT} AND g.level=5 AND g.export_bytes=0)",
    "cat_blocked": f"(g.color<>'green' AND NOT {_KEPT} AND g.level=1)",
    "cat_missing": f"(g.color<>'green' AND NOT {_KEPT} AND g.level=5 AND g.export_bytes>0)",
    "cat_review": f"(g.color<>'green' AND NOT {_KEPT} AND g.level IN (2,3,4))",
}


def row_category(r: dict[str, Any]) -> str:
    """Plain category of a result row (mirror of CATEGORY_SQL)."""
    if r.get("color") == "grey" or r.get("decision") in ("protect", "exclude"):
        return "cat_kept"
    if r.get("color") == "green":
        return "cat_ready"
    level = int(r.get("level") or 5)
    if level == 1:
        return "cat_blocked"
    if level == 5:
        return "cat_unchecked" if not int(r.get("export_bytes") or 0) else "cat_missing"
    return "cat_review"


@dataclass(frozen=True)
class ResultQuery:
    account_id: int | None = None
    category: str = ""  # one of CATEGORY_SQL, "" = all
    search: str = ""
    colors: tuple[str, ...] = ()
    levels: tuple[int, ...] = ()
    eligible_only: bool = False
    sort: str = "item_id"
    descending: bool = False


class GPhotosEngine:
    def __init__(self, engine: Engine, resolver: DeviceResolver | None = None,
                 reader_factory: MetaReaderFactory | None = None,
                 config_path: Path | None = None):
        self.engine = engine
        self.gp = GPStore(engine.store)
        self.resolver = resolver or default_resolver()
        self.reader_factory = reader_factory or (lambda: MetaReader(workers=2))
        self.config_path = config_path or (data_dir() / "gphotos.json")
        self._lock = threading.Lock()

    # -------------------------------------------------------------- settings
    def load_config(self) -> GPhotosConfig:
        return GPhotosConfig.load(self.config_path)

    def save_config(self, cfg: GPhotosConfig) -> None:
        cfg.save(self.config_path)

    def validate(self, cfg: GPhotosConfig) -> tuple[list[str], list[str]]:
        return validate(cfg)

    @property
    def reports_root(self) -> Path:
        return self.engine.root / "reports" / "gphotos"

    def evaluator(self, cfg: GPhotosConfig) -> Evaluator:
        return Evaluator(self.gp, cfg)

    def startup(self) -> list[int]:
        """Crash housekeeping: runs left running become 'crashed'; staging is purged."""
        staging.purge()
        return mark_crashed_runs(self.gp)

    # -------------------------------------------------------------- analysis
    def account_ids(self, cfg: GPhotosConfig, emails: Sequence[str] | None = None) -> list[int]:
        wanted = [a for a in cfg.accounts if emails is None or a.email in emails]
        return [self.gp.ensure_account(a.email, a.label) for a in wanted]

    def import_exports(self, cfg: GPhotosConfig, token: ControlToken | None = None,
                       sink: EventSink = null_sink, emails: Sequence[str] | None = None,
                       full_export: bool = True) -> AnalysisResult:
        res = AnalysisResult()
        for a in cfg.accounts:
            if emails is not None and a.email not in emails:
                continue
            if not a.takeout_sources:
                continue
            try:
                res.imports[a.email] = import_takeout(self.gp, a.email, a.takeout_sources,
                                                      cfg.edited_suffixes, token, sink,
                                                      full_export, cfg.viewers_of(a.email))
            except Exception as exc:
                from trieur.core.events import Cancelled

                if isinstance(exc, Cancelled):
                    raise
                res.import_errors[a.email] = str(exc)
                sink(LogEvent("error", f"Import refusé pour {a.email} : {exc}"))
        return res

    def analyze(self, cfg: GPhotosConfig, token: ControlToken | None = None,
                sink: EventSink = null_sink, advanced: bool = True,
                emails: Sequence[str] | None = None,
                driver_factory: DriverFactoryFor | None = None) -> AnalysisResult:
        """Import every account, index, match, then one dry run per account.

        Accounts without a Takeout export are read in their browser (direct mode),
        after the local index, since their candidates are chosen by local dates.
        """
        token = token or ControlToken()
        res = self.import_exports(cfg, token, sink, emails)
        res.index = index_libraries(self.gp, cfg, self.resolver, token, sink)
        direct = [a.email for a in cfg.accounts if a.direct and (emails is None or
                                                                 a.email in emails)]
        if direct:
            self.inventory_direct(cfg, direct, driver_factory or
                                  self.playwright_driver_factory(cfg), token, sink, res)
        shared = reconcile_partners(self.gp, cfg)
        if shared:
            sink(LogEvent("info", f"{shared} photo(s) partagée(s) par un partenaire rendues à "
                                  f"leur compte propriétaire"))
        res.match = run_matching(self.gp, cfg, token, sink, advanced, self.reader_factory)
        res.dry_runs = self.dry_run(cfg, token, sink, emails)
        return res

    def inventory_direct(self, cfg: GPhotosConfig, emails: Sequence[str],
                         driver_factory: DriverFactoryFor, token: ControlToken | None = None,
                         sink: EventSink = null_sink, res: AnalysisResult | None = None,
                         ) -> AnalysisResult:
        """Direct-mode inventory of several accounts at once, one browser each."""
        from trieur.core.events import Cancelled

        token = token or ControlToken()
        res = res or AnalysisResult()
        reader = self.reader_factory()
        try:
            read_local_meta(self.gp, reader, token, sink)  # local dates for the candidates
        finally:
            close = getattr(reader, "close", None)
            if close is not None:
                close()
        cancelled: list[BaseException] = []

        def one(email: str) -> None:
            drv: CloudDriver | None = None
            try:
                drv = driver_factory(email)
                r = inventory_direct(self.gp, cfg, email, drv, token, sink,
                                     more_drivers=partial(driver_factory, email))
                res.direct[email] = r
                for m in r.messages:
                    sink(LogEvent("warning", f"{email} : {m}"))
            except Cancelled as exc:
                cancelled.append(exc)
            except Exception as exc:  # noqa: BLE001 - one account's stop spares the others
                res.import_errors[email] = str(exc)
                sink(LogEvent("error", f"Inventaire direct arrêté pour {email} : {exc}"))
            finally:
                if drv is not None:
                    with contextlib.suppress(Exception):  # browser already gone
                        drv.close()

        with ThreadPoolExecutor(max_workers=max(1, len(emails)),
                                thread_name_prefix="gp-direct") as pool:
            list(pool.map(one, emails))
        if cancelled:
            raise cancelled[0]
        return res

    def dry_run(self, cfg: GPhotosConfig, token: ControlToken | None = None,
                sink: EventSink = null_sink, emails: Sequence[str] | None = None,
                ) -> list[DryRunResult]:
        return run_dry_run(self.gp, cfg, self.account_ids(cfg, emails), self.evaluator(cfg),
                           self.reports_root, token, sink)

    # -------------------------------------------------------------- dashboard / results
    def last_dry_runs(self) -> dict[int, Any]:
        out: dict[int, Any] = {}
        for r in self.gp.all("SELECT * FROM gp_dryrun WHERE dryrun_id IN (SELECT MAX(dryrun_id) "
                             "FROM gp_dryrun GROUP BY account_id)"):
            out[int(r["account_id"])] = r
        return out

    def dashboard(self, account_id: int | None = None) -> dict[str, Any]:
        local = self.gp.one("SELECT COUNT(*), COALESCE(SUM(size),0) FROM gp_local_file l JOIN "
                            "gp_library_root r ON r.root_id=l.root_id WHERE l.state IN "
                            "('ok','recheck') AND r.role='permanent'")
        totals: dict[str, Any] = {"local_files": int(local[0]) if local else 0,
                                  "local_bytes": int(local[1]) if local else 0,
                                  "accounts": []}
        agg: dict[str, int] = {}
        for acc_id, dr in self.last_dry_runs().items():
            if account_id is not None and acc_id != account_id:
                continue
            stats = json.loads(dr["stats_json"])
            for k, v in stats.items():
                if k == "local_media":  # the same local library for every account
                    agg[k] = max(agg.get(k, 0), int(v))
                else:
                    agg[k] = agg.get(k, 0) + int(v)
            trashed = int(self.gp.scalar("SELECT COUNT(*) FROM gp_cloud_item WHERE account_id=? "
                                         "AND state IN ('trashed','manual_done')", (acc_id,)))
            totals["accounts"].append({"account_id": acc_id,
                                       "email": self.gp.account_email(acc_id),
                                       "dryrun_id": int(dr["dryrun_id"]),
                                       "approved": bool(dr["approved_at"]),
                                       "created": dr["created"], "stats": stats,
                                       "trashed": trashed})
        totals["stats"] = agg
        items = agg.get("items", 0)
        totals["coverage"] = round(100.0 * agg.get("exact", 0) / items, 1) if items else 0.0
        done = sum(a["trashed"] for a in totals["accounts"])
        eligible = agg.get("eligible", 0)
        totals["progress"] = round(100.0 * done / (done + eligible), 1) if done + eligible else 0.0
        return totals

    def _results_sql(self, q: ResultQuery) -> tuple[str, list[Any]]:
        last = "(SELECT MAX(d.dryrun_id) FROM gp_dryrun d WHERE d.account_id=ci.account_id)"
        where = [f"g.dryrun_id={last}"]
        params: list[Any] = []
        if q.account_id is not None:
            where.append("ci.account_id=?")
            params.append(q.account_id)
        if q.search:
            where.append("(ci.title LIKE ? OR ci.url LIKE ? OR EXISTS (SELECT 1 FROM "
                         "gp_export_file e WHERE e.item_id=ci.item_id AND e.name LIKE ?))")
            params += [f"%{q.search}%"] * 3
        if q.colors:
            where.append(f"g.color IN ({','.join('?' * len(q.colors))})")
            params += list(q.colors)
        if q.levels:
            where.append(f"g.level IN ({','.join('?' * len(q.levels))})")
            params += list(q.levels)
        if q.eligible_only:
            where.append("g.eligible=1")
        if q.category in CATEGORY_SQL:
            where.append(CATEGORY_SQL[q.category])
        return " AND ".join(where), params

    def count_results(self, q: ResultQuery) -> int:
        where, params = self._results_sql(q)
        return int(self.gp.scalar(f"SELECT COUNT(*) FROM gp_eligibility g JOIN gp_cloud_item ci "
                                  f"ON ci.item_id=g.item_id WHERE {where}", params))

    def results(self, q: ResultQuery, offset: int, limit: int) -> list[dict[str, Any]]:
        where, params = self._results_sql(q)
        sort = q.sort if q.sort in RESULT_SORTS else "item_id"
        col = {"level": "g.level", "color": "g.color", "export_bytes": "g.export_bytes"}.get(
            sort, f"ci.{sort}")
        rows = self.gp.all(
            f"SELECT g.*, ci.title, ci.url, ci.taken_ts, ci.decision, ci.state, ci.account_id, "
            f"(SELECT GROUP_CONCAT(l.path, ' | ') FROM gp_match m JOIN gp_export_file e ON "
            f"e.export_id=m.export_id JOIN gp_local_file l ON l.file_id=m.file_id WHERE "
            f"e.item_id=ci.item_id AND m.level=g.level AND {current_exports_sql('e')}) AS "
            f"local_paths, (SELECT SUM(l.size) FROM gp_match m JOIN gp_export_file e ON "
            f"e.export_id=m.export_id JOIN gp_local_file l ON l.file_id=m.file_id WHERE "
            f"e.item_id=ci.item_id AND m.level=g.level AND {current_exports_sql('e')} "
            f"LIMIT 1) AS local_size, ci.cloud_verified_at FROM gp_eligibility g "
            f"JOIN gp_cloud_item ci ON ci.item_id=g.item_id WHERE {where} "
            f"ORDER BY {col} {'DESC' if q.descending else 'ASC'}, ci.item_id "
            f"LIMIT ? OFFSET ?", [*params, limit, offset])
        out = []
        for r in rows:
            d = dict(r)
            d["results"] = json.loads(r["results_json"])
            d["category"] = row_category(d)
            out.append(d)
        return out

    def item_detail(self, item_id: int) -> dict[str, Any]:
        ci = self.gp.one("SELECT * FROM gp_cloud_item WHERE item_id=?", (item_id,))
        if ci is None:
            return {}
        files = [dict(r) for r in self.gp.all(
            f"SELECT e.*, a.path AS archive_path, s.raw AS json_raw FROM gp_export_file e JOIN "
            f"gp_archive a ON a.archive_id=e.archive_id LEFT JOIN gp_sidecar s ON "
            f"s.json_id=e.json_id WHERE e.item_id=? AND {current_exports_sql('e')}", (item_id,))]
        for f in files:
            f["matches"] = [dict(m) for m in self.gp.all(
                "SELECT m.level, m.score, m.detail, l.* FROM gp_match m JOIN gp_local_file l ON "
                "l.file_id=m.file_id WHERE m.export_id=? ORDER BY m.level, m.score DESC",
                (f["export_id"],))]
        albums = [r[0] for r in self.gp.all("SELECT album FROM gp_album_entry WHERE item_id=?",
                                            (item_id,))]
        actions = [dict(a) for a in self.gp.all("SELECT * FROM gp_action WHERE item_id=? "
                                                "ORDER BY action_id", (item_id,))]
        return {"item": dict(ci), "files": files, "albums": albums, "actions": actions,
                "account": self.gp.account_email(int(ci["account_id"]))}

    def is_direct_export(self, export_id: int) -> bool:
        """True for a file seen in direct mode: its bytes are only in Google Photos."""
        kind = self.gp.scalar("SELECT a.kind FROM gp_export_file e JOIN gp_archive a ON "
                              "a.archive_id=e.archive_id WHERE e.export_id=?", (export_id,), "")
        return bool(kind == DIRECT_KIND)

    def read_export_bytes(self, export_id: int, limit: int = 64 << 20) -> bytes:
        from trieur.gphotos.takeout import TakeoutSource

        r = self.gp.one("SELECT e.inner_path, a.path, a.kind FROM gp_export_file e JOIN "
                        "gp_archive a ON a.archive_id=e.archive_id WHERE e.export_id=?",
                        (export_id,))
        if r is None or r[2] == DIRECT_KIND:
            return b""
        src = TakeoutSource(r[1])
        try:
            return src.read_bytes(r[0], limit)
        finally:
            src.close()

    def local_thumbnail(self, path: str, sha256: str = "") -> bytes | None:
        from trieur.gphotos.thumbs import local_thumbnail

        return local_thumbnail(path, sha256)

    def export_thumbnail(self, export_id: int) -> bytes | None:
        import io

        from trieur.gphotos.thumbs import thumbnail

        r = self.gp.one("SELECT sha256, ext, size FROM gp_export_file WHERE export_id=?",
                        (export_id,))
        if r is None or self.is_direct_export(export_id):
            return None
        if r["ext"] and r["ext"].lower() in (".mp4", ".mov", ".m4v", ".avi", ".mkv", ".3gp"):
            return None
        data = self.read_export_bytes(export_id)
        return thumbnail(r["sha256"] or f"export-{export_id}", io.BytesIO(data), r["ext"])

    def export_thumbnail_large(self, export_id: int) -> bytes | None:
        import io

        from trieur.gphotos.thumbs import thumbnail

        r = self.gp.one("SELECT sha256, ext FROM gp_export_file WHERE export_id=?",
                        (export_id,))
        if r is None or self.is_direct_export(export_id):
            return None
        return thumbnail(r["sha256"] or f"export-{export_id}",
                         io.BytesIO(self.read_export_bytes(export_id)), r["ext"], size=1600)

    def local_preview(self, path: str) -> bytes | None:
        from trieur.gphotos.thumbs import local_thumbnail

        return local_thumbnail(path, "", size=1600)

    def export_viewing_copy(self, export_id: int) -> str:
        """A real file for an exported media (staged copy for a ZIP entry), to open or play.

        In direct mode the media is only in Google Photos: its address is returned.
        """
        from trieur.gphotos.takeout import TakeoutSource

        r = self.gp.one("SELECT e.inner_path, e.name, a.path, a.kind, ci.url FROM "
                        "gp_export_file e JOIN gp_archive a ON a.archive_id=e.archive_id "
                        "LEFT JOIN gp_cloud_item ci ON ci.item_id=e.item_id "
                        "WHERE e.export_id=?", (export_id,))
        if r is None:
            return ""
        if r[3] == DIRECT_KIND:
            return str(r[4] or "")
        src = TakeoutSource(r[2])
        try:
            local = src.local_path(r[0])
            if local is not None:
                return local
            return str(staging.extract(src, r[0], staging.new_dir(), r[1]))
        finally:
            src.close()

    def set_decision(self, item_ids: Sequence[int], decision: Decision) -> None:
        """Manual review decision. Approving a level 2-4 item only adds it to the MANUAL list."""
        with self.gp.tx() as c:
            for i in item_ids:
                c.execute("UPDATE gp_cloud_item SET decision=?, decision_at=? WHERE item_id=?",
                          (str(decision), now_iso(), i))
        self.gp.attest("decision", ",".join(str(i) for i in item_ids), str(decision))

    # -------------------------------------------------------------- approval and cleanup
    def approve(self, dryrun_id: int, **kw: Any) -> None:
        approve(self.gp, dryrun_id, **kw)

    def approval_status(self, cfg: GPhotosConfig, dryrun_id: int) -> tuple[bool, str]:
        return approval_is_current(self.gp, cfg, dryrun_id, self.evaluator(cfg))

    def eligible_count(self, dryrun_id: int) -> int:
        return int(self.gp.scalar("SELECT COUNT(*) FROM gp_eligibility WHERE dryrun_id=? AND "
                                  "eligible=1", (dryrun_id,)))

    def pilot_needed(self, account_id: int) -> bool:
        return pilot_needed(self.gp, account_id)

    def confirm_pilot(self, account_id: int) -> None:
        confirm_pilot(self.gp, account_id)

    def recover_interrupted(self, account_id: int, driver: CloudDriver | None,
                            ) -> RecoveryReport:
        return recover(self.gp, account_id, driver)

    def run_cleanup(self, cfg: GPhotosConfig, dryrun_ids: Sequence[int],
                    driver_factory: DriverFactoryFor, token: ControlToken | None = None,
                    sink: EventSink = null_sink) -> dict[int, CampaignResult | str]:
        """Run campaigns for several accounts at the same time (one thread per account).

        Each account uses its own driver (own browser profile and port). A stop on one
        account does not stop the others; cancel and pause apply to all.
        """
        token = token or ControlToken()
        out: dict[int, CampaignResult | str] = {}
        lock = threading.Lock()

        def one(dryrun_id: int) -> None:
            ev = self.evaluator(cfg)
            row = self.gp.one("SELECT account_id FROM gp_dryrun WHERE dryrun_id=?", (dryrun_id,))
            if row is not None:
                drv: CloudDriver | None = None
                try:
                    drv = driver_factory(self.gp.account_email(int(row[0])))
                    rep = recover(self.gp, int(row[0]), drv)
                    if rep.manual:
                        sink(LogEvent("warning", f"{len(rep.manual)} élément(s) en suivi manuel "
                                      "après une interruption"))
                except DriverStop:
                    pass
                finally:
                    if drv is not None:
                        drv.close()
            try:
                res: CampaignResult | str = CleanupRunner(
                    self.gp, cfg, ev, dryrun_id, driver_factory, token, sink).run()
            except Exception as exc:
                from trieur.core.events import Cancelled

                if isinstance(exc, Cancelled):
                    raise
                res = str(exc)
            with lock:
                out[dryrun_id] = res

        sink(PhaseEvent(Phase.EXECUTE, "Nettoyage Google Photos"))
        with ThreadPoolExecutor(max_workers=max(1, len(dryrun_ids)),
                                thread_name_prefix="gp-campaign") as ex:
            for f in [ex.submit(one, d) for d in dryrun_ids]:
                f.result()
        for dryrun_id, r in out.items():
            if isinstance(r, CampaignResult):
                write_dryrun_reports(self.gp, dryrun_id, self.reports_root, r.run_id)
        return out

    def manual_items(self, account_id: int) -> list[dict[str, Any]]:
        last = self.last_dry_runs().get(account_id)
        return [dict(r) for r in manual_items(self.gp, account_id,
                                              int(last["dryrun_id"]) if last else None)]

    def declare_manual_done(self, account_id: int, item_ids: list[int]) -> int:
        return declare_manual_done(self.gp, account_id, item_ids)

    # -------------------------------------------------------------- recovery and reports
    def missing_items(self, account_id: int | None = None) -> list[int]:
        rows = self.results(ResultQuery(account_id=account_id, levels=(int(MatchLevel.NONE),)),
                            0, 10_000_000)
        return [int(r["item_id"]) for r in rows if r["state"] == "present"]

    def recover_missing(self, item_ids: Sequence[int], sort_cfg: Config, destination: str,
                        token: ControlToken | None = None,
                        sink: EventSink = null_sink) -> RecoveryResult:
        return recover_missing(self.engine, self.gp, item_ids, sort_cfg, destination, token, sink)

    def export_audit(self, path: Path) -> int:
        return export_audit(self.gp, path)

    def report_dir_for(self, email: str) -> Path:
        return self.reports_root / account_dir_name(email)

    def items_for_review(self, account_id: int | None = None) -> list[int]:
        rows = self.results(ResultQuery(account_id=account_id, colors=(str(Color.ORANGE),)),
                            0, 10_000_000)
        return [int(r["item_id"]) for r in rows]

    def load_items(self, account_id: int, ids: Sequence[int]) -> Any:
        return load_items(self.gp, account_id, ids)

    def playwright_driver_factory(self, cfg: GPhotosConfig) -> DriverFactoryFor:
        """Factory attaching to each account's own browser (own profile, own port)."""

        def factory(email: str) -> CloudDriver:
            from trieur.gphotos.browser.playwright_driver import SessionDriver, ensure_browser

            port = self.browser_port(cfg, email)
            try:
                ensure_browser(cfg.browser_channel, account_dir_name(email), port)
                return SessionDriver(port, cfg.ui_language)
            except DriverStop:
                raise
            except Exception as exc:
                raise DriverStop(StopKind.UNAVAILABLE, str(exc)[:200]) from exc

        return factory

    def test_connection(self, cfg: GPhotosConfig, email: str,
                        driver_factory: DriverFactoryFor | None = None,
                        ) -> list[tuple[bool, str, str]]:
        """Read-only test of one account's browser: nothing is moved or deleted."""
        factory = driver_factory or self.playwright_driver_factory(cfg)
        try:
            drv = factory(email)
        except DriverStop as exc:
            return [(False, "Navigateur du compte", str(exc))]
        try:
            lines = [(True, "Navigateur du compte", f"port {self.browser_port(cfg, email)}")]
            lines += drv.diagnose()
            shown = next((d for ok, c, d in lines if ok and c == "Compte connecté"), "")
            if shown and shown.casefold() != email.strip().casefold():
                lines.append((False, "Bon compte", f"{shown} au lieu de {email}"))
            self.gp.attest("connection_test", email,
                           "; ".join(f"{'ok' if ok else 'échec'} {c}" for ok, c, _d in lines))
            return lines
        finally:
            with contextlib.suppress(Exception):  # browser already gone
                drv.close()

    def browser_port(self, cfg: GPhotosConfig, email: str) -> int:
        for i, a in enumerate(cfg.accounts):
            if a.email.casefold() == email.casefold():
                return a.browser_port or 9301 + i
        return 9300

    def open_login_browser(self, cfg: GPhotosConfig, email: str) -> None:
        from trieur.gphotos.browser.playwright_driver import launch_for_login

        launch_for_login(cfg.browser_channel, account_dir_name(email),
                         self.browser_port(cfg, email))

    def export_results(self, q: ResultQuery, path: Path) -> int:
        """Current view of the results table as CSV (';', UTF-8 with BOM, opens in Excel)."""
        rows = self.results(q, 0, 10_000_000)
        emails = {int(r["account_id"]): "" for r in rows}
        for acc in emails:
            emails[acc] = self.gp.account_email(acc)
        return export_results(rows, emails, path)

    def attest_share(self, device_id: str) -> None:
        self.gp.attest("independent_share", device_id,
                       "partage réseau attesté indépendant par l'utilisateur")

    def account_id(self, email: str, label: str = "") -> int:
        return self.gp.ensure_account(email, label)

    def trashed_count(self, account_id: int) -> int:
        return int(self.gp.scalar("SELECT COUNT(*) FROM gp_cloud_item WHERE account_id=? AND "
                                  "state IN ('trashed','manual_done')", (account_id,)) or 0)

    def dry_run_report_dir(self, dryrun_id: int) -> str:
        r = self.gp.one("SELECT report_dir FROM gp_dryrun WHERE dryrun_id=?", (dryrun_id,))
        return str(r[0]) if r and r[0] else ""

    def dry_run_stats(self, dryrun_id: int) -> dict[str, Any]:
        return stats_of(self.gp, dryrun_id)
