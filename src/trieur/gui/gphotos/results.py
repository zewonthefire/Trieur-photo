"""Comparison results: searchable, sortable, filterable paged table."""

from __future__ import annotations

import html
from datetime import datetime
from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPersistentModelIndex, Qt, Signal
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from trieur.gphotos.api import GPhotosEngine, ResultQuery
from trieur.gui.common import tr
from trieur.gui.gphotos.common import (
    CATEGORIES,
    CATEGORY_COLOR,
    CATEGORY_TITLE,
    COLOR_ICON,
    backup_status,
    color_label,
    level_label,
    qcolor,
    size_text,
)

COLUMNS = (
    ("category", "Situation"), ("color", "Détail"), ("title", "Nom d'origine"),
    ("taken_ts", "Date de prise de vue"),
    ("local", "Chemin local"), ("url", "Référence Google Photos"),
    ("local_size", "Taille locale"), ("export_bytes", "Taille exportée"),
    ("level", "Type de correspondance"), ("backup", "Sauvegarde"),
    ("cloud", "Vérification cloud"), ("eligible", "Éligibilité"), ("state", "Traitement"),
)
SORT_KEYS = {"title": "title", "taken_ts": "taken_ts", "level": "level", "color": "color",
             "export_bytes": "export_bytes", "url": "url"}
PAGE = 200


def _date(ts: Any) -> str:
    try:
        return datetime.fromtimestamp(int(ts)).strftime("%Y-%m-%d %H:%M") if ts else ""
    except (OverflowError, OSError, ValueError):
        return ""


class ResultsModel(QAbstractTableModel):
    def __init__(self, gpe: GPhotosEngine) -> None:
        super().__init__()
        self.gpe = gpe
        self.query = ResultQuery()
        self.total = 0
        self.pages: dict[int, list[dict[str, Any]]] = {}

    def refresh(self, query: ResultQuery | None = None) -> None:
        self.beginResetModel()
        if query is not None:
            self.query = query
        self.pages.clear()
        self.total = self.gpe.count_results(self.query)
        self.endResetModel()

    def row(self, i: int) -> dict[str, Any] | None:
        p = i // PAGE
        if p not in self.pages:
            self.pages[p] = self.gpe.results(self.query, p * PAGE, PAGE)
            if len(self.pages) > 50:
                self.pages.pop(next(iter(self.pages)))
        rows = self.pages[p]
        j = i - p * PAGE
        return rows[j] if j < len(rows) else None

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else self.total

    def columnCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:  # noqa: B008
        return len(COLUMNS)

    def headerData(self, section: int, orientation: Qt.Orientation,
                   role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return tr(COLUMNS[section][1])
        return None

    def data(self, index: QModelIndex | QPersistentModelIndex,
             role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        r = self.row(index.row())
        if r is None:
            return None
        key = COLUMNS[index.column()][0]
        if role == Qt.ItemDataRole.ForegroundRole and key == "category":
            return QColor(CATEGORY_COLOR.get(r.get("category", ""), "#000000"))
        if role == Qt.ItemDataRole.ForegroundRole and key in ("color", "eligible"):
            return qcolor(r["color"])
        if role == Qt.ItemDataRole.ToolTipRole:
            if key == "category":
                return next((tr(e) for k, _c, _t, e in CATEGORIES if k == r.get("category")),
                            "")
            if key in ("color", "eligible"):
                return color_label(r["color"])
            if key == "local":
                return r.get("local_paths") or ""
            return None
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if key == "category":
            return CATEGORY_TITLE.get(r.get("category", ""), "")
        if key == "color":
            return f"{COLOR_ICON.get(r['color'], '')} {color_label(r['color'])}"
        if key == "title":
            return r["title"]
        if key == "taken_ts":
            return _date(r["taken_ts"])
        if key == "local":
            return (r.get("local_paths") or "").split(" | ")[0]
        if key == "url":
            return r["url"] or tr("(aucune)")
        if key == "local_size":
            return size_text(r.get("local_size"))
        if key == "export_bytes":
            return size_text(r["export_bytes"])
        if key == "level":
            return level_label(r["level"])
        if key == "backup":
            return backup_status(r["results"])
        if key == "cloud":
            return tr("vérifié") if r.get("cloud_verified_at") else tr("au moment du nettoyage")
        if key == "eligible":
            return tr("éligible") if r["eligible"] else tr("non éligible")
        if key == "state":
            return {"present": tr("présent dans le cloud"), "gone": tr("disparu du cloud"),
                    "trashed": tr("mis à la corbeille"),
                    "manual_done": tr("supprimé à la main (déclaré)")}.get(r["state"], r["state"])
        return None

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        key = SORT_KEYS.get(COLUMNS[column][0])
        if key is None:
            return
        from dataclasses import replace

        self.refresh(replace(self.query, sort=key,
                             descending=order == Qt.SortOrder.DescendingOrder))


class ResultsPage(QWidget):
    review_requested = Signal(int)
    recover_requested = Signal(list)
    export_requested = Signal(object)  # ResultQuery

    def __init__(self, gpe: GPhotosEngine) -> None:
        super().__init__()
        self.gpe = gpe
        self._sized = False
        lay = QVBoxLayout(self)
        bar = QHBoxLayout()
        self.account = QComboBox()
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Rechercher (nom, lien)…"))
        self.level = QComboBox()
        self.level.addItem(tr("Tous les niveaux"), 0)
        for lv in range(1, 6):
            self.level.addItem(level_label(lv), lv)
        self.colors: dict[str, QCheckBox] = {}
        self.category = QComboBox()
        self.category.addItem(tr("Toutes les situations"), "")
        for key, _c, title, _e in CATEGORIES:
            self.category.addItem(tr(title), key)
        bar.addWidget(QLabel(tr("Compte :")))
        bar.addWidget(self.account)
        bar.addWidget(self.category)
        bar.addWidget(self.search, 1)
        bar.addWidget(self.level)
        for c in ("green", "orange", "red", "grey", "blue"):
            cb = QCheckBox(COLOR_ICON[c])
            cb.setToolTip(color_label(c))
            cb.setStyleSheet(f"color: {qcolor(c).name()}")
            cb.toggled.connect(self.apply)
            self.colors[c] = cb
            bar.addWidget(cb)
        self.only_eligible = QCheckBox(tr("Éligibles seulement"))
        bar.addWidget(self.only_eligible)
        lay.addLayout(bar)
        split = QSplitter()
        self.model = ResultsModel(gpe)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSortingEnabled(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.doubleClicked.connect(self._open)
        split.addWidget(self.table)
        side = QWidget()
        sl = QVBoxLayout(side)
        self.preview = QLabel(tr("Aperçu"))
        self.preview.setMinimumSize(260, 260)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        sl.addWidget(self.preview)
        sl.addWidget(self.detail, 1)
        split.addWidget(side)
        split.setStretchFactor(0, 4)
        lay.addWidget(split, 1)
        foot = QHBoxLayout()
        self.count = QLabel()
        foot.addWidget(self.count, 1)
        rev = QPushButton(tr("Ouvrir dans la revue manuelle"))
        rev.clicked.connect(lambda: self._open(self.table.currentIndex()))
        rec = QPushButton(tr("Importer les absents sélectionnés dans la bibliothèque…"))
        rec.clicked.connect(self._recover)
        exp = QPushButton(tr("Exporter la sélection (CSV)…"))
        exp.clicked.connect(lambda: self.export_requested.emit(self.model.query))
        foot.addWidget(rev)
        foot.addWidget(rec)
        foot.addWidget(exp)
        lay.addLayout(foot)
        self.search.returnPressed.connect(self.apply)
        self.level.currentIndexChanged.connect(self.apply)
        self.category.currentIndexChanged.connect(self.apply)
        self.account.currentIndexChanged.connect(self.apply)
        self.only_eligible.toggled.connect(self.apply)
        sel = self.table.selectionModel()
        sel.currentRowChanged.connect(self._show)

    def show_category(self, key: str) -> None:
        """Only that situation, every other filter cleared."""
        for w in (self.level, self.category, self.search, self.only_eligible,
                  *self.colors.values()):
            w.blockSignals(True)
        self.level.setCurrentIndex(0)
        self.search.clear()
        self.only_eligible.setChecked(False)
        for cb in self.colors.values():
            cb.setChecked(False)
        self.category.setCurrentIndex(max(0, self.category.findData(key)))
        for w in (self.level, self.category, self.search, self.only_eligible,
                  *self.colors.values()):
            w.blockSignals(False)
        self.apply()

    def set_accounts(self, accounts: list[tuple[int, str]]) -> None:
        self.account.blockSignals(True)
        cur = self.account.currentData()
        self.account.clear()
        self.account.addItem(tr("Tous les comptes"), 0)
        for acc_id, email in accounts:
            self.account.addItem(email, acc_id)
        self.account.setCurrentIndex(max(0, self.account.findData(cur)))
        self.account.blockSignals(False)

    def current_query(self) -> ResultQuery:
        acc = int(self.account.currentData() or 0)
        lv = int(self.level.currentData() or 0)
        return ResultQuery(account_id=acc or None, search=self.search.text().strip(),
                           colors=tuple(c for c, cb in self.colors.items() if cb.isChecked()),
                           levels=(lv,) if lv else (), eligible_only=self.only_eligible.isChecked(),
                           category=str(self.category.currentData() or ""),
                           sort=self.model.query.sort, descending=self.model.query.descending)

    def apply(self) -> None:
        self.model.refresh(self.current_query())
        if not self._sized and self.model.total:
            self._sized = True
            self.table.resizeColumnsToContents()
            for col in range(self.model.columnCount()):
                self.table.setColumnWidth(col, min(self.table.columnWidth(col), 260))
        self.count.setText(f"{self.model.total} {tr('éléments')}")

    def selected_ids(self) -> list[int]:
        ids = []
        for idx in self.table.selectionModel().selectedRows():
            r = self.model.row(idx.row())
            if r is not None:
                ids.append(int(r["item_id"]))
        return ids

    def _open(self, index: QModelIndex) -> None:
        r = self.model.row(index.row()) if index.isValid() else None
        if r is not None:
            self.review_requested.emit(int(r["item_id"]))

    def _recover(self) -> None:
        ids = [int(r["item_id"]) for i in self.table.selectionModel().selectedRows()
               if (r := self.model.row(i.row())) is not None and int(r["level"]) == 5]
        self.recover_requested.emit(ids)

    def _show(self, current: QModelIndex, _prev: QModelIndex) -> None:
        r = self.model.row(current.row()) if current.isValid() else None
        if r is None:
            return
        detail = self.gpe.item_detail(int(r["item_id"]))
        files = detail.get("files", [])
        pix = None
        if files:
            data = self.gpe.export_thumbnail(int(files[0]["export_id"]))
            if data:
                pix = QPixmap()
                pix.loadFromData(data)
        if pix is not None and not pix.isNull():
            self.preview.setPixmap(pix)
        else:
            self.preview.setText(tr("Pas d'aperçu"))
        from trieur.gui.gphotos.common import check_label, result_label

        lines = [f"<b>{html.escape(str(r['title']))}</b>", detail.get("account", ""),
                 r["url"] or ""]
        shown: set[tuple[int, str, str]] = set()
        for c, res, why in r["results"]:
            if (int(c), res, why) in shown:
                continue
            shown.add((int(c), res, why))
            label = result_label(res)
            reason = tr(why) if why and res != "pass" and tr(why) != label else ""
            lines.append(f"{int(c)}. {check_label(int(c))} : {label}"
                         + (f" — {html.escape(reason)}" if reason else ""))
        if detail.get("albums"):
            lines.append(tr("Albums : ") + ", ".join(detail["albums"]))
        self.detail.setText("<br>".join(lines))
