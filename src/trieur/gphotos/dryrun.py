"""Mandatory dry run: full simulation, statistics, plan fingerprint and approval.

A dry run never deletes, moves or modifies anything and never opens the browser.
The approval of a dry run is bound to its fingerprint (settings, imports, eligible
items, their hashes and local copies): any change voids it.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from trieur.core.events import ControlToken, EventSink, Phase, PhaseEvent, Progress, null_sink
from trieur.core.store import now_iso
from trieur.gphotos.config import GPhotosConfig
from trieur.gphotos.db import GPStore
from trieur.gphotos.eligibility import Evaluator, ItemEvaluation, load_items
from trieur.gphotos.importer import current_exports_sql
from trieur.gphotos.models import Color, Decision, MatchLevel, is_video_ext

STAT_KEYS = (
    "exported_photos", "exported_videos", "local_media", "exact", "visual", "probable",
    "candidates", "missing", "protected", "ambiguous", "backup_failed", "cloud_identified",
    "eligible", "eligible_bytes", "export_bytes", "manual_review", "manual_approved",
    "excluded", "items", "eligible_similar", "google_better",
    # plain categories, disjoint, summing to "items" (dashboard)
    "cat_ready", "cat_blocked", "cat_review", "cat_missing", "cat_unchecked", "cat_kept",
)


def category_of(ev: ItemEvaluation) -> str:
    """Where an item stands, in one word the dashboard explains."""
    it = ev.item
    if ev.color == Color.GREY or it.decision in (Decision.PROTECT, Decision.EXCLUDE):
        return "cat_kept"
    if ev.color == Color.GREEN:
        return "cat_ready"
    if not it.files:
        return "cat_unchecked"  # direct mode: no local file at that date, not downloaded
    if it.level is MatchLevel.EXACT:
        return "cat_blocked"
    if it.level is MatchLevel.NONE:
        return "cat_missing"
    return "cat_review"


class ApprovalError(Exception):
    pass


@dataclass
class DryRunResult:
    dryrun_id: int
    account_id: int
    email: str
    stats: dict[str, int]
    fingerprint: str
    report_dir: str = ""
    evaluations: list[ItemEvaluation] = field(default_factory=list)


def expected_phrase(count: int, lang: str = "fr") -> str:
    if lang == "en":
        return f"MOVE {count} ITEMS TO TRASH"
    return f"METTRE {count} ÉLÉMENTS À LA CORBEILLE"


def item_digest(ev: ItemEvaluation) -> str:
    """Identity of one approved item: URL, decision, files, hashes and local copies."""
    it = ev.item
    h = hashlib.sha256(f"{it.item_id}|{it.url}|{it.decision}".encode())
    for f in sorted(it.files, key=lambda x: x.export_id):
        copies = sorted(f"{c.file_id}:{c.sha256}:{c.size}:{c.mtime_ns}" for c in f.copies)
        h.update(f"|{f.export_id}:{f.sha256}:{f.size}:{','.join(copies)}".encode())
    return h.hexdigest()


def plan_fingerprint(cfg: GPhotosConfig, email: str, last_import: int,
                     evaluations: list[ItemEvaluation]) -> str:
    """Settings, account and import, plus every eligible item's digest."""
    h = hashlib.sha256(f"{cfg.fingerprint()}|{email.casefold()}|{last_import}\n".encode())
    for ev in sorted(evaluations, key=lambda e: e.item.item_id):
        if ev.eligibility.eligible_for_dry_run:
            h.update(item_digest(ev).encode() + b"\n")
    return h.hexdigest()


def _base_fingerprint(cfg: GPhotosConfig, email: str, last_import: int) -> str:
    return hashlib.sha256(f"{cfg.fingerprint()}|{email.casefold()}|{last_import}".encode()
                          ).hexdigest()


def compute_stats(gp: GPStore, account_id: int, evaluations: list[ItemEvaluation],
                  ) -> dict[str, int]:
    s: Counter[str] = Counter({k: 0 for k in STAT_KEYS})
    for r in gp.all(f"SELECT e.ext, COUNT(*), SUM(e.size) FROM gp_export_file e JOIN "
                    f"gp_cloud_item ci ON ci.item_id=e.item_id WHERE ci.account_id=? AND "
                    f"ci.state='present' AND {current_exports_sql('e')} GROUP BY e.ext",
                    (account_id,)):
        if is_video_ext(r[0]):
            s["exported_videos"] += int(r[1])
        else:
            s["exported_photos"] += int(r[1])
        s["export_bytes"] += int(r[2] or 0)
    s["local_media"] = int(gp.scalar(
        "SELECT COUNT(*) FROM gp_local_file l JOIN gp_library_root r ON r.root_id=l.root_id "
        "WHERE l.state IN ('ok','recheck') AND r.role<>'excluded'"))
    for ev in evaluations:
        it = ev.item
        if it.state != "present":
            continue
        s["items"] += 1
        s[category_of(ev)] += 1
        lvl = it.level
        s[{MatchLevel.EXACT: "exact", MatchLevel.PIXELS: "visual",
           MatchLevel.PERCEPTUAL: "probable", MatchLevel.METADATA: "candidates",
           MatchLevel.NONE: "missing"}[lvl]] += 1
        if lvl is MatchLevel.NONE or it.decision == Decision.PROTECT:
            s["protected"] += 1
        if any(f.assoc != "ok" for f in it.files) or "ambiguous" in it.flags:
            s["ambiguous"] += 1
        refused = {int(o.check) for o in ev.eligibility.refusals()}
        if lvl is MatchLevel.EXACT and refused & {1, 2, 4, 9}:
            s["backup_failed"] += 1
        if it.url:
            s["cloud_identified"] += 1
        if any(f.cloud_better and not f.proven for f in it.files):
            s["google_better"] += 1
        if ev.color == Color.GREEN:
            s["eligible"] += 1
            s["eligible_bytes"] += it.export_bytes
            if any(f.similar_proof for f in it.files):
                s["eligible_similar"] += 1
        elif ev.color == Color.ORANGE:
            s["manual_review"] += 1
        elif ev.color == Color.GREY:
            s["excluded"] += 1
        if it.decision == Decision.APPROVE and lvl is not MatchLevel.EXACT:
            s["manual_approved"] += 1
    return dict(s)


def run_dry_run(gp: GPStore, cfg: GPhotosConfig, account_ids: list[int], evaluator: Evaluator,
                report_root: Path | None = None, token: ControlToken | None = None,
                sink: EventSink = null_sink) -> list[DryRunResult]:
    """Simulate the cleanup for each account (several accounts in one pass)."""
    from trieur.gphotos.reports import write_dryrun_reports

    token = token or ControlToken()
    out: list[DryRunResult] = []
    for account_id in account_ids:
        email = gp.account_email(account_id)
        sink(PhaseEvent(Phase.PLAN, f"Simulation du nettoyage : {email}"))
        items = load_items(gp, account_id)
        progress = Progress(sink, Phase.PLAN, total=len(items))
        evaluations: list[ItemEvaluation] = []
        for it in items:
            token.checkpoint()
            evaluations.append(evaluator.evaluate(it))
            progress.advance(current=it.title)
        last_import = int(gp.scalar("SELECT MAX(import_id) FROM gp_takeout_import WHERE "
                                    "account_id=? AND state='done'", (account_id,), 0))
        fp = plan_fingerprint(cfg, email, last_import, evaluations)
        stats = compute_stats(gp, account_id, evaluations)
        with gp.tx() as c:
            dryrun_id = int(c.execute(
                "INSERT INTO gp_dryrun(account_id,created,fingerprint,settings_json,stats_json) "
                "VALUES(?,?,?,?,?)", (account_id, now_iso(), fp, json.dumps(
                    {"config": cfg.to_dict(), "base": _base_fingerprint(cfg, email, last_import)},
                    ensure_ascii=False), json.dumps(stats))).lastrowid or 0)
            c.executemany(
                "INSERT INTO gp_eligibility(dryrun_id,item_id,level,results_json,eligible,color,"
                "export_bytes,digest) VALUES(?,?,?,?,?,?,?,?)",
                [(dryrun_id, ev.item.item_id, int(ev.item.level), json.dumps(
                    [[int(o.check), str(o.result), o.reason] for o in ev.eligibility.outcomes],
                    ensure_ascii=False), int(ev.color == Color.GREEN), str(ev.color),
                  ev.item.export_bytes, item_digest(ev) if ev.color == Color.GREEN else "")
                 for ev in evaluations])
        res = DryRunResult(dryrun_id, account_id, email, stats, fp, evaluations=evaluations)
        if report_root is not None:
            sink(PhaseEvent(Phase.REPORT, "Rapports de simulation"))
            rdir = write_dryrun_reports(gp, dryrun_id, report_root)
            res.report_dir = str(rdir)
            with gp.tx() as c:
                c.execute("UPDATE gp_dryrun SET report_dir=? WHERE dryrun_id=?",
                          (str(rdir), dryrun_id))
        out.append(res)
    return out


def approve(gp: GPStore, dryrun_id: int, *, typed: str, account_confirmed: str,
            sync_disabled_ack: bool, trash_semantics_ack: bool, report_opened: bool,
            lang: str = "fr") -> None:
    """Record the explicit approval of a dry run. Every condition is mandatory."""
    row = gp.one("SELECT * FROM gp_dryrun WHERE dryrun_id=?", (dryrun_id,))
    if row is None:
        raise ApprovalError("Simulation inconnue.")
    count = int(gp.scalar("SELECT COUNT(*) FROM gp_eligibility WHERE dryrun_id=? AND "
                          "eligible=1", (dryrun_id,)))
    if count == 0:
        raise ApprovalError("Aucun élément éligible : rien à approuver.")
    email = gp.account_email(int(row["account_id"]))
    problems = []
    if not report_opened:
        problems.append("le rapport de simulation n'a pas été ouvert")
    if typed.strip() != expected_phrase(count, lang):
        problems.append("la phrase de confirmation ne correspond pas")
    if account_confirmed.strip().casefold() != email.casefold():
        problems.append("le compte Google confirmé ne correspond pas")
    if not sync_disabled_ack:
        problems.append("la sauvegarde automatique des appareils n'est pas confirmée désactivée")
    if not trash_semantics_ack:
        problems.append("l'avertissement sur la corbeille n'est pas accepté")
    if problems:
        raise ApprovalError(f"Approbation refusée : {'; '.join(problems)}.")
    with gp.tx() as c:
        c.execute("UPDATE gp_dryrun SET approved_at=?, approval_json=? WHERE dryrun_id=?",
                  (now_iso(), json.dumps({"typed": typed, "account": email, "count": count,
                                          "sync_ack": True, "trash_ack": True},
                                         ensure_ascii=False), dryrun_id))
    gp.attest("approval", email, f"simulation {dryrun_id}, {count} éléments")


def approval_is_current(gp: GPStore, cfg: GPhotosConfig, dryrun_id: int,
                        evaluator: Evaluator) -> tuple[bool, str]:
    """True if the approved dry run still describes the present state exactly."""
    row = gp.one("SELECT * FROM gp_dryrun WHERE dryrun_id=?", (dryrun_id,))
    if row is None:
        return False, "Simulation inconnue."
    if not row["approved_at"]:
        return False, "Simulation non approuvée."
    newer = gp.scalar("SELECT MAX(dryrun_id) FROM gp_dryrun WHERE account_id=?",
                      (row["account_id"],), 0)
    if int(newer) != dryrun_id:
        return False, "Une simulation plus récente existe : approuvez-la."
    account_id = int(row["account_id"])
    email = gp.account_email(account_id)
    last_import = int(gp.scalar("SELECT MAX(import_id) FROM gp_takeout_import WHERE "
                                "account_id=? AND state='done'", (account_id,), 0))
    try:
        base = json.loads(row["settings_json"]).get("base", "")
    except ValueError:
        base = ""
    if base != _base_fingerprint(cfg, email, last_import):
        return False, ("Les sources, la politique ou les imports ont changé depuis la "
                       "simulation : une nouvelle simulation est requise.")
    from trieur.gphotos.cleanup.runner import finished_items

    done = finished_items(gp, account_id)
    approved = {int(r[0]): r[1] for r in gp.all(
        "SELECT item_id, digest FROM gp_eligibility WHERE dryrun_id=? AND eligible=1",
        (dryrun_id,)) if int(r[0]) not in done}
    if not approved:
        return True, ""
    for it in load_items(gp, account_id, list(approved)):
        ev = evaluator.evaluate(it)
        if not ev.eligibility.eligible_for_dry_run or item_digest(ev) != approved[it.item_id]:
            return False, (f"L'élément « {it.title} » a changé depuis la simulation : une "
                           "nouvelle simulation est requise.")
    return True, ""


def eligible_items(gp: GPStore, dryrun_id: int) -> list[int]:
    return [int(r[0]) for r in gp.all("SELECT item_id FROM gp_eligibility WHERE dryrun_id=? "
                                      "AND eligible=1 ORDER BY item_id", (dryrun_id,))]


def stats_of(gp: GPStore, dryrun_id: int) -> dict[str, Any]:
    raw = gp.scalar("SELECT stats_json FROM gp_dryrun WHERE dryrun_id=?", (dryrun_id,), "{}")
    data: dict[str, Any] = json.loads(str(raw))
    return data
