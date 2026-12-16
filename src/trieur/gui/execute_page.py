"""Step 3: confirmation, live progress, pause / resume / cancel, final summary."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from trieur.core.events import ItemEvent, ProgressEvent
from trieur.core.models import Mode, Stats
from trieur.gui.common import human_duration, human_int, human_size, open_path, tr


class ConfirmDialog(QDialog):
    """Summary shown before any real copy or move; a move needs an explicit tick."""

    def __init__(self, parent: QWidget, mode: Mode, stats: Stats, destination: str,
                 free: int | None, duplicate_policy: str):
        super().__init__(parent)
        self.setWindowTitle(tr("Confirmer l'opération"))
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        verb = tr("COPIER") if mode == Mode.COPY else tr("DÉPLACER")
        title = QLabel(f"<h3>{tr('Vous allez')} {verb} {human_int(stats.to_transfer)} "
                       f"{tr('fichier(s)')}</h3>")
        lay.addWidget(title)
        form = QFormLayout()
        form.addRow(tr("Mode :"), QLabel(tr("Copie (les originaux restent en place)")
                                         if mode == Mode.COPY else
                                         tr("Déplacement (les originaux sont retirés après "
                                            "vérification de la copie)")))
        form.addRow(tr("Fichiers :"), QLabel(human_int(stats.to_transfer)))
        form.addRow(tr("Volume :"), QLabel(human_size(stats.required_bytes)))
        form.addRow(tr("Destination :"), QLabel(destination))
        form.addRow(tr("Espace libre :"), QLabel(human_size(free) if free is not None
                                                 else tr("inconnu")))
        form.addRow(tr("Doublons identiques :"), QLabel(
            f"{human_int(stats.duplicates)} ({duplicate_policy})"))
        form.addRow(tr("Conflits renommés :"), QLabel(human_int(stats.name_conflicts)))
        form.addRow(tr("Fichiers exclus :"), QLabel(human_int(stats.excluded)))
        form.addRow(tr("Erreurs à l'aperçu :"), QLabel(human_int(stats.errors)))
        lay.addLayout(form)
        lay.addWidget(QLabel(tr("Aucun fichier existant ne sera écrasé. Chaque copie est "
                                "vérifiée par SHA-256.")))
        self.tick = QCheckBox(tr("Je confirme vouloir déplacer ces fichiers. Les originaux "
                                 "seront retirés de leur dossier d'origine après vérification."))
        self.tick.setVisible(mode == Mode.MOVE)
        lay.addWidget(self.tick)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                        | QDialogButtonBox.StandardButton.Cancel)
        self.ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok.setText(tr("Lancer la copie") if mode == Mode.COPY else tr("Lancer le déplacement"))
        self.ok.setEnabled(mode == Mode.COPY)
        self.tick.toggled.connect(self.ok.setEnabled)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)


class ExecutePage(QWidget):
    start_requested = Signal()
    pause_requested = Signal()
    cleanup_requested = Signal()
    resume_requested = Signal()
    cancel_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._report = ""
        self._dest = ""
        lay = QVBoxLayout(self)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.summary)
        self.start_btn = QPushButton(tr("Lancer"))
        self.start_btn.setObjectName("primary")
        self.start_btn.setMinimumHeight(36)
        row = QHBoxLayout()
        row.addWidget(self.start_btn)
        row.addStretch(1)
        lay.addLayout(row)

        g = QGroupBox(tr("Progression"))
        gl = QVBoxLayout(g)
        self.bar_files = QProgressBar()
        self.bar_files.setFormat(tr("%v / %m fichiers"))
        self.bar_bytes = QProgressBar()
        self.bar_bytes.setFormat("%p %")
        self.rate = QLabel("—")
        self.current = QLabel("")
        self.current.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.counters = QLabel("")
        gl.addWidget(QLabel(tr("Fichiers :")))
        gl.addWidget(self.bar_files)
        gl.addWidget(QLabel(tr("Volume :")))
        gl.addWidget(self.bar_bytes)
        gl.addWidget(self.rate)
        gl.addWidget(self.current)
        gl.addWidget(self.counters)
        brow = QHBoxLayout()
        self.pause_btn = QPushButton(tr("Pause"))
        self.resume_btn = QPushButton(tr("Reprendre"))
        self.cancel_btn = QPushButton(tr("Annuler"))
        for b in (self.pause_btn, self.resume_btn, self.cancel_btn):
            brow.addWidget(b)
        brow.addStretch(1)
        gl.addLayout(brow)
        lay.addWidget(g)

        g2 = QGroupBox(tr("Bilan"))
        g2l = QVBoxLayout(g2)
        self.result = QLabel(tr("Aucune exécution pour le moment."))
        self.result.setWordWrap(True)
        self.err_filter = QLineEdit()
        self.err_filter.setPlaceholderText(tr("Filtrer les erreurs et fichiers ignorés…"))
        self.errors = QListWidget()
        self.open_report = QPushButton(tr("Ouvrir le rapport"))
        self.open_dest = QPushButton(tr("Ouvrir la destination"))
        self.cleanup_btn = QPushButton(tr("Supprimer les dossiers vides…"))
        self.cleanup_btn.setToolTip(tr("Cherche dans les sources les dossiers restés vides (ou ne "
                                       "contenant que desktop.ini, Thumbs.db…) et propose de "
                                       "les supprimer."))
        rrow = QHBoxLayout()
        rrow.addWidget(self.open_report)
        rrow.addWidget(self.open_dest)
        rrow.addWidget(self.cleanup_btn)
        rrow.addStretch(1)
        g2l.addWidget(self.result)
        g2l.addWidget(self.err_filter)
        g2l.addWidget(self.errors, 1)
        g2l.addLayout(rrow)
        lay.addWidget(g2, 1)

        self.start_btn.clicked.connect(self.start_requested.emit)
        self.pause_btn.clicked.connect(self._pause)
        self.resume_btn.clicked.connect(self._resume)
        self.cancel_btn.clicked.connect(self.cancel_requested.emit)
        self.err_filter.textChanged.connect(self._filter_errors)
        self.open_report.clicked.connect(lambda: open_path(self._report))
        self.open_dest.clicked.connect(lambda: open_path(self._dest))
        self.cleanup_btn.clicked.connect(self.cleanup_requested.emit)
        self._report = ""
        self._dest = ""
        self.set_running(False)

    # ------------------------------------------------------------------ state
    def set_ready(self, ready: bool, mode: Mode, reason: str, stats: Stats | None,
                  destination: str) -> None:
        self._dest = destination
        verb = {Mode.COPY: tr("Lancer la copie"), Mode.MOVE: tr("Lancer le déplacement")}
        self.start_btn.setText(verb.get(mode, tr("Choisissez Copier ou Déplacer")))
        self.start_btn.setEnabled(ready)
        lines = [f"<b>{reason}</b>"] if reason else []
        if stats is not None:
            lines.append(tr("Plan : ") + f"{human_int(stats.to_transfer)} {tr('fichier(s)')}, "
                         f"{human_size(stats.required_bytes)} → {destination}")
        self.summary.setText("<br>".join(lines))

    def set_running(self, running: bool) -> None:
        self.cleanup_btn.setEnabled(not running)
        self.pause_btn.setEnabled(running)
        self.resume_btn.setEnabled(False)
        self.cancel_btn.setEnabled(running)
        if running:
            self.start_btn.setEnabled(False)

    def begin(self) -> None:
        self.errors.clear()
        self.bar_files.setValue(0)
        self.bar_bytes.setValue(0)
        self.result.setText(tr("Exécution en cours…"))
        self.counters.setText("")
        self.set_running(True)

    def _pause(self) -> None:
        self.pause_requested.emit()
        self.pause_btn.setEnabled(False)
        self.resume_btn.setEnabled(True)
        self.rate.setText(tr("En pause"))

    def _resume(self) -> None:
        self.resume_requested.emit()
        self.pause_btn.setEnabled(True)
        self.resume_btn.setEnabled(False)

    def on_progress(self, e: ProgressEvent) -> None:
        self.bar_files.setMaximum(max(1, e.total))
        self.bar_files.setValue(min(e.done, max(1, e.total)))
        if e.bytes_total:
            self.bar_bytes.setMaximum(1000)
            self.bar_bytes.setValue(int(1000 * e.bytes_done / max(1, e.bytes_total)))
        self.rate.setText(f"{e.files_per_s:.1f} {tr('fichiers/s')} · "
                          f"{human_size(e.bytes_per_s)}/s · {tr('temps restant')} : "
                          f"{human_duration(e.eta_s)}")
        self.current.setText(e.current)

    def on_counters(self, counts: dict[str, int]) -> None:
        self.counters.setText(
            f"{tr('Réussis')} : {human_int(counts.get('done', 0))} · "
            f"{tr('Ignorés')} : {human_int(counts.get('skipped', 0))} · "
            f"{tr('En erreur')} : {human_int(counts.get('failed', 0))} · "
            f"{tr('Modifiés depuis l’aperçu')} : "
            f"{human_int(counts.get('modified_since_preview', 0))}")

    def on_item(self, e: ItemEvent) -> None:
        self.errors.addItem(f"[{e.status}] {e.path} — {tr(e.message)}")
        self._filter_errors()

    def finish(self, text: str, report_dir: str) -> None:
        self.set_running(False)
        self._report = report_dir
        self.result.setText(text)

    def _filter_errors(self) -> None:
        t = self.err_filter.text().casefold()
        for i in range(self.errors.count()):
            it = self.errors.item(i)
            it.setHidden(bool(t) and t not in it.text().casefold())
