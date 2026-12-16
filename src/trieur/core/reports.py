"""CSV and HTML reports, operation manifest. Written only in the app data directory.

Reports are streamed from the store, so their size does not depend on memory.
The HTML report is self-contained (no external resource, no script).
"""

from __future__ import annotations

import csv
import html
import json
import os
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

from trieur import __version__
from trieur.core.models import DATE_SOURCE_LEVEL, DateSource, Mode, RunInfo
from trieur.core.planner import reliability_label
from trieur.core.store import Store
from trieur.i18n import language
from trieur.i18n import tr as _t

CSV_NAME = "rapport.csv"
HTML_NAME = "rapport.html"
MANIFEST_NAME = "manifest.jsonl"

CSV_COLUMNS = (
    "Chemin source", "Chemin de destination", "Date retenue", "Source de la date",
    "Champ de métadonnée", "Fiabilité", "Type", "Taille (octets)", "Détection de doublons",
    "Groupe de doublons", "Conflit de nom", "Variante probable", "Action", "Statut",
    "Vérification", "Erreurs", "Avertissements",
)

DATE_SOURCE_LABELS = {
    DateSource.EXIF_ORIGINAL.value: "EXIF DateTimeOriginal",
    DateSource.EXIF_CREATE.value: "EXIF CreateDate",
    DateSource.XMP_IPTC.value: "XMP / IPTC",
    DateSource.VIDEO.value: "Métadonnées vidéo",
    DateSource.FILENAME.value: "Nom de fichier",
    DateSource.FILESYSTEM.value: "Date de modification",
    DateSource.MANUAL.value: "Manuel",
    DateSource.NONE.value: "Aucune",
}
DUP_LABELS = {
    "unique": "Unique", "original": "Original (doublons détectés)",
    "identical": "Identique à un autre fichier", "in_destination": "Déjà présent en destination",
}
ACTION_LABELS = {
    "transfer": "Copier / déplacer", "transfer_duplicate": "Vers _Duplicates",
    "skip_duplicate": "Ignoré (doublon)", "skip_present": "Ignoré (déjà présent)",
    "skip_in_place": "Déjà à sa place",
    "skip_orphan": "Laissé en place (sidecar orphelin)",
    "skip_offline": "Ignoré (fichier en ligne uniquement)", "excluded": "Exclu manuellement",
    "error": "Erreur",
}
STATUS_LABELS = {
    "planned": "Prévu", "done": "Terminé", "skipped": "Ignoré", "failed": "Échec",
    "modified_since_preview": "Modifié depuis l'aperçu",
}
MODE_LABELS = {Mode.DRY_RUN: "Aperçu (dry run)", Mode.COPY: "Copie", Mode.MOVE: "Déplacement",
               Mode.UNDO: "Annulation"}
KIND_LABELS = {"photo": "Photo", "video": "Vidéo", "sidecar": "Fichier associé"}

assert set(DATE_SOURCE_LEVEL) == {DateSource(k) for k in DATE_SOURCE_LABELS}


class Manifest:
    """Append-only JSON-lines manifest, fsynced after each entry."""

    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def append(self, entry: dict[str, Any]) -> None:
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())

    def entries(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        out = []
        with open(self.path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue  # torn last line after a crash
        return out


def _verification(run: RunInfo, row: Any, journal: dict[int, Any]) -> str:
    if run.mode == Mode.DRY_RUN:
        return _t("Non exécuté (aperçu)")
    j = journal.get(row["item_id"])
    if j is None:
        return ""
    if j["state"] == "DONE" and j["dst_hash"] and j["src_hash"] == j["dst_hash"]:
        return _t("Vérifié (SHA-256)")
    if j["state"] == "DONE":
        return _t("Sans objet" if j["error"] else "Terminé")
    if j["state"] == "FAILED":
        return _t("Échec")
    return str(j["state"])


def report_rows(store: Store, run: RunInfo) -> Iterator[list[str]]:
    journal = {j["item_id"]: j for j in store.journal_rows(run.run_id)}
    for r in store.item_rows(run.run_id):
        err = r["error"]
        j = journal.get(r["item_id"])
        if j is not None and j["error"] and j["error"] not in err:
            err = (err + " | " + j["error"]).strip(" |")
        yield [
            r["path"], r["dest_path"], r["date"] or "",
            _t(DATE_SOURCE_LABELS.get(r["date_source"], r["date_source"])), r["date_field"],
            _t(reliability_label(r["reliability"])), _t(KIND_LABELS.get(r["kind"], r["kind"])),
            str(r["size"]), _t(DUP_LABELS.get(r["dup_status"], r["dup_status"])),
            r["dup_group"], _t("Oui") if r["renamed"] else "", _t("Oui") if r["variant"] else "",
            _t(ACTION_LABELS.get(r["action"], r["action"])),
            _t(STATUS_LABELS.get(r["status"], r["status"])), _verification(run, r, journal),
            _t(err), _t(r["warnings"]),
        ]


def write_csv(store: Store, run: RunInfo, path: Path, separator: str = ";") -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=separator, quoting=csv.QUOTE_MINIMAL)
        w.writerow([_t(c) for c in CSV_COLUMNS])
        for row in report_rows(store, run):
            w.writerow(row)
            n += 1
    return n


def _human(n: int) -> str:
    size = float(n)
    units = ("B", "KB", "MB", "GB", "TB") if language() == "en" else ("o", "Ko", "Mo", "Go", "To")
    for unit in units:
        if size < 1024 or unit == units[-1]:
            return f"{size:.1f} {unit}" if unit != units[0] else f"{int(size)} {unit}"
        size /= 1024
    return f"{n} {units[0]}"


_CSS = """
body{font-family:Segoe UI,Arial,sans-serif;margin:24px;color:#1d1d1f;background:#fafafa}
h1{font-size:22px} h2{font-size:17px;margin-top:28px}
.tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:10px}
.tile{background:#fff;border:1px solid #ddd;border-radius:8px;padding:10px}
.tile b{display:block;font-size:20px} .tile span{color:#555;font-size:12px}
table{border-collapse:collapse;width:100%;background:#fff;font-size:12px}
th,td{border:1px solid #ddd;padding:4px 6px;text-align:left;vertical-align:top}
th{background:#f0f0f0} td{word-break:break-all} .muted{color:#666}
"""


def write_html(store: Store, run: RunInfo, path: Path, limit: int = 2000) -> None:
    """Summary, dashboard and tables of errors, warnings and duplicates."""
    totals = json.loads(run.totals_json or "{}")
    cfg = json.loads(run.config_json or "{}")
    esc = html.escape
    parts = [
        f"<!DOCTYPE html><html lang='{language()}'><head><meta charset='utf-8'>",
        "<meta http-equiv='Content-Security-Policy' content=\"default-src 'none'; "
        "style-src 'unsafe-inline'\">",
        f"<title>{esc(_t('Rapport'))} {esc(run.run_id)}</title><style>{_CSS}</style></head>"
        "<body>",
        f"<h1>Trieur Photo : {esc(_t(MODE_LABELS.get(run.mode, run.mode.value)))}</h1>",
        _t("<p class='muted'>Exécution {} · début {} · fin {} · état {} · version {}</p>").format(
            esc(run.run_id), esc(run.started), esc(run.finished or "-"),
            esc(run.state.value), esc(__version__)),
        f"<p>{esc(_t('Sources :'))} " + esc(", ".join(cfg.get("sources", []))) + "<br>"
        + esc(_t("Destination :")) + " " + esc(str(cfg.get("destination", ""))) + "</p>",
        f"<h2>{esc(_t('Indicateurs'))}</h2><div class='tiles'>",
    ]
    labels = {
        "total_files": "Fichiers trouvés", "photos": "Photos", "videos": "Vidéos",
        "sidecars": "Fichiers associés", "total_bytes": "Volume total",
        "exif_dated": "Datés par EXIF", "other_metadata_dated": "Datés par autres métadonnées",
        "filename_dated": "Datés par le nom", "filesystem_dated": "Datés par le système",
        "undated": "Sans date fiable", "duplicates": "Doublons",
        "name_conflicts": "Conflits de nom",
        "errors": "Erreurs", "warnings": "Avertissements", "to_transfer": "À transférer",
        "required_bytes": "Espace requis", "done": "Terminés", "skipped": "Ignorés",
        "failed": "Échecs", "modified": "Modifiés depuis l'aperçu", "bytes_done": "Volume traité",
    }
    for k, v in totals.items():
        if k not in labels:
            continue
        val = _human(int(v)) if k.endswith("bytes") or k == "bytes_done" else f"{int(v):,}"
        if language() != "en":
            val = val.replace(",", " ")
        parts.append(f"<div class='tile'><b>{esc(val)}</b>"
                     f"<span>{esc(_t(labels[k]))}</span></div>")
    parts.append("</div>")
    parts.append(_t("<p>La liste complète des fichiers est dans <a href='{}'>{}</a>.</p>")
                 .format(CSV_NAME, CSV_NAME))

    def table(title: str, where: str, cols: list[tuple[str, str]]) -> None:
        rows = list(store.item_rows(run.run_id, where))
        parts.append(f"<h2>{esc(_t(title))} ({len(rows)})</h2>")
        if not rows:
            parts.append(_t("<p class='muted'>Aucun.</p>"))
            return
        parts.append("<table><tr>" + "".join(f"<th>{esc(_t(c[1]))}</th>" for c in cols)
                     + "</tr>")
        for r in rows[:limit]:
            cells = []
            for col, _ in cols:
                v = r[col]
                if col == "date_source":
                    v = _t(DATE_SOURCE_LABELS.get(v, v))
                elif col == "dup_status":
                    v = _t(DUP_LABELS.get(v, v))
                elif col == "action":
                    v = _t(ACTION_LABELS.get(v, v))
                elif col == "status":
                    v = _t(STATUS_LABELS.get(v, v))
                elif col in ("error", "warnings"):
                    v = _t(v or "")
                cells.append(f"<td>{esc(str(v if v is not None else ''))}</td>")
            parts.append("<tr>" + "".join(cells) + "</tr>")
        parts.append("</table>")
        if len(rows) > limit:
            parts.append(_t("<p class='muted'>… {} lignes de plus dans le CSV.</p>")
                         .format(len(rows) - limit))

    table("Erreurs", "(error<>'' OR status IN ('failed','modified_since_preview'))",
          [("path", "Fichier"), ("error", "Erreur"), ("status", "Statut")])
    table("Avertissements", "warnings<>''",
          [("path", "Fichier"), ("warnings", "Avertissement"), ("date", "Date"),
           ("date_source", "Source")])
    table("Doublons", "dup_status IN ('identical','in_destination','original')",
          [("dup_group", "Groupe"), ("path", "Fichier"), ("dup_status", "Statut"),
           ("action", "Action"), ("dest_path", "Destination")])
    parts.append(_t("<p class='muted'>Généré le {}</p></body></html>")
                 .format(esc(datetime.now().isoformat(timespec="seconds"))))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(parts), encoding="utf-8")


def write_reports(store: Store, run_id: str, report_dir: Path, separator: str = ";",
                  html_report: bool = True) -> dict[str, str]:
    run = store.get_run(run_id)
    if run is None:
        raise KeyError(run_id)
    report_dir.mkdir(parents=True, exist_ok=True)
    out = {"csv": str(report_dir / CSV_NAME)}
    write_csv(store, run, report_dir / CSV_NAME, separator)
    if html_report:
        write_html(store, run, report_dir / HTML_NAME)
        out["html"] = str(report_dir / HTML_NAME)
    if (report_dir / MANIFEST_NAME).exists():
        out["manifest"] = str(report_dir / MANIFEST_NAME)
    return out
