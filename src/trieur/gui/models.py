"""Qt models over the plan: a paged table and the destination tree."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPersistentModelIndex, Qt
from PySide6.QtGui import QBrush, QColor, QStandardItem, QStandardItemModel

from trieur.core.api import Engine, ItemQuery
from trieur.core.models import PlanItem, TreeNode
from trieur.core.reports import (
    ACTION_LABELS,
    DATE_SOURCE_LABELS,
    DUP_LABELS,
    KIND_LABELS,
    STATUS_LABELS,
)
from trieur.gui.common import human_size, tr

RELIABILITY_LABELS = {4: "Élevée", 3: "Bonne", 2: "Moyenne", 1: "Faible", 0: "Aucune"}

# (header, sort column in the store)
COLUMNS: tuple[tuple[str, str], ...] = (
    ("Nom", "name"),
    ("Chemin d'origine", "path"),
    ("Type", "kind"),
    ("Taille", "size"),
    ("Date détectée", "date"),
    ("Source de la date", "date_source"),
    ("Fiabilité", "reliability"),
    ("Destination proposée", "dest_path"),
    ("Doublon", "dup_status"),
    ("Action proposée", "action"),
    ("Statut", "status"),
)

PAGE = 500
_Index = QModelIndex | QPersistentModelIndex


class PlanTableModel(QAbstractTableModel):
    """Reads plan rows from SQLite by pages of 500; sorting and filtering are SQL."""

    def __init__(self, engine: Engine) -> None:
        super().__init__()
        self.engine = engine
        self.run_id: str | None = None
        self.query = ItemQuery()
        self._count = 0
        self._pages: dict[int, list[PlanItem]] = {}

    # ------------------------------------------------------------------ data source
    def set_run(self, run_id: str | None) -> None:
        self.run_id = run_id
        self.refresh()

    def set_query(self, query: ItemQuery) -> None:
        self.query = query
        self.refresh()

    def refresh(self) -> None:
        self.beginResetModel()
        self._pages.clear()
        self._count = self.engine.count_items(self.run_id, self.query) if self.run_id else 0
        self.endResetModel()

    def item(self, row: int) -> PlanItem | None:
        if self.run_id is None or row < 0 or row >= self._count:
            return None
        page = row // PAGE
        if page not in self._pages:
            if len(self._pages) > 40:
                self._pages.clear()
            self._pages[page] = self.engine.items(self.run_id, self.query, page * PAGE, PAGE)
        rows = self._pages[page]
        idx = row - page * PAGE
        return rows[idx] if idx < len(rows) else None

    # ------------------------------------------------------------------ Qt API
    def rowCount(self, parent: _Index = QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else self._count

    def columnCount(self, parent: _Index = QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section: int, orientation: Qt.Orientation,
                   role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return tr(COLUMNS[section][0])
        return None

    def data(self, index: _Index, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        it = self.item(index.row())
        if it is None:
            return None
        col = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            return self._display(it, col)
        if role == Qt.ItemDataRole.ToolTipRole:
            parts = [it.path]
            if it.error:
                parts.append(tr("Erreur : ") + tr(it.error))
            if it.warnings:
                parts.append(tr("Avertissements : ") + tr(it.warnings))
            return "\n".join(parts)
        if role == Qt.ItemDataRole.ForegroundRole:
            if it.error or it.status.value in ("failed", "modified_since_preview"):
                return QBrush(QColor("#c62828"))
            if it.action.value in ("excluded", "skip_duplicate", "skip_present", "skip_in_place",
                                   "skip_orphan",
                                   "skip_offline"):
                return QBrush(QColor("#808080"))
            if it.warnings and col in (4, 5, 6):
                return QBrush(QColor("#b26a00"))
        if role == Qt.ItemDataRole.TextAlignmentRole and col == 3:
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.UserRole:
            return it.item_id
        return None

    @staticmethod
    def _display(it: PlanItem, col: int) -> str:
        if col == 0:
            return it.name
        if col == 1:
            return it.path
        if col == 2:
            return tr(KIND_LABELS.get(it.kind.value, it.kind.value))
        if col == 3:
            return human_size(it.size)
        if col == 4:
            if it.date is None:
                return ""
            return it.date.strftime("%Y-%m-%d %H:%M:%S") + (" ✎" if it.manual_date else "")
        if col == 5:
            return tr(DATE_SOURCE_LABELS.get(it.date_source.value, it.date_source.value))
        if col == 6:
            return tr(RELIABILITY_LABELS.get(int(it.reliability), ""))
        if col == 7:
            return it.dest_path + (tr("  (renommé)") if it.renamed else "")
        if col == 8:
            label = tr(DUP_LABELS.get(it.dup_status.value, it.dup_status.value))
            return label + (tr(" · variante") if it.variant else "")
        if col == 9:
            return tr(ACTION_LABELS.get(it.action.value, it.action.value))
        if col == 10:
            return tr(STATUS_LABELS.get(it.status.value, it.status.value))
        return ""

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        from dataclasses import replace

        self.set_query(replace(self.query, sort=COLUMNS[column][1],
                               descending=order == Qt.SortOrder.DescendingOrder))


def build_tree_model(node: TreeNode | None) -> QStandardItemModel:
    model = QStandardItemModel()
    model.setHorizontalHeaderLabels([tr("Dossier"), tr("Fichiers"), tr("Volume")])
    if node is None:
        return model

    def add(parent: QStandardItem, n: TreeNode) -> None:
        name = QStandardItem(n.name)
        name.setData(n.path, Qt.ItemDataRole.UserRole)
        name.setEditable(False)
        files = QStandardItem(str(n.files))
        files.setEditable(False)
        size = QStandardItem(human_size(n.bytes))
        size.setEditable(False)
        parent.appendRow([name, files, size])
        for ch in n.children:
            add(name, ch)

    add(model.invisibleRootItem(), node)
    return model
