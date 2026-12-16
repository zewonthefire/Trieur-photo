"""Small shared GUI helpers: formatting, folder pickers, disk space, opening paths."""

from __future__ import annotations

import os
import shutil

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QListView,
    QTreeView,
    QWidget,
)

from trieur import i18n


def tr(text: str) -> str:
    """Interface text (and engine messages) in the chosen language."""
    return i18n.tr(text)


def human_size(n: float) -> str:
    en = i18n.language() == "en"
    units = ("B", "KB", "MB", "GB", "TB") if en else ("o", "Ko", "Mo", "Go", "To")
    size = float(n)
    for unit in units:
        if abs(size) < 1024 or unit == units[-1]:
            if unit == units[0]:
                return f"{int(size)} {unit}"
            text = f"{size:.1f} {unit}"
            return text if en else text.replace(".", ",")
        size /= 1024
    return f"{n} {units[0]}"


def human_int(n: int) -> str:
    return f"{n:,}" if i18n.language() == "en" else f"{n:,}".replace(",", " ")


def human_duration(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    s = int(seconds)
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h} h {m:02d} min"
    if m:
        return f"{m} min {s:02d} s"
    return f"{s} s"


def nearest_existing(path: str) -> str:
    p = path
    while p and not os.path.exists(p):
        parent = os.path.dirname(p)
        if parent == p:
            return ""
        p = parent
    return p


def free_space(path: str) -> int | None:
    base = nearest_existing(path)
    if not base:
        return None
    try:
        return shutil.disk_usage(base).free
    except OSError:
        return None


def pick_directories(parent: QWidget, title: str, start: str = "") -> list[str]:
    """Folder picker allowing several folders at once."""
    dlg = QFileDialog(parent, title, start)
    dlg.setFileMode(QFileDialog.FileMode.Directory)
    dlg.setOption(QFileDialog.Option.ShowDirsOnly, True)
    dlg.setOption(QFileDialog.Option.DontUseNativeDialog, True)
    for view in dlg.findChildren(QListView) + dlg.findChildren(QTreeView):
        view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    if dlg.exec():
        return [os.path.normpath(p) for p in dlg.selectedFiles()]
    return []


def pick_directory(parent: QWidget, title: str, start: str = "") -> str:
    d = QFileDialog.getExistingDirectory(parent, title, start)
    return os.path.normpath(d) if d else ""


def open_path(path: str) -> None:
    if path:
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))
