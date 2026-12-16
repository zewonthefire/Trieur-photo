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
from trieur.gui.gphotos.common import CATEGORIES, STAT_LABELS


class DashboardPage(QWidget):
    category_requested = Signal(str)  # show this category in the Results tab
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
        intro = QLabel(tr("L'analyse fait l'inventaire de Google Photos (navigateur ou exports "
                          "Takeout), lit vos disques, compare tout et prépare une simulation par "
                          "compte. Elle ne supprime, ne déplace et ne modifie rien."))
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        self.summary.setStyleSheet("font-size: 12pt")
        lay.addWidget(self.summary)
        # plain categories: where each Google Photos item stands
        cats = QGridLayout()
        self.cat_values: dict[str, QLabel] = {}
        self.cat_boxes: dict[str, QFrame] = {}
        for i, (key, color, title, explain) in enumerate(CATEGORIES):
            box = QFrame()
            box.setObjectName("cat")
            box.setStyleSheet(f"QFrame#cat {{ border: 1px solid #c8c8c8; border-left: 6px solid "
                              f"{color}; border-radius: 3px; }}")
            bl = QVBoxLayout(box)
            head = QHBoxLayout()
            value = QLabel("—")
            value.setStyleSheet(f"font-size: 18pt; font-weight: bold; color: {color}")
            head.addWidget(value)
            name = QLabel(tr(title))
            name.setStyleSheet("font-weight: bold; font-size: 11pt")
            head.addWidget(name, 1)
            see = QPushButton(tr("Voir la liste"))
            see.clicked.connect(lambda _=False, k=key: self.category_requested.emit(k))
            head.addWidget(see)
            bl.addLayout(head)
            text = QLabel(tr(explain))
            text.setWordWrap(True)
            text.setStyleSheet("color: palette(dark)")
            bl.addWidget(text)
            cats.addWidget(box, i // 2, i % 2)
            self._cats_grid = cats
            self.cat_values[key] = value
            self.cat_boxes[key] = box
        lay.addLayout(cats)
        # technical figures, folded by default
        self.details_btn = QPushButton(tr("Afficher les chiffres détaillés"))
        self.details_btn.setCheckable(True)
        lay.addWidget(self.details_btn)
        self.details = QWidget()
        grid = QGridLayout(self.details)
        grid.setContentsMargins(0, 0, 0, 0)
        self.tiles: dict[str, QLabel] = {}
        keys = [("local", "Bibliothèque locale"),
                ("coverage", "Couverture de sauvegarde vérifiée"),
                ("removable", "Volume supprimable estimé"), *STAT_LABELS]
        for i, (key, label) in enumerate(keys):
            box = QFrame()
            box.setFrameShape(QFrame.Shape.StyledPanel)
            bl = QVBoxLayout(box)
            value = QLabel("—")
            value.setStyleSheet("font-size: 13pt; font-weight: bold")
            bl.addWidget(value)
            cap = QLabel(tr(label))
            cap.setWordWrap(True)
            bl.addWidget(cap)
            grid.addWidget(box, i // 6, i % 6)
            self.tiles[key] = value
        self.details.hide()
        self.details_btn.toggled.connect(self._toggle_details)
        lay.addWidget(self.details)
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

    def _toggle_details(self, on: bool) -> None:
        self.details.setVisible(on)
        self.details_btn.setText(tr("Masquer les chiffres détaillés") if on
                                 else tr("Afficher les chiffres détaillés"))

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
        items = int(s.get("items", 0))
        if items:
            self.summary.setText(tr(
                "Google Photos : {} élément(s) analysé(s). Vos disques : {} fichier(s), {}. "
                "Peut aller à la corbeille : {} élément(s), environ {}.").format(
                human_int(items), human_int(data.get("local_files", 0)),
                human_size(data.get("local_bytes", 0)), human_int(int(s.get("cat_ready", 0))),
                human_size(s.get("eligible_bytes", 0))))
        else:
            self.summary.setText(tr("Aucune analyse pour l'instant : lancez l'analyse."))
        shown = []
        for key, value in self.cat_values.items():
            n = int(s.get(key, 0))
            value.setText(human_int(n))
            box = self.cat_boxes[key]
            self._cats_grid.removeWidget(box)
            box.setVisible(key != "cat_unchecked" or n > 0)
            if box.isVisibleTo(self):
                shown.append(box)
        for i, box in enumerate(shown):  # no hole when a card is hidden
            self._cats_grid.addWidget(box, i // 2, i % 2)
        self.progress.setValue(int(data.get("progress", 0)))
        lines = []
        for a in data.get("accounts", []):
            state = tr("approuvée") if a["approved"] else tr("non approuvée")
            lines.append(f"• {a['email']} : {tr('simulation')} {a['dryrun_id']} "
                         f"({a['created'][:16]}, {state}) — {a['stats'].get('eligible', 0)} "
                         f"{tr('éligibles')}, {a['trashed']} {tr('déjà traités')}")
        self.accounts_label.setText("\n".join(lines) or tr("Aucune analyse pour l'instant."))
