"""Dashboard: library size, imported media, matches, coverage, removable volume, progress."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from trieur import i18n
from trieur.gui.common import human_int, human_size, tr
from trieur.gui.gphotos.common import STAT_LABELS


class DashboardPage(QWidget):
    analyze_requested = Signal()
    open_report_requested = Signal(int)  # account id, 0 = all
    account_changed = Signal(int)

    def __init__(self) -> None:
        super().__init__()
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel(tr("Compte :")))
        self.account = QComboBox()
        self.account.currentIndexChanged.connect(
            lambda *_: self.account_changed.emit(int(self.account.currentData() or 0)))
        top.addWidget(self.account)
        top.addStretch(1)
        self.analyze_btn = QPushButton(tr("Lancer l'analyse (tous les comptes)"))
        self.analyze_btn.clicked.connect(self.analyze_requested.emit)
        self.report_btn = QPushButton(tr("Ouvrir le dernier rapport"))
        self.report_btn.clicked.connect(
            lambda: self.open_report_requested.emit(int(self.account.currentData() or 0)))
        top.addWidget(self.analyze_btn)
        top.addWidget(self.report_btn)
        lay.addLayout(top)
        intro = QLabel(tr("L'analyse importe les exports Takeout de chaque compte, indexe les "
                          "bibliothèques locales, compare tout et produit une simulation par "
                          "compte. Elle ne supprime, ne déplace et ne modifie rien."))
        intro.setWordWrap(True)
        lay.addWidget(intro)
        grid = QGridLayout()
        self.tiles: dict[str, QLabel] = {}
        keys = [("local", "Bibliothèque locale"),
                ("coverage", "Couverture de sauvegarde vérifiée"),
                ("removable", "Volume supprimable estimé"), *STAT_LABELS]
        for i, (key, label) in enumerate(keys):
            box = QFrame()
            box.setFrameShape(QFrame.Shape.StyledPanel)
            bl = QVBoxLayout(box)
            value = QLabel("—")
            value.setStyleSheet("font-size: 18pt; font-weight: bold")
            bl.addWidget(value)
            cap = QLabel(tr(label))
            cap.setWordWrap(True)
            bl.addWidget(cap)
            grid.addWidget(box, i // 4, i % 4)
            self.tiles[key] = value
        lay.addLayout(grid)
        pr = QHBoxLayout()
        pr.addWidget(QLabel(tr("Avancement du nettoyage")))
        self.progress = QProgressBar()
        pr.addWidget(self.progress, 1)
        lay.addLayout(pr)
        self.note = QLabel(tr("Le volume exporté n'est pas le quota Google récupéré : les médias "
                              "« Économiseur d'espace » envoyés avant le 1er juin 2021 ne "
                              "comptent pas dans le quota, et l'espace n'est rendu qu'après la "
                              "purge de la corbeille (60 jours, ou à la main)."))
        self.note.setWordWrap(True)
        self.note.setStyleSheet("color: #555")
        lay.addWidget(self.note)
        self.accounts_label = QLabel()
        self.accounts_label.setWordWrap(True)
        lay.addWidget(self.accounts_label)
        lay.addStretch(1)

    def set_accounts(self, accounts: list[tuple[int, str]]) -> None:
        current = self.account.currentData()
        self.account.blockSignals(True)
        self.account.clear()
        self.account.addItem(tr("Tous les comptes"), 0)
        for acc_id, email in accounts:
            self.account.addItem(email, acc_id)
        idx = self.account.findData(current)
        self.account.setCurrentIndex(max(0, idx))
        self.account.blockSignals(False)

    def show_data(self, data: dict[str, Any]) -> None:
        s = data.get("stats", {})
        self.tiles["local"].setText(f"{human_int(data.get('local_files', 0))} · "
                                    f"{human_size(data.get('local_bytes', 0))}")
        cov = f"{float(data.get('coverage', 0)):.1f}"
        self.tiles["coverage"].setText((cov if i18n.language() == "en" else cov.replace(".", ","))
                                       + " %")
        self.tiles["removable"].setText(human_size(s.get("eligible_bytes", 0)))
        for key, _label in STAT_LABELS:
            self.tiles[key].setText(human_int(int(s.get(key, 0))))
        self.progress.setValue(int(data.get("progress", 0)))
        lines = []
        for a in data.get("accounts", []):
            state = tr("approuvée") if a["approved"] else tr("non approuvée")
            lines.append(f"• {a['email']} : {tr('simulation')} {a['dryrun_id']} "
                         f"({a['created'][:16]}, {state}) — {a['stats'].get('eligible', 0)} "
                         f"{tr('éligibles')}, {a['trashed']} {tr('déjà traités')}")
        self.accounts_label.setText("\n".join(lines) or tr("Aucune analyse pour l'instant."))
