"""Cleanup tab: per-account dry runs, approval, browser login, campaigns, manual list."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from trieur import i18n
from trieur.gphotos.api import ApprovalError, GPhotosEngine, expected_phrase
from trieur.gphotos.config import GPhotosConfig
from trieur.gui.common import human_int, open_path, tr
from trieur.gui.gphotos.common import STAT_LABELS

TRASH_URL = "https://photos.google.com/trash"


class ApprovalDialog(QDialog):
    """Explicit approval of one account's dry run: nothing is preselected."""

    def __init__(self, parent: QWidget | None, gpe: GPhotosEngine, dryrun_id: int,
                 email: str, report_opened: bool) -> None:
        super().__init__(parent)
        self.gpe, self.dryrun_id, self.report_opened = gpe, dryrun_id, report_opened
        self.setWindowTitle(tr("Approuver la mise à la corbeille"))
        self.count = gpe.eligible_count(dryrun_id)
        self.lang = i18n.language()
        lay = QVBoxLayout(self)
        stats = gpe.dry_run_stats(dryrun_id)
        lay.addWidget(QLabel("<b>" + tr("Compte :") + f"</b> {email}<br><b>"
                             + tr("Éléments éligibles :") + f"</b> {human_int(self.count)}"))
        summary = QLabel("<br>".join(f"{tr(label)} : {human_int(int(stats.get(key, 0)))}"
                                     for key, label in STAT_LABELS if key in stats))
        lay.addWidget(summary)
        warn = QLabel(tr(
            "<b>Avant d'approuver :</b><ul>"
            "<li>Désactivez la sauvegarde automatique Google Photos sur vos téléphones et "
            "tablettes : sinon les photos supprimées peuvent être renvoyées dans le cloud.</li>"
            "<li>Les éléments vont dans la corbeille Google Photos, d'où ils restent "
            "récupérables environ 60 jours. L'application ne vide jamais la corbeille.</li>"
            "<li>Une photo mise à la corbeille disparaît aussi des albums partagés et des "
            "appareils synchronisés.</li>"
            "<li>Seuls les doublons exacts (SHA-256 identique, vérifié juste avant) sont "
            "traités automatiquement ; un lot pilote est demandé la première fois.</li></ul>"))
        warn.setWordWrap(True)
        warn.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(warn)
        if not report_opened:
            missing = QLabel("<span style='color:#c62828'>" + tr(
                "Ouvrez d'abord le rapport de simulation de ce compte (bouton « Ouvrir le "
                "rapport »).") + "</span>")
            missing.setWordWrap(True)
            lay.addWidget(missing)
        form = QFormLayout()
        self.phrase = QLineEdit()
        self.phrase.setPlaceholderText(expected_phrase(self.count, self.lang))
        self.account = QLineEdit()
        self.account.setPlaceholderText(tr("adresse du compte Google"))
        form.addRow(tr("Recopiez exactement : ") + expected_phrase(self.count, self.lang),
                    self.phrase)
        form.addRow(tr("Confirmez le compte Google :"), self.account)
        lay.addLayout(form)
        self.sync_ack = QCheckBox(tr("J'ai désactivé la sauvegarde automatique sur mes appareils"))
        self.trash_ack = QCheckBox(tr("J'ai compris que les éléments vont dans la corbeille "
                                      "Google Photos et que je dois la vider moi-même"))
        lay.addWidget(self.sync_ack)
        lay.addWidget(self.trash_ack)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setStyleSheet("color:#c62828")
        lay.addWidget(self.error)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.ok = bb.addButton(tr("Approuver"), QDialogButtonBox.ButtonRole.AcceptRole)
        bb.accepted.connect(self._approve)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _approve(self) -> None:
        try:
            self.gpe.approve(self.dryrun_id, typed=self.phrase.text(),
                             account_confirmed=self.account.text(),
                             sync_disabled_ack=self.sync_ack.isChecked(),
                             trash_semantics_ack=self.trash_ack.isChecked(),
                             report_opened=self.report_opened, lang=self.lang)
        except ApprovalError as exc:
            self.error.setText(tr(str(exc)))
            return
        self.accept()


class CleanupPage(QWidget):
    dry_run_requested = Signal()
    cleanup_requested = Signal(list)  # dry run ids
    pause_requested = Signal()
    resume_requested = Signal()
    cancel_requested = Signal()
    audit_requested = Signal()

    COLS = ("Compte", "Simulation", "Éligibles", "Approbation", "Lot pilote",
            "Déjà à la corbeille")

    def __init__(self, gpe: GPhotosEngine) -> None:
        super().__init__()
        self.gpe = gpe
        self.cfg = GPhotosConfig()
        self.reports_opened: set[int] = set()
        self.rows: list[dict[str, Any]] = []
        lay = QVBoxLayout(self)
        intro = QLabel(tr(
            "Chaque compte a sa propre simulation, son propre navigateur (profil dédié) et ses "
            "propres rapports. Les comptes approuvés sont traités en même temps. Connectez-"
            "vous vous-même dans la fenêtre du navigateur : l'application ne voit jamais votre "
            "mot de passe."))
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels([tr(c) for c in self.COLS])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._selection)
        lay.addWidget(self.table, 2)
        row1 = QHBoxLayout()
        self.dry_btn = QPushButton(tr("Refaire la simulation (tous les comptes)"))
        self.report_btn = QPushButton(tr("Ouvrir le rapport"))
        self.approve_btn = QPushButton(tr("Approuver…"))
        self.login_btn = QPushButton(tr("Ouvrir le navigateur de connexion"))
        self.pilot_btn = QPushButton(tr("J'ai vérifié le lot pilote"))
        for b in (self.dry_btn, self.report_btn, self.approve_btn, self.login_btn,
                  self.pilot_btn):
            row1.addWidget(b)
        lay.addLayout(row1)
        row2 = QHBoxLayout()
        self.start_btn = QPushButton(tr("Démarrer le nettoyage des comptes approuvés"))
        self.start_btn.setStyleSheet("font-weight:bold")
        self.pause_btn = QPushButton(tr("Pause"))
        self.resume_btn = QPushButton(tr("Reprendre"))
        self.cancel_btn = QPushButton(tr("Arrêter"))
        self.trash_btn = QPushButton(tr("Ouvrir la corbeille Google Photos"))
        self.audit_btn = QPushButton(tr("Exporter le journal d'audit"))
        for b in (self.start_btn, self.pause_btn, self.resume_btn, self.cancel_btn,
                  self.trash_btn, self.audit_btn):
            row2.addWidget(b)
        lay.addLayout(row2)
        self.status = QLabel()
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        manual = QGroupBox(tr("Suppression manuelle : liens directs des éléments éligibles et "
                              "des éléments approuvés en revue"))
        ml = QVBoxLayout(manual)
        self.manual = QListWidget()
        self.manual.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.manual.itemDoubleClicked.connect(lambda it: self._open_url(it.data(256)))
        ml.addWidget(self.manual)
        mb = QHBoxLayout()
        self.open_link_btn = QPushButton(tr("Ouvrir le lien"))
        self.manual_done_btn = QPushButton(tr("Je les ai supprimés moi-même"))
        mb.addWidget(self.open_link_btn)
        mb.addWidget(self.manual_done_btn)
        mb.addStretch(1)
        ml.addLayout(mb)
        lay.addWidget(manual, 2)
        lay.addWidget(QLabel(tr("Journal")))
        self.log = QListWidget()
        lay.addWidget(self.log, 1)

        self.dry_btn.clicked.connect(self.dry_run_requested.emit)
        self.report_btn.clicked.connect(self._open_report)
        self.approve_btn.clicked.connect(self._approve)
        self.login_btn.clicked.connect(self._login)
        self.pilot_btn.clicked.connect(self._pilot)
        self.start_btn.clicked.connect(self._start)
        self.pause_btn.clicked.connect(self.pause_requested.emit)
        self.resume_btn.clicked.connect(self.resume_requested.emit)
        self.cancel_btn.clicked.connect(self.cancel_requested.emit)
        self.trash_btn.clicked.connect(lambda: self._open_url(TRASH_URL))
        self.audit_btn.clicked.connect(self.audit_requested.emit)
        self.open_link_btn.clicked.connect(self._open_selected_links)
        self.manual_done_btn.clicked.connect(self._manual_done)
        self.set_busy(False)

    # -------------------------------------------------------------- state
    def set_config(self, cfg: GPhotosConfig) -> None:
        self.cfg = cfg
        self.refresh()

    def refresh(self) -> None:
        last = self.gpe.last_dry_runs()
        self.rows = []
        accounts = [(self.gpe.account_id(a.email, a.label), a.email)
                    for a in self.cfg.accounts]
        self.table.setRowCount(0)
        for acc_id, email in accounts:
            dr = last.get(acc_id)
            row: dict[str, Any] = {"account_id": acc_id, "email": email,
                                   "dryrun_id": int(dr["dryrun_id"]) if dr else 0}
            if dr is None:
                cells = [email, tr("aucune"), "—", "—", "—", "—"]
            else:
                did = row["dryrun_id"]
                eligible = self.gpe.eligible_count(did)
                ok, why = (self.gpe.approval_status(self.cfg, did) if dr["approved_at"]
                           else (False, tr("non approuvée")))
                row.update(eligible=eligible, approved=ok)
                pilot = self.gpe.pilot_needed(acc_id)
                trashed = self.gpe.trashed_count(acc_id)
                cells = [email, f"n° {did} — {dr['created'][:16].replace('T', ' ')}",
                         human_int(eligible),
                         tr("valide") if ok else tr(why),
                         tr("à vérifier") if pilot else tr("vérifié"),
                         human_int(int(trashed or 0))]
            self.rows.append(row)
            i = self.table.rowCount()
            self.table.insertRow(i)
            for j, c in enumerate(cells):
                self.table.setItem(i, j, QTableWidgetItem(str(c)))
        if self.rows and not self.table.selectedItems():
            self.table.selectRow(0)
        self._selection()

    def set_busy(self, busy: bool) -> None:
        self.busy = busy
        for b in (self.dry_btn, self.approve_btn, self.start_btn, self.manual_done_btn,
                  self.pilot_btn):
            b.setEnabled(not busy)
        for b in (self.pause_btn, self.resume_btn, self.cancel_btn):
            b.setEnabled(busy)

    def add_log(self, text: str) -> None:
        self.log.addItem(text)
        self.log.scrollToBottom()

    def _current(self) -> dict[str, Any] | None:
        i = self.table.currentRow()
        return self.rows[i] if 0 <= i < len(self.rows) else None

    def _selection(self) -> None:
        row = self._current()
        self.manual.clear()
        if row is None:
            self.status.setText(tr("Ajoutez un compte Google dans l'onglet Sources."))
            return
        for it in self.gpe.manual_items(row["account_id"]):
            li = QListWidgetItem(f"{it['title']} — {it['url']}")
            li.setData(256, it["url"])
            li.setData(257, int(it["item_id"]))
            self.manual.addItem(li)
        approved = [r for r in self.rows if r.get("approved")]
        self.status.setText(tr("Comptes approuvés prêts : {}").format(len(approved))
                            if approved else
                            tr("Aucun compte approuvé : lancez une simulation, ouvrez son "
                               "rapport, puis approuvez-la."))

    # -------------------------------------------------------------- actions
    def _open_url(self, url: str) -> None:
        if url and url.startswith("https://photos.google.com/"):
            QDesktopServices.openUrl(QUrl(url))

    def _open_report(self) -> None:
        row = self._current()
        if row is None or not row["dryrun_id"]:
            return
        rdir = self.gpe.dry_run_report_dir(row["dryrun_id"])
        page = Path(rdir) / "rapport.html" if rdir else None
        if page is None or not page.exists():
            QMessageBox.warning(self, tr("Rapport"), tr("Rapport introuvable : refaites la "
                                                        "simulation."))
            return
        self.reports_opened.add(row["dryrun_id"])
        open_path(str(page))

    def _approve(self) -> None:
        row = self._current()
        if row is None or not row["dryrun_id"]:
            return
        if not row.get("eligible"):
            QMessageBox.information(self, tr("Approuver"),
                                    tr("Aucun élément éligible : rien à approuver."))
            return
        dlg = ApprovalDialog(self, self.gpe, row["dryrun_id"], row["email"],
                             row["dryrun_id"] in self.reports_opened)
        if dlg.exec():
            self.add_log(tr("Simulation approuvée pour {}").format(row["email"]))
            self.refresh()

    def _login(self) -> None:
        row = self._current()
        if row is None:
            return
        try:
            self.gpe.open_login_browser(self.cfg, row["email"])
        except Exception as exc:  # noqa: BLE001 - shown to the user
            QMessageBox.warning(self, tr("Navigateur"), tr(str(exc)))
            return
        self.add_log(tr("Navigateur ouvert pour {} : connectez-vous vous-même, puis laissez "
                        "la fenêtre ouverte.").format(row["email"]))

    def _pilot(self) -> None:
        row = self._current()
        if row is None or not self.gpe.pilot_needed(row["account_id"]):
            return
        answer = QMessageBox.question(
            self, tr("Lot pilote"),
            tr("Avez-vous ouvert la corbeille Google Photos et vérifié que les éléments du lot "
               "pilote sont bien ceux attendus, et que les copies locales sont intactes ?"))
        if answer == QMessageBox.StandardButton.Yes:
            self.gpe.confirm_pilot(row["account_id"])
            self.refresh()

    def _start(self) -> None:
        ids = [r["dryrun_id"] for r in self.rows if r.get("approved")]
        if not ids:
            QMessageBox.information(self, tr("Nettoyage"),
                                    tr("Aucun compte approuvé : lancez une simulation, ouvrez "
                                       "son rapport, puis approuvez-la."))
            return
        names = ", ".join(r["email"] for r in self.rows if r.get("approved"))
        answer = QMessageBox.question(
            self, tr("Nettoyage"),
            tr("Démarrer la mise à la corbeille pour : {} ?\nChaque élément est revérifié "
               "juste avant (copies locales, hash du téléchargement, compte connecté).")
            .format(names))
        if answer == QMessageBox.StandardButton.Yes:
            self.cleanup_requested.emit(ids)

    def _open_selected_links(self) -> None:
        for it in self.manual.selectedItems()[:20]:
            self._open_url(str(it.data(256)))

    def _manual_done(self) -> None:
        row = self._current()
        ids = [int(it.data(257)) for it in self.manual.selectedItems()]
        if row is None or not ids:
            return
        answer = QMessageBox.question(
            self, tr("Suppression manuelle"),
            tr("Confirmez-vous avoir mis vous-même ces {} élément(s) à la corbeille ? Ce sera "
               "noté comme déclaré, non vérifié.").format(len(ids)))
        if answer == QMessageBox.StandardButton.Yes:
            self.gpe.declare_manual_done(row["account_id"], ids)
            self.refresh()

    @staticmethod
    def describe(result: dict[int, Any]) -> list[str]:
        lines = []
        for dryrun_id, r in result.items():
            if isinstance(r, str):
                lines.append(tr("Simulation {} : {}").format(dryrun_id, tr(r)))
            else:
                text = tr("Simulation {} : {} à la corbeille, {} échec(s), {} ignoré(s)").format(
                    dryrun_id, r.trashed, r.failed, r.skipped)
                if r.message:
                    text += " — " + tr(r.message)
                lines.append(text)
        return lines
