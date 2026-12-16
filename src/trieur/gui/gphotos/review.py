"""Manual review: exported and local versions side by side, synchronised zoom,
metadata differences, hash comparison, decisions (approve, exclude, protect, import)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPixmap, QResizeEvent
from PySide6.QtWidgets import (
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from trieur.gphotos.api import GPhotosEngine
from trieur.gphotos.models import Decision, is_video_ext
from trieur.gui.common import tr
from trieur.gui.gphotos.common import level_label, size_text


class ImagePane(QScrollArea):
    def __init__(self, title: str) -> None:
        super().__init__()
        self.title = title
        self.label = QLabel(title)
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setWidget(self.label)
        self.setWidgetResizable(False)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._pix: QPixmap | None = None

    def set_data(self, data: bytes | None, text: str = "") -> None:
        self._pix = None
        if data:
            pix = QPixmap()
            if pix.loadFromData(data):
                self._pix = pix
        if self._pix is None:
            self.label.setWordWrap(True)
            self.label.setText(text or tr("Pas d'aperçu"))
            w = max(200, self.viewport().width() - 8)
            self.label.resize(w, max(40, self.label.heightForWidth(w)))

    def zoom(self, percent: int) -> None:
        """``percent`` of the size that fits the pane (100 = whole image visible)."""
        if self._pix is None:
            return
        vp = self.viewport().size()
        fit = min(max(1, vp.width() - 4) / self._pix.width(),
                  max(1, vp.height() - 4) / self._pix.height())
        w = max(1, int(self._pix.width() * fit * percent / 100))
        self.label.setPixmap(self._pix.scaledToWidth(w, Qt.TransformationMode.SmoothTransformation))
        self.label.adjustSize()


class ReviewPage(QWidget):
    decided = Signal()
    recover_requested = Signal(list)

    def __init__(self, gpe: GPhotosEngine) -> None:
        super().__init__()
        self.gpe = gpe
        self.queue: list[int] = []
        self.idx = 0
        self.detail: dict[str, Any] = {}
        lay = QVBoxLayout(self)
        nav = QHBoxLayout()
        self.prev_btn = QPushButton("◀ " + tr("Précédent"))
        self.next_btn = QPushButton(tr("Suivant") + " ▶")
        self.prev_btn.clicked.connect(lambda: self._move(-1))
        self.next_btn.clicked.connect(lambda: self._move(1))
        self.load_btn = QPushButton(tr("Charger les éléments à revoir"))
        self.load_btn.clicked.connect(self.load_queue)
        self.position = QLabel()
        nav.addWidget(self.load_btn)
        nav.addWidget(self.prev_btn)
        nav.addWidget(self.next_btn)
        nav.addWidget(self.position, 1)
        nav.addWidget(QLabel(tr("Zoom")))
        self.zoom = QSlider(Qt.Orientation.Horizontal)
        self.zoom.setRange(10, 400)
        self.zoom.setValue(100)
        self.zoom.setMaximumWidth(220)
        nav.addWidget(self.zoom)
        lay.addLayout(nav)
        self.title = QLabel()
        self.title.setWordWrap(True)
        lay.addWidget(self.title)
        panes = QGridLayout()
        self.left = ImagePane(tr("Version exportée (cloud)"))
        self.right = ImagePane(tr("Version locale"))
        self.candidate = QComboBox()
        self.candidate.currentIndexChanged.connect(self._show_candidate)
        panes.addWidget(QLabel("<b>" + tr("Version exportée (cloud)") + "</b>"), 0, 0)
        hr = QHBoxLayout()
        hr.addWidget(QLabel("<b>" + tr("Version locale") + "</b>"))
        hr.addWidget(self.candidate, 1)
        panes.addLayout(hr, 0, 1)
        panes.addWidget(self.left, 1, 0)
        panes.addWidget(self.right, 1, 1)
        self.open_export = QPushButton(tr("Ouvrir la version exportée"))
        self.open_local = QPushButton(tr("Ouvrir la version locale"))
        self.open_export.clicked.connect(self._open_export)
        self.open_local.clicked.connect(self._open_local)
        panes.addWidget(self.open_export, 2, 0)
        panes.addWidget(self.open_local, 2, 1)
        lay.addLayout(panes, 3)
        self.diff = QTableWidget(0, 3)
        self.diff.setHorizontalHeaderLabels([tr("Critère"), tr("Exporté"), tr("Local")])
        hh = self.diff.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.diff.verticalHeader().hide()
        lay.addWidget(self.diff, 2)
        acts = QHBoxLayout()
        self.buttons: dict[Decision, QPushButton] = {}
        for dec, text in ((Decision.APPROVE, "Approuver (suppression manuelle)"),
                          (Decision.EXCLUDE, "Exclure"), (Decision.PROTECT, "Protéger"),
                          (Decision.IMPORT, "Importer dans la bibliothèque")):
            b = QPushButton(tr(text))
            b.clicked.connect(lambda _=False, d=dec: self._decide(d))
            acts.addWidget(b)
            self.buttons[dec] = b
        lay.addLayout(acts)
        note = QLabel(tr("Une approbation ici n'autorise jamais la suppression automatique : "
                         "l'élément rejoint la liste de suppression manuelle, avec son lien."))
        note.setWordWrap(True)
        lay.addWidget(note)
        self.zoom.valueChanged.connect(self._zoom)
        for src, dst in ((self.left, self.right), (self.right, self.left)):
            src.horizontalScrollBar().valueChanged.connect(dst.horizontalScrollBar().setValue)
            src.verticalScrollBar().valueChanged.connect(dst.verticalScrollBar().setValue)
        self._update_nav()

    def load_queue(self, account_id: int | None = None) -> None:
        self.queue = self.gpe.items_for_review(account_id or None)
        self.idx = 0
        self._show()

    def show_item(self, item_id: int) -> None:
        if item_id not in self.queue:
            self.queue.insert(self.idx if self.queue else 0, item_id)
        self.idx = self.queue.index(item_id)
        self._show()

    def _move(self, step: int) -> None:
        if self.queue:
            self.idx = max(0, min(len(self.queue) - 1, self.idx + step))
            self._show()

    def _update_nav(self) -> None:
        n = len(self.queue)
        self.position.setText(f"{self.idx + 1} / {n}" if n else tr("Aucun élément à revoir."))
        self.prev_btn.setEnabled(self.idx > 0)
        self.next_btn.setEnabled(self.idx < n - 1)
        for b in self.buttons.values():
            b.setEnabled(bool(n))

    def _show(self) -> None:
        self._update_nav()
        if not self.queue:
            self.detail = {}
            self.title.setText("")
            self.left.set_data(None)
            self.right.set_data(None)
            self.diff.setRowCount(0)
            return
        self.detail = self.gpe.item_detail(self.queue[self.idx])
        it = self.detail.get("item", {})
        files = self.detail.get("files", [])
        self.title.setText(f"<b>{it.get('title', '')}</b> — {self.detail.get('account', '')}"
                           f" — {it.get('url') or tr('(aucune)')} — {tr('décision')} : "
                           f"{it.get('decision') or tr('aucune')}")
        self.candidate.blockSignals(True)
        self.candidate.clear()
        if files:
            f0 = files[0]
            if self.gpe.is_direct_export(int(f0["export_id"])):
                self.left.set_data(None, tr("Original vérifié dans Google Photos (mode direct) : "
                                            "« Ouvrir la version exportée » l'affiche dans le "
                                            "navigateur"))
            elif is_video_ext(f0["ext"]):
                self.left.set_data(None, tr("Vidéo : utilisez « Ouvrir la version exportée »"))
            else:
                self.left.set_data(self.gpe.export_thumbnail_large(int(f0["export_id"])))
            for m in f0.get("matches", []):
                self.candidate.addItem(f"{level_label(m['level'])} · {m['path']}", m)
        self.candidate.blockSignals(False)
        self._show_candidate()

    def _current_match(self) -> dict[str, Any] | None:
        data = self.candidate.currentData()
        return data if isinstance(data, dict) else None

    def _show_candidate(self) -> None:
        files = self.detail.get("files", [])
        m = self._current_match()
        if m is None:
            self.right.set_data(None, tr("Aucune version locale trouvée"))
        elif is_video_ext(m["ext"]):
            self.right.set_data(None, tr("Vidéo : utilisez « Ouvrir la version locale »"))
        else:
            self.right.set_data(self.gpe.local_preview(m["path"]))
        self._zoom(self.zoom.value())
        self.diff.setRowCount(0)
        if not files:
            return
        f = files[0]

        def date(ts: Any) -> str:
            try:
                return datetime.fromtimestamp(int(ts)).strftime("%Y-%m-%d %H:%M:%S")
            except (TypeError, ValueError, OverflowError, OSError):
                return ""

        rows = [
            (tr("Nom"), f["name"], m["name"] if m else ""),
            (tr("Taille"), size_text(f["size"]), size_text(m["size"]) if m else ""),
            (tr("Dimensions"), f"{f['width']}×{f['height']}" if f["width"] else "",
             f"{m['width']}×{m['height']}" if m and m["width"] else ""),
            (tr("Date de prise de vue (EXIF)"), f["exif_date"], m["exif_date"] if m else ""),
            (tr("Date Google Takeout"), date(self.detail["item"].get("taken_ts")), ""),
            (tr("Appareil"), f["model"], m["model"] if m else ""),
            (tr("Durée (s)"), f"{f['duration']:.2f}" if f["duration"] else "",
             f"{m['duration']:.2f}" if m and m["duration"] else ""),
            (tr("Codec / cadence"), f"{f['codec']} {f['fps'] or ''}".strip(),
             f"{m['codec']} {m['fps'] or ''}".strip() if m else ""),
            ("SHA-256", f["sha256"] or tr("non calculé"), (m["sha256"] or tr("non calculé"))
             if m else ""),
            (tr("Correspondance"), "", f"{level_label(m['level'])} ({m['detail']})" if m else ""),
            (tr("Rôle"), f["role"], ""),
            (tr("Association JSON"), f["assoc_state"], ""),
        ]
        for label, a, b in rows:
            i = self.diff.rowCount()
            self.diff.insertRow(i)
            for j, v in enumerate((label, a, b)):
                item = QTableWidgetItem(str(v))
                if j and a != b and a and b:
                    item.setForeground(Qt.GlobalColor.darkRed)
                self.diff.setItem(i, j, item)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._zoom(self.zoom.value())

    def _zoom(self, value: int) -> None:
        self.left.zoom(value)
        self.right.zoom(value)

    def _open_export(self) -> None:
        files = self.detail.get("files", [])
        if files:
            path = self.gpe.export_viewing_copy(int(files[0]["export_id"]))
            if path.startswith("https://"):
                QDesktopServices.openUrl(QUrl(path))  # direct mode: the item in Google Photos
            elif path:
                QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _open_local(self) -> None:
        m = self._current_match()
        if m is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(m["path"]))

    def _decide(self, decision: Decision) -> None:
        if not self.queue:
            return
        item_id = self.queue[self.idx]
        if decision == Decision.IMPORT:
            self.recover_requested.emit([item_id])
            return
        if decision == Decision.APPROVE:
            answer = QMessageBox.question(
                self, tr("Approuver"),
                tr("L'élément sera ajouté à la liste de suppression MANUELLE (lien direct). "
                   "L'automate ne le touchera jamais. Continuer ?"))
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.gpe.set_decision([item_id], decision)
        self.decided.emit()
        if self.idx < len(self.queue) - 1:
            self._move(1)
        else:
            self._show()
