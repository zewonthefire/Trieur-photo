"""Per-item cleanup automaton. The ONLY caller of ``CloudDriver.move_to_trash``.

Sequence for each approved item, each step written to the append-only audit BEFORE it
is attempted:

1. local revalidation: every counted copy re-hashed without cache;
2. opening: navigation to the item, active account checked, one item displayed;
3. cloud verification: the stored original is downloaded, its SHA-256 must equal the
   export (every file of a multi-file item must be found);
4. trash request through the interface, with the single expected dialog (no retry);
5. confirmation: the item must now show as being in the trash, otherwise the state is
   "unconfirmed" and the campaign stops;
6. closing: result, hashes and times in the audit.

The absence of an error is never taken as success: only the state seen at step 5
counts. Pause, resume and cancel act between two items, never inside a sequence.
"""

from __future__ import annotations

import contextlib
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from trieur.core.events import (
    Cancelled,
    ControlToken,
    EventSink,
    ItemEvent,
    LogEvent,
    Phase,
    PhaseEvent,
    Progress,
    ProgressEvent,
    null_sink,
)
from trieur.core.store import now_iso
from trieur.gphotos.browser.driver import CloudDriver, DriverStop, StopKind
from trieur.gphotos.browser.webdriver import AlreadyInTrash
from trieur.gphotos.config import GPhotosConfig
from trieur.gphotos.db import GPStore
from trieur.gphotos.dryrun import approval_is_current, eligible_items
from trieur.gphotos.eligibility import (
    Evaluator,
    ItemView,
    assert_automatable,
    load_items,
    revalidate,
)
from trieur.gphotos.models import ActionState, CloudState, Decision, RunState, Step

STEP_LABELS = {
    Step.REVALIDATE: "relecture des copies locales (SHA-256)",
    Step.OPEN: "ouverture dans Google Photos (web)",
    Step.VERIFY_CLOUD: "téléchargement et vérification de l'original (web)",
    Step.TRASH: "mise à la corbeille (web)",
    Step.CONFIRM: "contrôle de la corbeille (web)",
    Step.CLOSE: "clôture",
}

DriverFactory = Callable[[str], CloudDriver]

DONE_STATES = (ActionState.CONFIRMED_AFTER_RESUME, ActionState.USER_DECLARED,
               ActionState.MANUAL_FOLLOWUP)


class CampaignRefused(Exception):
    pass


@dataclass
class CampaignResult:
    run_id: int
    state: RunState
    trashed: int = 0
    failed: int = 0
    skipped: int = 0
    message: str = ""
    stop_kind: str = ""
    items: list[int] = field(default_factory=list)


def _today_trashed(gp: GPStore, account_id: int) -> int:
    today = datetime.now().astimezone().date().isoformat()
    return int(gp.scalar(
        "SELECT COUNT(*) FROM gp_action a JOIN gp_cleanup_run r ON r.run_id=a.run_id WHERE "
        "r.account_id=? AND a.step=? AND a.state='started' AND substr(a.ts,1,10)=?",
        (account_id, int(Step.TRASH), today)))


def finished_items(gp: GPStore, account_id: int) -> set[int]:
    """Items already handled for good: trashed and confirmed, or declared by the user."""
    out: set[int] = {int(r[0]) for r in gp.all(
        "SELECT item_id FROM gp_cloud_item WHERE account_id=? AND state IN ('trashed',"
        "'manual_done')", (account_id,))}
    for r in gp.all("SELECT a.item_id, a.state FROM gp_action a JOIN gp_cleanup_run r ON "
                    "r.run_id=a.run_id WHERE r.account_id=? AND a.state IN (?,?,?)",
                    (account_id, *[str(s) for s in DONE_STATES])):
        out.add(int(r[0]))
    return out


def pilot_needed(gp: GPStore, account_id: int) -> bool:
    """The first real campaign of an account is a pilot limited to a few items."""
    confirmed = gp.scalar("SELECT COUNT(*) FROM gp_attestation WHERE kind='pilot_checked' AND "
                          "subject=?", (gp.account_email(account_id),))
    return int(confirmed) == 0


def confirm_pilot(gp: GPStore, account_id: int, detail: str = "") -> None:
    """The user checked the Google Photos trash after the pilot campaign."""
    gp.attest("pilot_checked", gp.account_email(account_id), detail or "corbeille vérifiée")


class CleanupRunner:
    def __init__(self, gp: GPStore, cfg: GPhotosConfig, evaluator: Evaluator, dryrun_id: int,
                 driver_factory: DriverFactory, token: ControlToken | None = None,
                 sink: EventSink = null_sink, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic):
        self.gp = gp
        self.cfg = cfg
        self.ev = evaluator
        self.dryrun_id = dryrun_id
        self.factory = driver_factory
        self.token = token or ControlToken()
        self.sink = sink
        self.sleep = sleep
        self.clock = clock
        row = gp.one("SELECT account_id FROM gp_dryrun WHERE dryrun_id=?", (dryrun_id,))
        if row is None:
            raise CampaignRefused("Simulation inconnue.")
        self.account_id = int(row[0])
        self.email = gp.account_email(self.account_id)
        self.run_id = 0

    # -------------------------------------------------------------- audit helpers
    def _audit(self, item_id: int, step: Step, state: ActionState, **kw: Any) -> None:
        if state == ActionState.STARTED:
            self._show_step(item_id, step)
        evidence = kw.pop("evidence", None)
        self.gp.audit(self.run_id, item_id, int(step), str(state),
                      evidence=json.dumps(evidence or {}, ensure_ascii=False), **kw)

    def _show_step(self, item_id: int, step: Step) -> None:
        """Status line: account, item and the step that is starting (web or local)."""
        row = self.gp.one("SELECT title, url FROM gp_cloud_item WHERE item_id=?", (item_id,))
        what = (row["title"] or row["url"]) if row is not None else str(item_id)
        done = getattr(self, "_done", 0)
        total = getattr(self, "_total", 0)
        self.sink(ProgressEvent(Phase.EXECUTE, done, total,
                                current=f"{self.email} — {STEP_LABELS[step]} — {what}"))

    def _set_run(self, state: RunState, message: str = "") -> None:
        with self.gp.tx() as c:
            c.execute("UPDATE gp_cleanup_run SET state=?, message=? WHERE run_id=?",
                      (str(state), message, self.run_id))

    # -------------------------------------------------------------- campaign
    def run(self) -> CampaignResult:
        ok, why = approval_is_current(self.gp, self.cfg, self.dryrun_id, self.ev)
        if not ok:
            raise CampaignRefused(why)
        pilot = pilot_needed(self.gp, self.account_id)
        settings = {"batch_size": self.cfg.batch_size, "interval_s": self.cfg.interval_s,
                    "daily_cap": self.cfg.daily_cap, "pilot": pilot,
                    "pilot_size": self.cfg.pilot_size, "policy": str(self.cfg.backup_policy)}
        with self.gp.tx() as c:
            self.run_id = int(c.execute(
                "INSERT INTO gp_cleanup_run(dryrun_id,account_id,created,settings_json,state,"
                "pilot) VALUES(?,?,?,?,?,?)",
                (self.dryrun_id, self.account_id, now_iso(), json.dumps(settings),
                 str(RunState.RUNNING), int(pilot))).lastrowid or 0)
        res = CampaignResult(self.run_id, RunState.RUNNING)
        done = finished_items(self.gp, self.account_id)
        queue = [i for i in eligible_items(self.gp, self.dryrun_id) if i not in done]
        if pilot:
            queue = queue[: self.cfg.pilot_size]
        remaining_today = max(0, self.cfg.daily_cap - _today_trashed(self.gp, self.account_id))
        if len(queue) > remaining_today:
            queue = queue[:remaining_today]
            self.sink(LogEvent("warning", "Plafond quotidien atteint : la suite attendra demain."))
        res.items = list(queue)
        self.sink(PhaseEvent(Phase.EXECUTE, f"Nettoyage Google Photos : {self.email}"))
        if not queue:
            self._set_run(RunState.DONE, "Aucun élément à traiter.")
            res.state = RunState.DONE
            res.message = "Aucun élément à traiter."
            return res
        driver: CloudDriver | None = None
        progress = Progress(self.sink, Phase.EXECUTE, total=len(queue))
        self._done, self._total = 0, len(queue)
        try:
            try:
                driver = self.factory(self.email)
            except DriverStop:
                raise
            except Exception as exc:
                raise DriverStop(StopKind.UNAVAILABLE, str(exc)[:200]) from exc
            problems = driver.conformity_check()
            if problems:
                raise DriverStop(StopKind.UI_CHANGED, "; ".join(problems))
            self._check_account(driver)
            for n, item_id in enumerate(queue):
                if n and n % self.cfg.batch_size == 0:
                    self.sink(LogEvent("info", f"Lot de {self.cfg.batch_size} terminé"))
                    self.sleep(self.cfg.interval_s * 3)
                elif n:
                    self.sleep(self.cfg.interval_s)
                self.token.checkpoint()  # pause / cancel only between two items
                outcome = self._process(driver, item_id)
                if outcome == "trashed":
                    res.trashed += 1
                    self.sink(ItemEvent(item_id, "", "done"))
                else:
                    res.skipped += 1
                    self.sink(ItemEvent(item_id, "", "skipped", outcome))
                progress.advance(current=str(item_id))
                self._done = n + 1
            res.state = RunState.DONE
            res.message = ("Lot pilote terminé : vérifiez la corbeille Google Photos avant de "
                           "continuer." if pilot else "Campagne terminée.")
            self._set_run(RunState.DONE, res.message)
        except DriverStop as stop:
            res.state = RunState.STOPPED
            res.message = str(stop)
            res.stop_kind = str(stop.kind)
            res.failed += 1
            self._set_run(RunState.STOPPED, res.message)
            self.sink(LogEvent("error", res.message))
        except Cancelled:
            res.state = RunState.CANCELLED
            res.message = "Campagne annulée proprement entre deux éléments."
            self._set_run(RunState.CANCELLED, res.message)
        finally:
            if driver is not None:
                with contextlib.suppress(Exception):  # closing a broken session
                    driver.close()
        return res

    def _check_account(self, driver: CloudDriver) -> None:
        active = driver.current_account()
        if active.strip().casefold() != self.email.strip().casefold():
            raise DriverStop(StopKind.ACCOUNT_CHANGED, f"actif : {active}")

    def _item(self, item_id: int) -> ItemView:
        items = load_items(self.gp, self.account_id, [item_id])
        if not items:
            raise DriverStop(StopKind.ITEM_UNIDENTIFIED, f"élément {item_id} absent")
        return items[0]

    def _process(self, driver: CloudDriver, item_id: int) -> str:
        item = self._item(item_id)
        # --- 1. local revalidation (no cache) + dry-run checks again
        self._audit(item_id, Step.REVALIDATE, ActionState.STARTED)
        self.ev.prepare(item)
        if not item.files or not all(f.proven for f in item.files) or item.decision in (
                Decision.EXCLUDE, Decision.PROTECT, Decision.IMPORT):
            self._audit(item_id, Step.REVALIDATE, ActionState.SKIPPED,
                        error="n'est plus une copie exacte approuvée")
            return "skipped"
        for f in item.files:
            assert_automatable(f.best_level, f.similar_proof)
        evaluation = self.ev.evaluate(item)
        if not evaluation.eligibility.eligible_for_dry_run:
            reasons = "; ".join(o.reason for o in evaluation.eligibility.refusals())
            self._audit(item_id, Step.REVALIDATE, ActionState.FAILED, error=reasons)
            raise DriverStop(StopKind.LOCAL_CHANGED, reasons[:300])
        reval = revalidate(self.ev, item)
        rehash_at = self.clock()
        export_sha = ",".join(sorted({f.sha256 for f in item.files}))
        if not reval.ok:
            self._audit(item_id, Step.REVALIDATE, ActionState.FAILED,
                        error="; ".join(reval.reasons)[:1000], export_sha=export_sha)
            raise DriverStop(StopKind.LOCAL_CHANGED, "; ".join(reval.reasons)[:300])
        self._audit(item_id, Step.REVALIDATE, ActionState.OK, local_sha=reval.local_sha,
                    export_sha=export_sha, evidence={"devices": reval.devices})
        # --- 2. open the cloud item, check the account
        self._audit(item_id, Step.OPEN, ActionState.STARTED)
        try:
            self._retry(lambda: driver.open_item(item.url))
        except AlreadyInTrash:
            self._audit(item_id, Step.OPEN, ActionState.SKIPPED,
                        error="déjà dans la corbeille Google Photos")
            self._mark(item_id, CloudState.TRASHED)
            return "skipped"
        self._check_account(driver)
        self._audit(item_id, Step.OPEN, ActionState.OK)
        # --- 3. independent verification of the stored original
        self._audit(item_id, Step.VERIFY_CLOUD, ActionState.STARTED)
        files = self._retry(lambda: driver.download_original(item.url))
        got = {f.sha256 for f in files}
        wanted = {f.sha256 for f in item.files}
        if not wanted or not wanted <= got:
            self._audit(item_id, Step.VERIFY_CLOUD, ActionState.FAILED,
                        cloud_sha=",".join(sorted(got)), export_sha=export_sha,
                        error="empreinte téléchargée différente de l'export")
            raise DriverStop(StopKind.VERIFICATION_FAILED, item.title)
        self._audit(item_id, Step.VERIFY_CLOUD, ActionState.OK, cloud_sha=",".join(sorted(got)),
                    export_sha=export_sha,
                    evidence={"downloaded": [[f.name, f.sha256, f.size] for f in files]})
        with self.gp.tx() as c:
            c.execute("UPDATE gp_cloud_item SET cloud_verified_at=? WHERE item_id=?",
                      (now_iso(), item_id))
        # check 3: the local re-hash must be at most rehash_max_age_s old
        if self.clock() - rehash_at > self.cfg.rehash_max_age_s:
            reval = revalidate(self.ev, item)
            if not reval.ok:
                self._audit(item_id, Step.REVALIDATE, ActionState.FAILED,
                            error="; ".join(reval.reasons)[:1000])
                raise DriverStop(StopKind.LOCAL_CHANGED, "; ".join(reval.reasons)[:300])
        self._check_account(driver)
        # --- 4. trash request (never retried)
        self._audit(item_id, Step.TRASH, ActionState.STARTED, local_sha=reval.local_sha,
                    export_sha=export_sha, cloud_sha=",".join(sorted(got)))
        try:
            driver.move_to_trash(item.url)
        except DriverStop as stop:
            self._audit(item_id, Step.TRASH, ActionState.FAILED, error=str(stop))
            # the click may have happened: look at the real state, read-only
            state = self._safe_in_trash(driver, item.url)
            if state is True:
                self._audit(item_id, Step.CONFIRM, ActionState.OK,
                            error="corbeille constatée malgré l'erreur")
                self._mark(item_id, CloudState.TRASHED)
            raise
        # --- 5. confirmation by observation
        self._audit(item_id, Step.CONFIRM, ActionState.STARTED)
        state = driver.is_in_trash(item.url)
        if state is not True:
            self._audit(item_id, Step.CONFIRM, ActionState.UNCONFIRMED,
                        error="élément non retrouvé dans la corbeille" if state is False
                        else "état illisible")
            raise DriverStop(StopKind.UNCONFIRMED, item.title)
        self._audit(item_id, Step.CONFIRM, ActionState.OK)
        self._mark(item_id, CloudState.TRASHED)
        # --- 6. close
        self._audit(item_id, Step.CLOSE, ActionState.OK, local_sha=reval.local_sha,
                    export_sha=export_sha, cloud_sha=",".join(sorted(got)))
        return "trashed"

    def _safe_in_trash(self, driver: CloudDriver, url: str) -> bool | None:
        try:
            return driver.is_in_trash(url)
        except Exception:  # noqa: BLE001 - unreadable
            return None

    def _retry(self, fn: Callable[[], Any]) -> Any:
        """Navigation and download only; security, account and UI stops never retry."""
        attempts = max(0, self.cfg.nav_retries) + 1
        for i in range(attempts):
            try:
                return fn()
            except DriverStop as stop:
                if stop.kind not in (StopKind.DOWNLOAD_FAILED,) or i == attempts - 1:
                    raise
                self.sleep(min(30.0, 2.0 * (i + 1)))
        raise AssertionError("unreachable")

    def _mark(self, item_id: int, state: CloudState) -> None:
        with self.gp.tx() as c:
            c.execute("UPDATE gp_cloud_item SET state=? WHERE item_id=?", (str(state), item_id))


# ---------------------------------------------------------------------- crash recovery
@dataclass
class RecoveryReport:
    confirmed: list[int] = field(default_factory=list)
    requeued: list[int] = field(default_factory=list)
    manual: list[int] = field(default_factory=list)


def interrupted_items(gp: GPStore, account_id: int) -> dict[int, tuple[int, int, int]]:
    """Items whose last audit row is a started trash or confirmation step without result.

    Returns item_id -> (run_id, step, action_id).
    """
    out: dict[int, tuple[int, int, int]] = {}
    last: dict[int, Any] = {}
    for a in gp.all("SELECT a.* FROM gp_action a JOIN gp_cleanup_run r ON r.run_id=a.run_id "
                    "WHERE r.account_id=? ORDER BY a.action_id", (account_id,)):
        last[int(a["item_id"])] = a
    for item_id, a in last.items():
        if a["state"] == "started" and int(a["step"]) in (int(Step.TRASH), int(Step.CONFIRM)):
            out[item_id] = (int(a["run_id"]), int(a["step"]), int(a["action_id"]))
    return out


def mark_crashed_runs(gp: GPStore) -> list[int]:
    """Runs left 'running' by a crash (called at start-up, before anything else)."""
    ids = [int(r[0]) for r in gp.all("SELECT run_id FROM gp_cleanup_run WHERE state=?",
                                     (str(RunState.RUNNING),))]
    with gp.tx() as c:
        for i in ids:
            c.execute("UPDATE gp_cleanup_run SET state=?, message=? WHERE run_id=?",
                      (str(RunState.CRASHED), "arrêt brutal de l'application", i))
    return ids


def recover(gp: GPStore, account_id: int, driver: CloudDriver | None) -> RecoveryReport:
    """Read-only look at interrupted items; never replays an action blindly."""
    rep = RecoveryReport()
    for item_id, (run_id, step, _aid) in interrupted_items(gp, account_id).items():
        url = str(gp.scalar("SELECT url FROM gp_cloud_item WHERE item_id=?", (item_id,), ""))
        state: bool | None = None
        if driver is not None and url:
            try:
                state = driver.is_in_trash(url)
            except Exception:  # noqa: BLE001 - unreadable: manual follow-up
                state = None
        if state is True:
            gp.audit(run_id, item_id, int(Step.CONFIRM), str(ActionState.CONFIRMED_AFTER_RESUME))
            with gp.tx() as c:
                c.execute("UPDATE gp_cloud_item SET state='trashed' WHERE item_id=?", (item_id,))
            rep.confirmed.append(item_id)
        elif state is False:
            gp.audit(run_id, item_id, step, str(ActionState.REQUEUED),
                     error="absent de la corbeille après reprise : revalidation complète")
            rep.requeued.append(item_id)
        else:
            gp.audit(run_id, item_id, step, str(ActionState.MANUAL_FOLLOWUP),
                     error="état illisible après reprise : suivi manuel")
            rep.manual.append(item_id)
    return rep


# ---------------------------------------------------------------------- manual workflow
def manual_items(gp: GPStore, account_id: int, dryrun_id: int | None) -> list[Any]:
    """Approved items for a manual deletion: eligible ones and approved levels 2-4."""
    done = finished_items(gp, account_id)
    ids: list[int] = []
    if dryrun_id is not None:
        ids += eligible_items(gp, dryrun_id)
    ids += [int(r[0]) for r in gp.all(
        "SELECT item_id FROM gp_cloud_item WHERE account_id=? AND decision=? AND state="
        "'present' AND url<>''", (account_id, str(Decision.APPROVE)))]
    ids = [i for i in dict.fromkeys(ids) if i not in done]
    if not ids:
        return []
    q = ",".join("?" * len(ids))
    return gp.all(f"SELECT * FROM gp_cloud_item WHERE item_id IN ({q}) AND url<>'' "
                  f"ORDER BY item_id", ids)


def declare_manual_done(gp: GPStore, account_id: int, item_ids: list[int]) -> int:
    """The user deleted these items by hand: noted as declared, not verified."""
    with gp.tx() as c:
        run_id = int(c.execute(
            "INSERT INTO gp_cleanup_run(dryrun_id,account_id,created,settings_json,state,manual)"
            " VALUES(0,?,?,'{}',?,1)", (account_id, now_iso(), str(RunState.DONE))).lastrowid or 0)
    for i in item_ids:
        gp.audit(run_id, i, int(Step.CLOSE), str(ActionState.USER_DECLARED),
                 error="déclaré par l'utilisateur, non vérifié")
        with gp.tx() as c:
            c.execute("UPDATE gp_cloud_item SET state=? WHERE item_id=? AND account_id=?",
                      (str(CloudState.MANUAL_DONE), i, account_id))
    return run_id
