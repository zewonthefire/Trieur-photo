"""Step 2: dashboard, interactive plan table, destination tree and file details."""

from __future__ import annotations

import html
import os
from dataclasses import replace
from datetime import datetime

from PySide6.QtCore import QDateTime, QModelIndex, QPoint, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSplitter,
    QTableView,
    QTextBrowser,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from trieur.core.api import Engine, ItemQuery
from trieur.core.models import Stats
from trieur.core.reports import ACTION_LABELS, DATE_SOURCE_LABELS, DUP_LABELS, KIND_LABELS
from trieur.gui.common import human_int, human_size, open_path, tr
from trieur.gui.models import RELIABILITY_LABELS, PlanTableModel, build_tree_model

TILES: tuple[tuple[str, str], ...] = (
    ("total_files", "Fichiers trouvés"),
    ("photos", "Photos"),
    ("videos", "Vidéos"),
    ("total_bytes", "Volume total"),
    ("exif_dated", "Dates EXIF"),
    ("other_metadata_dated", "Dates par autres métadonnées"),
    ("filename_dated", "Dates par nom de fichier"),
    ("filesystem_dated", "Dates système de fichiers"),
    ("undated", "Sans date fiable"),
    ("duplicates", "Doublons"),
    ("name_conflicts", "Conflits de nom"),
    ("errors", "Erreurs"),
    ("required_bytes", "Espace requis en destination"),
)


class Tile(QFrame):
    def __init__(self, label: str):
        super().__init__()
        self.setObjectName("tile")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        self.value = QLabel("—")
        self.value.setObjectName("tileValue")
        self.label = QLabel(label)
        self.label.setObjectName("tileLabel")
        self.label.setWordWrap(True)
        lay.addWidget(self.value)
        lay.addWidget(self.label)


class DateDialog(QDialog):
    def __init__(self, parent: QWidget, initial: datetime | None):
        super().__init__(parent)
        self.setWindowTitle(tr("Corriger la date"))
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(tr("Date et heure de prise de vue (heure locale) :\n"
                                "Le fichier n'est pas modifié ; seule sa destination change.")))
        self.edit = QDateTimeEdit()
        self.edit.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        self.edit.setCalendarPopup(True)
        dt = initial or datetime.now().replace(microsecond=0)
        self.edit.setDateTime(QDateTime(dt.year, dt.month, dt.day, dt.hour, dt.minute,
                                        dt.second))
        lay.addWidget(self.edit)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                              | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def value(self) -> datetime:
        q = self.edit.dateTime()
        d, t = q.date(), q.time()
        return datetime(d.year(), d.month(), d.day(), t.hour(), t.minute(), t.second())


class PreviewPage(QWidget):
    """Shows a preview run. Edits are delegated to the main window (worker thread)."""

    exclude_requested = Signal(list, bool)
    date_requested = Signal(list, object)
    reports_requested = Signal()

    def __init__(self, engine: Engine) -> None:
        super().__init__()
        self.engine = engine
        self.run_id: str | None = None
        lay = QVBoxLayout(self)

        self.banner = QLabel()
        self.banner.setObjectName("banner")
        self.banner.setWordWrap(True)
        self.banner.hide()
        lay.addWidget(self.banner)

        tiles = QGridLayout()
        self.tiles: dict[str, Tile] = {}
        for i, (key, label) in enumerate(TILES):
            t = Tile(tr(label))
            self.tiles[key] = t
            tiles.addWidget(t, i // 7, i % 7)
        lay.addLayout(tiles)

        # Filters
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Rechercher un nom ou un chemin…"))
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(220)
        self.f_source = self._combo(tr("Toutes les sources de date"), DATE_SOURCE_LABELS)
        self.f_rel = self._combo(tr("Toutes fiabilités"),
                                 {str(k): v for k, v in RELIABILITY_LABELS.items()})
        self.f_dup = self._combo(tr("Tous statuts de doublon"), DUP_LABELS)
        self.f_kind = self._combo(tr("Tous types"), KIND_LABELS)
        self.f_action = self._combo(tr("Toutes actions"), ACTION_LABELS)
        self.f_err = QCheckBox(tr("Erreurs"))
        self.f_warn = QCheckBox(tr("Avertissements"))
        self.f_renamed = QCheckBox(tr("Renommés"))
        self.clear_filters = QPushButton(tr("Effacer les filtres"))
        frow = QHBoxLayout()
        frow.addWidget(self.search, 2)
        for combo in (self.f_source, self.f_rel, self.f_dup, self.f_kind, self.f_action):
            frow.addWidget(combo, 1)
        for w in (self.f_err, self.f_warn, self.f_renamed, self.clear_filters):
            frow.addWidget(w)

        # Table
        self.model = PlanTableModel(engine)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(1, Qt.SortOrder.AscendingOrder)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setDefaultSectionSize(22)
        self.table.verticalHeader().hide()
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for col, width in enumerate((180, 260, 70, 80, 140, 150, 80, 300, 150, 150, 90)):
            self.table.setColumnWidth(col, width)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)

        # Tree
        self.tree = QTreeView()
        self.tree.setUniformRowHeights(True)
        self.tree.setModel(build_tree_model(None))
        self.tree.clicked.connect(self._tree_clicked)
        self.tree_filter = QLabel()
        tree_box = QWidget()
        tl = QVBoxLayout(tree_box)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.addWidget(QLabel(tr("Arborescence proposée (clic = filtrer)")))
        tl.addWidget(self.tree, 1)
        self.tree_all = QPushButton(tr("Tous les dossiers"))
        tl.addWidget(self.tree_all)

        # Actions
        self.btn_exclude = QPushButton(tr("Exclure"))
        self.btn_include = QPushButton(tr("Réintégrer"))
        self.btn_date = QPushButton(tr("Corriger la date…"))
        self.btn_clear_date = QPushButton(tr("Annuler la correction"))
        self.btn_open = QPushButton(tr("Ouvrir le dossier"))
        self.btn_reports = QPushButton(tr("Exporter les rapports (CSV, HTML)"))
        self.count_label = QLabel()
        arow = QHBoxLayout()
        for b in (self.btn_exclude, self.btn_include, self.btn_date, self.btn_clear_date,
                  self.btn_open):
            arow.addWidget(b)
        arow.addStretch(1)
        arow.addWidget(self.count_label)
        arow.addWidget(self.btn_reports)

        self.detail = QTextBrowser()
        self.detail.setOpenLinks(False)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addLayout(frow)
        vsplit = QSplitter(Qt.Orientation.Vertical)
        vsplit.addWidget(self.table)
        vsplit.addWidget(self.detail)
        vsplit.setSizes([500, 160])
        rl.addWidget(vsplit, 1)
        rl.addLayout(arow)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(tree_box)
        split.addWidget(right)
        split.setSizes([320, 1000])
        lay.addWidget(split, 1)

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(250)
        self._search_timer.timeout.connect(self._apply_filters)
        self.search.textChanged.connect(self._search_timer.start)
        for c in (self.f_source, self.f_rel, self.f_dup, self.f_kind, self.f_action):
            c.currentIndexChanged.connect(self._apply_filters)
        for cb in (self.f_err, self.f_warn, self.f_renamed):
            cb.toggled.connect(self._apply_filters)
        self.clear_filters.clicked.connect(self._clear_filters)
        self.tree_all.clicked.connect(self._tree_reset)
        self.table.selectionModel().selectionChanged.connect(self._selection_changed)
        self.btn_exclude.clicked.connect(lambda: self._emit_exclude(True))
        self.btn_include.clicked.connect(lambda: self._emit_exclude(False))
        self.btn_date.clicked.connect(self._edit_date)
        self.btn_clear_date.clicked.connect(
            lambda: self.date_requested.emit(self.selected_ids(), None))
        self.btn_open.clicked.connect(self._open_folder)
        self.btn_reports.clicked.connect(self.reports_requested.emit)
        self._dest_prefix = ""
        self._editable = True
        self._selection_changed()

    @staticmethod
    def _combo(all_label: str, labels: dict[str, str]) -> QComboBox:
        c = QComboBox()
        c.addItem(all_label, "")
        for k, v in labels.items():
            c.addItem(tr(v), k)
        return c

    # ------------------------------------------------------------------ state
    def set_run(self, run_id: str | None, stats: Stats | None = None) -> None:
        self.run_id = run_id
        self._dest_prefix = ""
        self.model.set_run(run_id)
        if run_id is None:
            self.set_stats(None)
            self.tree.setModel(build_tree_model(None))
            self.detail.clear()
            return
        self.set_stats(stats or self.engine.stats(run_id))
        self.refresh_tree()
        self._apply_filters()

    def refresh(self, stats: Stats | None = None) -> None:
        if self.run_id is None:
            return
        self.set_stats(stats or self.engine.stats(self.run_id))
        self.refresh_tree()
        self.model.refresh()
        self._update_count()
        self._selection_changed()

    def refresh_tree(self) -> None:
        if self.run_id is None:
            return
        self.tree.setModel(build_tree_model(self.engine.tree(self.run_id)))
        self.tree.expandToDepth(1)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)

    def set_stats(self, stats: Stats | None) -> None:
        for key, tile in self.tiles.items():
            if stats is None:
                tile.value.setText("—")
                continue
            v = int(getattr(stats, key))
            tile.value.setText(human_size(v) if key.endswith("bytes") else human_int(v))

    def set_outdated(self, outdated: bool, message: str = "") -> None:
        self.banner.setVisible(outdated)
        self.banner.setText(message or tr(
            "⚠ Nouvel aperçu requis : la configuration a changé depuis cet aperçu. "
            "La copie et le déplacement sont désactivés."))
        self._editable = not outdated
        self._selection_changed()

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        self._selection_changed()

    # ------------------------------------------------------------------ filters
    def current_query(self) -> ItemQuery:
        def val(c: QComboBox) -> tuple[str, ...]:
            d = c.currentData()
            return (d,) if d else ()

        rel = self.f_rel.currentData()
        return replace(
            self.model.query, search=self.search.text().strip(), date_sources=val(self.f_source),
            reliabilities=(int(rel),) if rel else (), dup_statuses=val(self.f_dup),
            kinds=val(self.f_kind), actions=val(self.f_action),
            only_errors=self.f_err.isChecked(), only_warnings=self.f_warn.isChecked(),
            only_renamed=self.f_renamed.isChecked(), dest_prefix=self._dest_prefix)

    def _apply_filters(self) -> None:
        self.model.set_query(self.current_query())
        self._update_count()
        self._selection_changed()

    def _update_count(self) -> None:
        if self.run_id is None:
            self.count_label.setText("")
            return
        total = self.engine.count_items(self.run_id)
        shown = self.model.rowCount()
        self.count_label.setText(tr("%1 / %2 lignes").replace("%1", human_int(shown)).replace(
            "%2", human_int(total)))

    def _clear_filters(self) -> None:
        for c in (self.f_source, self.f_rel, self.f_dup, self.f_kind, self.f_action):
            c.blockSignals(True)
            c.setCurrentIndex(0)
            c.blockSignals(False)
        for cb in (self.f_err, self.f_warn, self.f_renamed):
            cb.blockSignals(True)
            cb.setChecked(False)
            cb.blockSignals(False)
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self._dest_prefix = ""
        self._apply_filters()

    def _tree_clicked(self, index: QModelIndex) -> None:
        model = self.tree.model()
        path = model.data(model.index(index.row(), 0, index.parent()), Qt.ItemDataRole.UserRole)
        self._dest_prefix = str(path or "")
        if not index.parent().isValid():
            self._dest_prefix = ""
        self._apply_filters()

    def _tree_reset(self) -> None:
        self._dest_prefix = ""
        self.tree.clearSelection()
        self._apply_filters()

    # ------------------------------------------------------------------ selection & actions
    def selected_ids(self) -> list[int]:
        rows = sorted({i.row() for i in self.table.selectionModel().selectedRows()})
        ids = []
        for r in rows:
            it = self.model.item(r)
            if it is not None:
                ids.append(it.item_id)
        return ids

    def _selection_changed(self, *_args: object) -> None:
        ids = self.selected_ids() if self.run_id else []
        can = bool(ids) and self._editable and not getattr(self, "_busy", False)
        for b in (self.btn_exclude, self.btn_include, self.btn_date, self.btn_clear_date):
            b.setEnabled(can)
        self.btn_open.setEnabled(len(ids) == 1)
        self.btn_reports.setEnabled(self.run_id is not None)
        if len(ids) == 1 and self.run_id:
            self._show_detail(ids[0])
        elif not ids:
            self.detail.setHtml(tr("<i>Sélectionnez un fichier pour voir le détail de la "
                                   "date retenue, des candidats rejetés et des doublons.</i>"))

    def _show_detail(self, item_id: int) -> None:
        assert self.run_id is not None
        d = self.engine.item_detail(self.run_id, item_id)
        e = html.escape
        parts = [f"<b>{e(d['name'])}</b><br><span>{e(d['path'])}</span><br>"]
        src = tr(DATE_SOURCE_LABELS.get(d["date_source"], d["date_source"]))
        parts.append(f"{tr('Date retenue')} : <b>{e(d['date'] or '—')}</b> · {e(src)} "
                     f"({e(d['date_field'])}) · {tr('fiabilité')} "
                     f"{e(tr(RELIABILITY_LABELS.get(d['reliability'], '')))}")
        if d["date_offset"]:
            parts.append(f" · {tr('décalage')} {e(d['date_offset'])}")
        if d["manual_date"]:
            parts.append(f" · <i>{tr('correction manuelle')}</i> ({tr('date automatique')} : "
                         f"{e(d['auto_date'] or '—')})")
        parts.append(f"<br>{tr('Destination')} : {e(d['dest_path'] or '—')}")
        if d["error"]:
            parts.append(f"<br><span style='color:#c62828'>{tr('Erreur')} : "
                         f"{e(tr(d['error']))}</span>")
        if d["warnings"]:
            parts.append(f"<br><span style='color:#b26a00'>{tr('Avertissements')} : "
                         f"{e(tr(d['warnings']))}</span>")
        if d["rejected"]:
            parts.append(f"<br><b>{tr('Autres candidats')}</b><ul>")
            for field, value, reason in d["rejected"]:
                parts.append(f"<li>{e(field)} = « {e(str(value))} » : {e(tr(reason))}</li>")
            parts.append("</ul>")
        if d["group"]:
            parts.append(f"<b>{tr('Groupe de doublons')} {e(d['dup_group'])}</b><ul>")
            for g in d["group"]:
                parts.append(f"<li>{e(g['path'])} — {e(tr(DUP_LABELS.get(g['dup_status'], '')))}"
                             f" — {e(tr(ACTION_LABELS.get(g['action'], '')))}</li>")
            parts.append("</ul>")
        if d["sidecars"]:
            parts.append(f"<b>{tr('Fichiers associés')}</b><ul>")
            for s in d["sidecars"]:
                parts.append(f"<li>{e(s['path'])}</li>")
            parts.append("</ul>")
        self.detail.setHtml("".join(parts))

    def _emit_exclude(self, excluded: bool) -> None:
        ids = self.selected_ids()
        if ids:
            self.exclude_requested.emit(ids, excluded)

    def _edit_date(self) -> None:
        ids = self.selected_ids()
        if not ids:
            return
        first = self.model.item(self.table.selectionModel().selectedRows()[0].row())
        dlg = DateDialog(self, first.date if first else None)
        if dlg.exec():
            self.date_requested.emit(ids, dlg.value())

    def _open_folder(self) -> None:
        ids = self.selected_ids()
        if len(ids) == 1 and self.run_id:
            d = self.engine.item_detail(self.run_id, ids[0])
            open_path(os.path.dirname(d["path"]))

    def _menu(self, pos: QPoint) -> None:
        if not self.selected_ids():
            return
        m = QMenu(self)
        for b in (self.btn_exclude, self.btn_include, self.btn_date, self.btn_clear_date,
                  self.btn_open):
            act = m.addAction(b.text())
            act.setEnabled(b.isEnabled())
            act.triggered.connect(b.click)
        m.exec(self.table.viewport().mapToGlobal(pos))
