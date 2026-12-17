"""CSV, JSON and HTML reports of dry runs and cleanup campaigns, and the audit export.

One row per cloud item. Reports are written in the application data folder, one
folder per account, so several accounts never mix.
"""

from __future__ import annotations

import csv
import html
import json
import re
from pathlib import Path
from typing import Any

from trieur.core.store import now_iso
from trieur.gphotos.db import GPStore
from trieur.gphotos.importer import current_exports_sql
from trieur.gphotos.models import Check
from trieur.i18n import tr as _t

CHECK_LABELS = {
    1: "Copie binaire exacte en bibliothèque permanente",
    2: "Fichier local accessible",
    3: "SHA-256 recalculé juste avant la suppression",
    4: "Pas dans un dossier temporaire",
    5: "Élément cloud identifié de façon unique",
    6: "Élément cloud vérifié indépendamment",
    7: "Aucune ambiguïté",
    8: "Métadonnées préservées",
    9: "Politique de sauvegarde satisfaite",
}
LEVEL_LABELS = {1: "copie binaire exacte", 2: "contenu visuel identique",
                3: "correspondance probable", 4: "candidat (métadonnées)", 5: "aucune"}

COLUMNS = (
    "item_id", "account", "cloud_url", "title", "capture_date", "match_level", "match_method",
    "local_paths", "devices", "export_sha256", "verified_sha256", "export_size", "eligible",
    "color", *[f"check_{i}" for i in range(1, 10)], "refusal_reasons", "decision",
    "approval", "deletion_result", "timestamps", "errors",
)


CSS = ("\nbody{font-family:Segoe UI,sans-serif;margin:2em}table{border-collapse:collapse}"
       "td,th{border:1px solid #ccc;padding:3px 8px;text-align:left}.note{color:#555}")


def account_dir_name(email: str) -> str:
    return re.sub(r"[^a-z0-9._-]+", "_", email.casefold()) or "compte"


def _rows(gp: GPStore, dryrun_id: int, run_id: int | None = None) -> list[dict[str, Any]]:
    dr = gp.one("SELECT * FROM gp_dryrun WHERE dryrun_id=?", (dryrun_id,))
    assert dr is not None
    email = gp.account_email(int(dr["account_id"]))
    approved = bool(dr["approved_at"])
    copies: dict[int, list[tuple[str, str]]] = {}
    for r in gp.all(f"SELECT e.item_id, l.path, l.device_id FROM gp_match m JOIN gp_export_file e "
                    f"ON e.export_id=m.export_id JOIN gp_local_file l ON l.file_id=m.file_id "
                    f"WHERE m.level=1 AND {current_exports_sql('e')}"):
        copies.setdefault(int(r[0]), []).append((r[1], r[2]))
    methods: dict[int, str] = {}
    for r in gp.all(f"SELECT e.item_id, m.level, m.detail FROM gp_match m JOIN gp_export_file e "
                    f"ON e.export_id=m.export_id WHERE {current_exports_sql('e')} "
                    f"ORDER BY m.level DESC"):
        methods[int(r[0])] = f"{LEVEL_LABELS.get(int(r[1]), '')} ({r[2]})"
    shas: dict[int, list[str]] = {}
    for r in gp.all(f"SELECT e.item_id, e.sha256 FROM gp_export_file e WHERE "
                    f"{current_exports_sql('e')}"):
        if r[1] and r[1] not in shas.setdefault(int(r[0]), []):
            shas[int(r[0])].append(r[1])
    actions: dict[int, list[Any]] = {}
    if run_id is not None:
        for a in gp.all("SELECT * FROM gp_action WHERE run_id=? ORDER BY action_id", (run_id,)):
            actions.setdefault(int(a["item_id"]), []).append(a)
    out = []
    for r in gp.all("SELECT g.*, ci.url, ci.title, ci.taken_ts, ci.decision FROM gp_eligibility g "
                    "JOIN gp_cloud_item ci ON ci.item_id=g.item_id WHERE g.dryrun_id=? "
                    "ORDER BY g.item_id", (dryrun_id,)):
        item_id = int(r["item_id"])
        results = json.loads(r["results_json"])
        by_check: dict[int, str] = {}
        reasons: list[str] = []
        for check, result, reason in results:
            prev = by_check.get(int(check))
            if prev is None or result in ("fail", "unverified"):
                by_check[int(check)] = result
            if result in ("fail", "unverified") and reason:
                reasons.append(f"{int(check)}: {reason}")
        acts = actions.get(item_id, [])
        verified = next((a["cloud_sha"] for a in reversed(acts) if a["cloud_sha"]), "")
        final = acts[-1]["state"] if acts else ""
        errors = "; ".join(a["error"] for a in acts if a["error"])
        cp = copies.get(item_id, [])
        out.append({
            "item_id": item_id, "account": email, "cloud_url": r["url"], "title": r["title"],
            "capture_date": r["taken_ts"] or "", "match_level": r["level"],
            "match_method": methods.get(item_id, LEVEL_LABELS[5]),
            "local_paths": " | ".join(p for p, _ in cp),
            "devices": " | ".join(sorted({d for _, d in cp if d})),
            "export_sha256": ",".join(shas.get(item_id, [])), "verified_sha256": verified,
            "export_size": r["export_bytes"], "eligible": int(r["eligible"]),
            "color": r["color"], **{f"check_{i}": by_check.get(i, "") for i in range(1, 10)},
            "refusal_reasons": "; ".join(reasons), "decision": r["decision"],
            "approval": "approuvé" if approved and r["eligible"] else "",
            "deletion_result": final,
            "timestamps": " ".join(f"{a['step']}:{a['state']}@{a['ts']}" for a in acts),
            "errors": errors,
        })
    return out


def _stats_html(stats: dict[str, Any]) -> str:
    labels = {
        "exported_photos": "Photos exportées", "exported_videos": "Vidéos exportées",
        "local_media": "Médias locaux indexés", "exact": "Copies binaires exactes",
        "visual": "Contenu visuel identique", "probable": "Correspondances probables",
        "candidates": "Candidats (métadonnées)", "missing": "Absents en local",
        "protected": "Protégés (gardés dans le cloud)", "ambiguous": "Ambigus", "backup_failed":
        "Échecs de vérification de sauvegarde", "cloud_identified": "Éléments cloud identifiés",
        "eligible": "Éligibles à la suppression",
        "eligible_bytes": "Volume exporté éligible (octets)",
        "manual_review": "Revue manuelle", "excluded": "Exclus",
        "eligible_similar": "Dont photos quasi identiques (meilleure qualité en local)",
        "google_better": "Meilleure version sur Google (gardée)",
    }
    rows = "".join(f"<tr><td>{html.escape(_t(v))}</td><td>{html.escape(str(stats.get(k, 0)))}</td>"
                   f"</tr>" for k, v in labels.items())
    return f"<table>{rows}</table>"


def write_dryrun_reports(gp: GPStore, dryrun_id: int, root: Path,
                         run_id: int | None = None) -> Path:
    dr = gp.one("SELECT * FROM gp_dryrun WHERE dryrun_id=?", (dryrun_id,))
    assert dr is not None
    email = gp.account_email(int(dr["account_id"]))
    kind = f"campagne-{run_id}" if run_id is not None else f"simulation-{dryrun_id}"
    rdir = root / account_dir_name(email) / kind
    rdir.mkdir(parents=True, exist_ok=True)
    rows = _rows(gp, dryrun_id, run_id)
    with open(rdir / "elements.csv", "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(COLUMNS), delimiter=";")
        w.writeheader()
        w.writerows(rows)
    stats = json.loads(dr["stats_json"])
    summary: dict[str, Any] = {
        "account": email, "dry_run": dryrun_id, "campaign": run_id, "generated": now_iso(),
        "fingerprint": dr["fingerprint"], "approved_at": dr["approved_at"], "stats": stats,
        "quota_note": ("Le volume exporté n'est pas le quota Google récupéré : les médias "
                       "« Économiseur d'espace » envoyés avant le 1er juin 2021 ne comptent pas "
                       "dans le quota, et l'espace n'est rendu qu'après la purge de la corbeille."),
        "checks": CHECK_LABELS,
    }
    if run_id is not None:
        summary["campaign_stats"] = campaign_stats(gp, run_id)
    with open(rdir / "elements.json", "w", encoding="utf-8") as fh:
        json.dump({"summary": summary, "items": rows}, fh, ensure_ascii=False, indent=1)
    title = _t("Rapport de campagne" if run_id is not None else "Rapport de simulation") + \
        f" — {email}"
    body = [f"<h1>{html.escape(title)}</h1>",
            f"<p>{html.escape(summary['generated'])} · {html.escape(_t('Simulation'))} "
            f"{dryrun_id}</p>",
            f"<h2>{html.escape(_t('Synthèse'))}</h2>", _stats_html(stats),
            f"<p class=note>{html.escape(_t(summary['quota_note']))}</p>"]
    if run_id is not None:
        cs = summary["campaign_stats"]
        body.append(f"<h2>{html.escape(_t('Campagne'))}</h2><table>" + "".join(
            f"<tr><td>{html.escape(_t(k))}</td><td>{v}</td></tr>" for k, v in cs.items())
            + "</table>")
    refused = [r for r in rows if not r["eligible"]][:2000]
    head = "".join(f"<th>{html.escape(_t(h))}</th>" for h in ("Élément", "Couleur", "Motifs"))
    body.append(f"<h2>{html.escape(_t('Éléments non éligibles (2 000 premiers)'))}</h2>"
                f"<table><tr>{head}</tr>" + "".join(
                    f"<tr><td>{html.escape(str(r['title']))}</td><td>{r['color']}</td>"
                    f"<td>{html.escape(_t(r['refusal_reasons']))}</td></tr>" for r in refused)
                + "</table>")
    page = ("<!doctype html><meta charset=utf-8><title>" + html.escape(title) + "</title>"
            "<style>" + CSS + "</style>" + "".join(body))
    (rdir / "rapport.html").write_text(page, encoding="utf-8")
    return rdir


def campaign_stats(gp: GPStore, run_id: int) -> dict[str, int]:
    last: dict[int, Any] = {}
    for a in gp.all("SELECT * FROM gp_action WHERE run_id=? ORDER BY action_id", (run_id,)):
        last[int(a["item_id"])] = a
    out = {"tentés": len(last), "mis à la corbeille": 0, "en échec": 0, "ignorés": 0,
           "non confirmés": 0, "suivi manuel": 0, "déclarés par l'utilisateur": 0}
    for a in last.values():
        st = a["state"]
        if (st == "ok" and int(a["step"]) == 6) or st == "confirmed_after_resume":
            out["mis à la corbeille"] += 1
        elif st == "failed":
            out["en échec"] += 1
        elif st == "skipped":
            out["ignorés"] += 1
        elif st == "unconfirmed":
            out["non confirmés"] += 1
        elif st == "manual_followup":
            out["suivi manuel"] += 1
        elif st == "user_declared":
            out["déclarés par l'utilisateur"] += 1
    return out


def export_audit(gp: GPStore, path: Path) -> int:
    rows = gp.all("SELECT a.*, ci.url, acc.email FROM gp_action a LEFT JOIN gp_cloud_item ci "
                  "ON ci.item_id=a.item_id LEFT JOIN gp_account acc ON acc.account_id="
                  "ci.account_id ORDER BY a.action_id")
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["action_id", "run_id", "item_id", "account", "url", "step", "state", "ts",
                    "local_sha", "export_sha", "cloud_sha", "error", "evidence"])
        for r in rows:
            w.writerow([r["action_id"], r["run_id"], r["item_id"], r["email"], r["url"],
                        r["step"], r["state"], r["ts"], r["local_sha"], r["export_sha"],
                        r["cloud_sha"], r["error"], r["evidence_json"]])
    return len(rows)


def export_results(rows: list[dict[str, Any]], emails: dict[int, str], path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["item_id", "account", "title", "url", "level", "color", "eligible",
                    "local_paths", "export_bytes", "refusals"])
        for r in rows:
            refusals = "; ".join(f"{c}: {why}" for c, res, why in r["results"] if res != "pass")
            w.writerow([r["item_id"], emails.get(int(r["account_id"]), ""), r["title"],
                        r["url"], r["level"], r["color"], r["eligible"], r["local_paths"] or "",
                        r["export_bytes"], refusals])
    return len(rows)


def check_label(check: Check | int) -> str:
    return CHECK_LABELS.get(int(check), str(int(check)))
