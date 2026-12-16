"""Step 1: configure sources, exclusions, destination and sorting options."""

from __future__ import annotations

import os
from zoneinfo import available_timezones

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from trieur.core.config import (
    MONTH_NAMES,
    PHOTO_EXTENSIONS,
    SIDECAR_EXTENSIONS,
    VIDEO_EXTENSIONS,
    Config,
    validate,
)
from trieur.core.models import DuplicatePolicy, Hierarchy, Reliability
from trieur.gui.common import free_space, human_size, pick_directories, pick_directory, tr


class PathList(QWidget):
    """List of folders with add (picker or typed path), edit and remove."""

    changed = Signal()

    def __init__(self, title_add: str, allow_typed: bool = True, pick: bool = True,
                 placeholder: str = ""):
        super().__init__()
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setMinimumHeight(80)
        self.list.setMaximumHeight(170)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText(placeholder or tr("Saisir un chemin puis Entrée"))
        self.btn_pick = QPushButton(title_add)
        self.btn_add = QPushButton(tr("Ajouter"))
        self.btn_edit = QPushButton(tr("Modifier"))
        self.btn_remove = QPushButton(tr("Retirer"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.list)
        row = QHBoxLayout()
        row.addWidget(self.edit, 1)
        row.addWidget(self.btn_add)
        lay.addLayout(row)
        row2 = QHBoxLayout()
        if pick:
            row2.addWidget(self.btn_pick)
        else:
            self.btn_pick.hide()
        row2.addWidget(self.btn_edit)
        row2.addWidget(self.btn_remove)
        row2.addStretch(1)
        lay.addLayout(row2)
        self.edit.setVisible(allow_typed)
        self.btn_add.setVisible(allow_typed)
        self.btn_pick.clicked.connect(self._pick)
        self.btn_add.clicked.connect(self._add_typed)
        self.edit.returnPressed.connect(self._add_typed)
        self.btn_remove.clicked.connect(self.remove_selected)
        self.btn_edit.clicked.connect(self._edit)
        self.list.itemDoubleClicked.connect(lambda _i: self._edit())
        self.list.itemSelectionChanged.connect(self._update_buttons)
        self._update_buttons()

    def _update_buttons(self) -> None:
        n = len(self.list.selectedItems())
        self.btn_remove.setEnabled(n > 0)
        self.btn_edit.setEnabled(n == 1)

    def values(self) -> list[str]:
        return [self.list.item(i).text() for i in range(self.list.count())]

    def set_values(self, values: list[str]) -> None:
        self.list.clear()
        for v in values:
            self.list.addItem(QListWidgetItem(v))
        self._update_buttons()

    def add(self, value: str) -> bool:
        value = value.strip()
        if not value or value in self.values():
            return False
        self.list.addItem(QListWidgetItem(value))
        self.changed.emit()
        return True

    def _pick(self) -> None:
        start = self.values()[-1] if self.values() else ""
        for d in pick_directories(self, tr("Choisir un ou plusieurs dossiers"), start):
            self.add(d)

    def _add_typed(self) -> None:
        if self.add(os.path.normpath(self.edit.text()) if self.edit.text().strip() else ""):
            self.edit.clear()

    def _edit(self) -> None:
        items = self.list.selectedItems()
        if len(items) != 1:
            return
        text, ok = QInputDialog.getText(self, tr("Modifier"), tr("Valeur :"),
                                        QLineEdit.EchoMode.Normal, items[0].text())
        if ok and text.strip():
            items[0].setText(text.strip())
            self.changed.emit()

    def remove_selected(self) -> None:
        for it in self.list.selectedItems():
            self.list.takeItem(self.list.row(it))
        self.changed.emit()


class ConfigPage(QWidget):
    changed = Signal()
    preview_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._loading = False
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll, 1)
        body = QWidget()
        scroll.setWidget(body)
        grid = QGridLayout(body)

        # Sources
        self.sources = PathList(tr("Parcourir…"))
        self.sources_msg = QLabel()
        self.sources_msg.setWordWrap(True)
        g = QGroupBox(tr("Dossiers source"))
        v = QVBoxLayout(g)
        v.addWidget(QLabel(tr("Les sous-dossiers sont analysés récursivement.")))
        v.addWidget(self.sources)
        v.addWidget(self.sources_msg)
        grid.addWidget(g, 0, 0)

        # Exclusions
        self.excluded = PathList(tr("Parcourir…"))
        self.patterns = PathList("", pick=False,
                                 placeholder=tr("Motif : *cache*, .thumbnails, *.tmp…"))
        g = QGroupBox(tr("Exclusions"))
        v = QVBoxLayout(g)
        v.addWidget(QLabel(tr("Dossiers exclus (avec tous leurs sous-dossiers) :")))
        v.addWidget(self.excluded)
        v.addWidget(QLabel(tr("Motifs exclus (noms de dossiers ou de fichiers, jokers, "
                              "extensions) :")))
        v.addWidget(self.patterns)
        grid.addWidget(g, 0, 1)

        # Destination
        self.dest = QLineEdit()
        self.dest_btn = QPushButton(tr("Parcourir…"))
        self.dest_space = QLabel()
        self.dest_msg = QLabel()
        self.dest_msg.setWordWrap(True)
        g = QGroupBox(tr("Destination"))
        v = QVBoxLayout(g)
        row = QHBoxLayout()
        row.addWidget(self.dest, 1)
        row.addWidget(self.dest_btn)
        v.addLayout(row)
        v.addWidget(self.dest_space)
        v.addWidget(self.dest_msg)
        grid.addWidget(g, 1, 0)

        # Organisation
        self.h_group = QButtonGroup(self)
        self.h_radios = {
            Hierarchy.YEAR_MONTH: QRadioButton(tr("Année / Mois   (2024\\08\\)")),
            Hierarchy.YEAR_MONTH_DAY: QRadioButton(tr("Année / Mois / Jour   (2024\\08\\24\\)")),
            Hierarchy.YEAR_MONTH_NAME: QRadioButton(
                tr("Année / Mois avec nom   (2024\\08 - August\\)")),
        }
        self.example = QLabel()
        self.example.setWordWrap(True)
        g = QGroupBox(tr("Organisation"))
        v = QVBoxLayout(g)
        for r in self.h_radios.values():
            self.h_group.addButton(r)
            v.addWidget(r)
        v.addWidget(QLabel(tr("Les noms de fichiers d'origine sont conservés, sauf conflit "
                              "(suffixe _001, _002…).")))
        v.addWidget(self.example)
        grid.addWidget(g, 1, 1)

        # Dates
        self.min_rel = QComboBox()
        for label, rel in ((tr("Élevée (EXIF uniquement)"), Reliability.HIGH),
                           (tr("Bonne (toutes les métadonnées)"), Reliability.GOOD),
                           (tr("Moyenne (métadonnées ou nom de fichier) — recommandé"),
                            Reliability.MEDIUM),
                           (tr("Faible (accepte la date de modification)"), Reliability.LOW)):
            self.min_rel.addItem(label, int(rel))
        self.min_year = QSpinBox()
        self.min_year.setRange(1800, 2100)
        self.tz = QComboBox()
        self.tz.addItem(tr("Fuseau horaire de Windows"), "")
        for name in sorted(available_timezones()):
            if "/" in name and not name.startswith(("Etc/", "SystemV/", "posix/", "right/")):
                self.tz.addItem(name, name)
        g = QGroupBox(tr("Dates"))
        f = QFormLayout(g)
        f.addRow(tr("Fiabilité minimale acceptée :"), self.min_rel)
        f.addRow(QLabel(tr("En dessous, les fichiers vont dans « Unknown Date ».")))
        f.addRow(tr("Année minimale valide :"), self.min_year)
        f.addRow(tr("Fuseau des vidéos (dates UTC) :"), self.tz)
        grid.addWidget(g, 2, 0)

        # Duplicates
        self.d_group = QButtonGroup(self)
        self.d_radios = {
            DuplicatePolicy.SKIP_IDENTICAL: QRadioButton(
                tr("Ignorer les fichiers identiques (recommandé)")),
            DuplicatePolicy.KEEP_ALL: QRadioButton(tr("Tout conserver (renommage automatique)")),
            DuplicatePolicy.SEPARATE_FOLDER: QRadioButton(
                tr("Placer les doublons dans un dossier _Duplicates")),
        }
        g = QGroupBox(tr("Doublons"))
        v = QVBoxLayout(g)
        for r in self.d_radios.values():
            self.d_group.addButton(r)
            v.addWidget(r)
        v.addWidget(QLabel(tr("Doublon = contenu identique (SHA-256). Aucun fichier source "
                              "n'est jamais supprimé.")))
        grid.addWidget(g, 2, 1)

        # Advanced
        self.photo_ext = QLineEdit()
        self.video_ext = QLineEdit()
        self.sidecar_ext = QLineEdit()
        self.reset_ext = QPushButton(tr("Extensions par défaut"))
        self.workers = QSpinBox()
        self.workers.setRange(0, 16)
        self.workers.setSpecialValueText(tr("Automatique"))
        self.batch = QSpinBox()
        self.batch.setRange(10, 2000)
        self.hash_workers = QSpinBox()
        self.hash_workers.setRange(1, 16)
        self.follow = QCheckBox(tr("Suivre les liens symboliques et jonctions (déconseillé)"))
        self.offline = QCheckBox(tr("Ignorer les fichiers OneDrive « en ligne uniquement »"))
        self.month_lang = QComboBox()
        self.month_lang.addItem(tr("Anglais (August)"), "en")
        self.month_lang.addItem(tr("Français (Août)"), "fr")
        self.csv_sep = QComboBox()
        for label, sep in ((tr("Point-virgule (Excel français)"), ";"), (tr("Virgule"), ","),
                           (tr("Tabulation"), "\t")):
            self.csv_sep.addItem(label, sep)
        self.html = QCheckBox(tr("Générer aussi un rapport HTML"))
        self.junk = QLineEdit()
        self.junk.setToolTip(tr("Un dossier qui ne contient que ces fichiers est considéré comme "
                                "vide (jokers acceptés). Les photos, vidéos et fichiers associés "
                                "ne comptent jamais comme fichiers ignorés."))
        g = QGroupBox(tr("Avancé"))
        f = QFormLayout(g)
        f.addRow(tr("Extensions photo :"), self.photo_ext)
        f.addRow(tr("Extensions vidéo :"), self.video_ext)
        f.addRow(tr("Fichiers associés (sidecars) :"), self.sidecar_ext)
        f.addRow("", self.reset_ext)
        f.addRow(tr("Processus ExifTool :"), self.workers)
        f.addRow(tr("Fichiers par lot ExifTool :"), self.batch)
        f.addRow(tr("Threads de hachage :"), self.hash_workers)
        f.addRow(tr("Langue des noms de mois :"), self.month_lang)
        f.addRow(tr("Séparateur CSV :"), self.csv_sep)
        f.addRow("", self.follow)
        f.addRow("", self.offline)
        f.addRow("", self.html)
        f.addRow(tr("Fichiers ignorés dans les dossiers vides :"), self.junk)
        grid.addWidget(g, 3, 0, 1, 2)

        # Footer
        self.messages = QLabel()
        self.messages.setWordWrap(True)
        self.preview_btn = QPushButton(tr("Lancer l'aperçu"))
        self.preview_btn.setObjectName("primary")
        self.preview_btn.setMinimumHeight(36)
        foot = QHBoxLayout()
        foot.addWidget(self.messages, 1)
        foot.addWidget(self.preview_btn)
        outer.addLayout(foot)

        # Signals
        for w in (self.sources, self.excluded, self.patterns):
            w.changed.connect(self._on_change)
        self.dest.textChanged.connect(self._on_change)
        self.dest_btn.clicked.connect(self._pick_dest)
        for grp in (self.h_group, self.d_group):
            grp.buttonToggled.connect(lambda *_: self._on_change())
        for combo in (self.min_rel, self.tz, self.month_lang, self.csv_sep):
            combo.currentIndexChanged.connect(self._on_change)
        for spin in (self.min_year, self.workers, self.batch, self.hash_workers):
            spin.valueChanged.connect(self._on_change)
        for edit in (self.photo_ext, self.video_ext, self.sidecar_ext, self.junk):
            edit.editingFinished.connect(self._on_change)
        for cb in (self.follow, self.offline, self.html):
            cb.toggled.connect(self._on_change)
        self.reset_ext.clicked.connect(self._reset_ext)
        self.preview_btn.clicked.connect(self.preview_requested.emit)
        self._space_timer = QTimer(self)
        self._space_timer.setSingleShot(True)
        self._space_timer.setInterval(400)
        self._space_timer.timeout.connect(self._refresh_space)

    # ------------------------------------------------------------------ config binding
    def set_config(self, cfg: Config) -> None:
        self._loading = True
        try:
            self.sources.set_values(cfg.sources)
            self.excluded.set_values(cfg.excluded_dirs)
            self.patterns.set_values(cfg.exclude_patterns)
            self.dest.setText(cfg.destination)
            self.h_radios[cfg.hierarchy].setChecked(True)
            self.d_radios[cfg.duplicate_policy].setChecked(True)
            self.min_rel.setCurrentIndex(max(0, self.min_rel.findData(int(cfg.min_reliability))))
            self.min_year.setValue(cfg.min_year)
            idx = self.tz.findData(cfg.video_timezone)
            self.tz.setCurrentIndex(max(0, idx))
            self.photo_ext.setText(" ".join(cfg.photo_extensions))
            self.video_ext.setText(" ".join(cfg.video_extensions))
            self.sidecar_ext.setText(" ".join(cfg.sidecar_extensions))
            self.workers.setValue(cfg.exiftool_workers)
            self.batch.setValue(cfg.exiftool_batch_size)
            self.hash_workers.setValue(cfg.hash_workers)
            self.follow.setChecked(cfg.follow_links)
            self.offline.setChecked(cfg.skip_offline)
            self.month_lang.setCurrentIndex(max(0, self.month_lang.findData(cfg.month_language)))
            self.csv_sep.setCurrentIndex(max(0, self.csv_sep.findData(cfg.csv_separator)))
            self.html.setChecked(cfg.html_report)
            self.junk.setText(" ".join(cfg.junk_patterns))
            self._base = cfg
        finally:
            self._loading = False
        self._refresh_feedback()
        self._refresh_space()

    def config(self) -> Config:
        base = getattr(self, "_base", Config())
        h = next((k for k, r in self.h_radios.items() if r.isChecked()), Hierarchy.YEAR_MONTH)
        d = next((k for k, r in self.d_radios.items() if r.isChecked()),
                 DuplicatePolicy.SKIP_IDENTICAL)

        def exts(edit: QLineEdit) -> list[str]:
            return [e for e in edit.text().replace(",", " ").replace(";", " ").split() if e]

        return base.copy(
            sources=self.sources.values(), excluded_dirs=self.excluded.values(),
            exclude_patterns=self.patterns.values(), destination=self.dest.text().strip(),
            hierarchy=h, duplicate_policy=d,
            min_reliability=Reliability(self.min_rel.currentData()),
            min_year=self.min_year.value(), video_timezone=self.tz.currentData() or "",
            photo_extensions=exts(self.photo_ext), video_extensions=exts(self.video_ext),
            sidecar_extensions=exts(self.sidecar_ext), exiftool_workers=self.workers.value(),
            exiftool_batch_size=self.batch.value(), hash_workers=self.hash_workers.value(),
            follow_links=self.follow.isChecked(), skip_offline=self.offline.isChecked(),
            month_language=self.month_lang.currentData(), csv_separator=self.csv_sep.currentData(),
            html_report=self.html.isChecked(), junk_patterns=self.junk.text().split())

    def _reset_ext(self) -> None:
        self.photo_ext.setText(" ".join(PHOTO_EXTENSIONS))
        self.video_ext.setText(" ".join(VIDEO_EXTENSIONS))
        self.sidecar_ext.setText(" ".join(SIDECAR_EXTENSIONS))
        self._on_change()

    def _pick_dest(self) -> None:
        d = pick_directory(self, tr("Choisir le dossier de destination"), self.dest.text())
        if d:
            self.dest.setText(d)

    def _on_change(self) -> None:
        if self._loading:
            return
        self._refresh_feedback()
        self._space_timer.start()
        self.changed.emit()

    # ------------------------------------------------------------------ feedback
    def validation(self) -> tuple[list[str], list[str]]:
        v = validate(self.config())
        return v.errors, v.warnings

    def _refresh_feedback(self) -> None:
        cfg = self.config()
        errors, warnings = self.validation()
        src_err = [e for e in errors if "source" in e.lower()]
        self.sources_msg.setText("\n".join(tr(e) for e in src_err))
        self.sources_msg.setStyleSheet("color:#c62828" if src_err else "")
        dest_msgs = [m for m in errors + warnings if "destination" in m.lower()]
        self.dest_msg.setText("\n".join(tr(m) for m in dest_msgs))
        self.dest_msg.setStyleSheet("color:#c62828" if any(m in errors for m in dest_msgs)
                                    else "color:#b26a00")
        lines = [f"⛔ {tr(e)}" for e in errors] + [f"⚠ {tr(w)}" for w in warnings]
        self.messages.setText("\n".join(lines) if lines else tr(
            "Configuration valide. L'aperçu ne modifie aucun fichier."))
        self.preview_btn.setEnabled(not errors)
        dest = cfg.destination or "…"
        if cfg.hierarchy == Hierarchy.YEAR_MONTH_DAY:
            ex = os.path.join(dest, "2024", "08", "24", "IMG_1234.jpg")
        elif cfg.hierarchy == Hierarchy.YEAR_MONTH_NAME:
            names = MONTH_NAMES.get(cfg.month_language, MONTH_NAMES["en"])
            ex = os.path.join(dest, "2024", f"08 - {names[7]}", "IMG_1234.jpg")
        else:
            ex = os.path.join(dest, "2024", "08", "IMG_1234.jpg")
        self.example.setText(tr("Exemple : ") + ex)

    def _refresh_space(self) -> None:
        dest = self.dest.text().strip()
        free = free_space(dest) if dest else None
        if free is None:
            self.dest_space.setText(tr("Espace libre : inconnu (lecteur absent ?)"))
        else:
            self.dest_space.setText(tr("Espace libre : ") + human_size(free))
