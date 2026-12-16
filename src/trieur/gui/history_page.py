"""History tab: every run with its reports, undo of a move, resume or close."""

from __future__ import annotations

import json
import os

from PySide6.QtCore import Signal, SignalInstance
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from trieur.core.api import Engine
from trieur.core.models import Mode, RunInfo, RunState
from trieur.core.reports import MODE_LABELS
from trieur.gui.common import open_path, tr

STATE_LABELS = {
    RunState.RUNNING: "En cours", RunState.COMPLETED: "Terminé",
    RunState.INTERRUPTED: "Interrompu", RunState.CANCELLED: "Annulé",
    RunState.CLOSED: "Clôturé", RunState.FAILED: "Échec",
}


class HistoryPage(QWidget):
    undo_requested = Signal(str)
    resume_requested = Signal(str)
    close_requested = Signal(str)
    open_preview = Signal(str)

    def __init__(self, engine: Engine) -> None:
        super().__init__()
        self.engine = engine
        self.runs: list[RunInfo] = []
        lay = QVBoxLayout(self)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            [tr("Début"), tr("Mode"), tr("État"), tr("Totaux"), tr("Identifiant")])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().hide()
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.btn_report = QPushButton(tr("Ouvrir le rapport HTML"))
        self.btn_csv = QPushButton(tr("Ouvrir le CSV"))
        self.btn_folder = QPushButton(tr("Dossier des rapports"))
        self.btn_show = QPushButton(tr("Afficher cet aperçu"))
        self.btn_undo = QPushButton(tr("Annuler ce déplacement…"))
        self.btn_resume = QPushButton(tr("Reprendre"))
        self.btn_close = QPushButton(tr("Clôturer"))
        self.btn_refresh = QPushButton(tr("Actualiser"))
        for b in (self.btn_report, self.btn_csv, self.btn_folder, self.btn_show, self.btn_undo,
                  self.btn_resume, self.btn_close):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(self.btn_refresh)
        lay.addLayout(row)
        self.table.itemSelectionChanged.connect(self._update)
        self.btn_refresh.clicked.connect(self.refresh)
        self.btn_report.clicked.connect(lambda: self._open("rapport.html"))
        self.btn_csv.clicked.connect(lambda: self._open("rapport.csv"))
        self.btn_folder.clicked.connect(lambda: self._open(""))
        self.btn_undo.clicked.connect(lambda: self._emit(self.undo_requested))
        self.btn_resume.clicked.connect(lambda: self._emit(self.resume_requested))
        self.btn_close.clicked.connect(lambda: self._emit(self.close_requested))
        self.btn_show.clicked.connect(lambda: self._emit(self.open_preview))
        self._busy = False
        self._update()

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        self._update()

    def refresh(self) -> None:
        self.runs = self.engine.history()
        self.table.setRowCount(len(self.runs))
        for i, r in enumerate(self.runs):
            totals = json.loads(r.totals_json or "{}")
            if r.mode == Mode.DRY_RUN:
                t = (f"{totals.get('total_files', 0)} {tr('fichiers')}, "
                     f"{totals.get('to_transfer', 0)} {tr('à transférer')}")
            else:
                t = (f"{totals.get('done', 0)} {tr('réussis')}, {totals.get('skipped', 0)} "
                     f"{tr('ignorés')}, {totals.get('failed', 0)} {tr('en erreur')}")
            vals = [r.started.replace("T", " ")[:19], tr(MODE_LABELS.get(r.mode, r.mode.value)),
                    tr(STATE_LABELS.get(r.state, r.state.value)), t, r.run_id]
            for j, v in enumerate(vals):
                self.table.setItem(i, j, QTableWidgetItem(v))
        self.table.resizeColumnsToContents()
        self._update()

    def selected(self) -> RunInfo | None:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            return None
        i = rows[0].row()
        return self.runs[i] if i < len(self.runs) else None

    def _update(self) -> None:
        r = self.selected()
        has = r is not None
        for b in (self.btn_report, self.btn_csv, self.btn_folder):
            b.setEnabled(has)
        unfinished = has and r is not None and r.mode in (Mode.COPY, Mode.MOVE) and r.state in (
            RunState.INTERRUPTED, RunState.CANCELLED, RunState.RUNNING)
        self.btn_undo.setEnabled(bool(has and r is not None and r.mode == Mode.MOVE
                                      and r.state != RunState.RUNNING and not self._busy))
        self.btn_resume.setEnabled(bool(unfinished and not self._busy))
        self.btn_close.setEnabled(bool(unfinished and not self._busy))
        self.btn_show.setEnabled(bool(has and r is not None and r.mode == Mode.DRY_RUN
                                      and r.state == RunState.COMPLETED and not self._busy))

    def _emit(self, signal: SignalInstance) -> None:
        r = self.selected()
        if r is not None:
            signal.emit(r.run_id)

    def _open(self, name: str) -> None:
        r = self.selected()
        if r is None:
            return
        folder = r.report_dir or str(self.engine.report_dir(r.run_id))
        target = os.path.join(folder, name) if name else folder
        if name and not os.path.exists(target):
            target = folder
        open_path(target)
