"""Sources tab: local libraries and their role, exclusions, dates, Google accounts (direct
mode in the browser, or Takeout exports), backup policy, network share attestations."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from trieur.gphotos.config import AccountConfig, GPhotosConfig, LocalRoot
from trieur.gphotos.models import BackupPolicy, RootRole
from trieur.gui.common import tr

ROLE_LABELS = {RootRole.PERMANENT: "Bibliothèque permanente", RootRole.TRANSIT: "Transit",
               RootRole.EXCLUDED: "Exclu"}


class SourcesPage(QWidget):
    changed = Signal()
    attest_requested = Signal(str)  # network device id attested by the user
    login_requested = Signal(str)  # e-mail of the account whose browser should open
    test_requested = Signal(str)  # e-mail of the account whose connection is tested

    def __init__(self) -> None:
        super().__init__()
        self._cfg = GPhotosConfig()
        self._loading = False
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        lay = QVBoxLayout(body)

        # local libraries
        g = QGroupBox(tr("Dossiers et lecteurs locaux"))
        gl = QVBoxLayout(g)
        self.roots = QTableWidget(0, 3)
        self.roots.setHorizontalHeaderLabels([tr("Dossier"), tr("Rôle"), tr("Validé")])
        self.roots.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.roots.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        gl.addWidget(self.roots)
        row = QHBoxLayout()
        for text, slot in ((tr("Ajouter un dossier ou un lecteur…"), self._add_root),
                           (tr("Retirer"), self._remove_root),
                           (tr("Promouvoir en bibliothèque permanente…"), self._promote)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        row.addStretch(1)
        gl.addLayout(row)
        gl.addWidget(QLabel(tr("Un dossier Takeout ne compte jamais comme sauvegarde, sauf "
                               "promotion explicite et validée. Les lecteurs réseau (\\\\serveur"
                               "\\partage) sont acceptés.")))
        lay.addWidget(g)

        # exclusions and dates
        g2 = QGroupBox(tr("Exclusions et dates"))
        f2 = QFormLayout(g2)
        self.excl = QListWidget()
        self.excl.setMaximumHeight(90)
        eb = QHBoxLayout()
        add_ex = QPushButton(tr("Exclure un sous-dossier…"))
        add_ex.clicked.connect(self._add_excl)
        rm_ex = QPushButton(tr("Retirer"))
        rm_ex.clicked.connect(self._rm_excl)
        eb.addWidget(add_ex)
        eb.addWidget(rm_ex)
        eb.addStretch(1)
        wrap = QVBoxLayout()
        wrap.addWidget(self.excl)
        wrap.addLayout(eb)
        holder = QWidget()
        holder.setLayout(wrap)
        f2.addRow(tr("Sous-dossiers exclus"), holder)
        self.exts = QLineEdit()
        self.exts.setPlaceholderText(".png, .gif")
        self.exts.editingFinished.connect(self._emit)
        f2.addRow(tr("Extensions exclues"), self.exts)
        self.min_date = QLineEdit()
        self.max_date = QLineEdit()
        for w in (self.min_date, self.max_date):
            w.setPlaceholderText(tr("AAAA-MM-JJ (vide = sans limite)"))
            w.editingFinished.connect(self._emit)
        f2.addRow(tr("Date de prise de vue minimale"), self.min_date)
        f2.addRow(tr("Date de prise de vue maximale"), self.max_date)
        lay.addWidget(g2)

        # accounts and exports
        g3 = QGroupBox(tr("Comptes Google"))
        g3l = QHBoxLayout(g3)
        left = QVBoxLayout()
        self.accounts = QListWidget()
        self.accounts.currentRowChanged.connect(self._account_selected)
        left.addWidget(QLabel(tr("Comptes (gérés séparément)")))
        left.addWidget(self.accounts)
        ab = QHBoxLayout()
        b_add = QPushButton(tr("Ajouter un compte…"))
        b_add.clicked.connect(self._add_account)
        b_rm = QPushButton(tr("Retirer"))
        b_rm.clicked.connect(self._rm_account)
        ab.addWidget(b_add)
        ab.addWidget(b_rm)
        left.addLayout(ab)
        right = QVBoxLayout()
        self.mode = QLabel()
        self.mode.setWordWrap(True)
        right.addWidget(self.mode)
        lb = QHBoxLayout()
        self.login_btn = QPushButton(tr("Ouvrir le navigateur de connexion"))
        self.login_btn.setToolTip(tr("Ouvre Edge ou Chrome avec un profil réservé à ce compte. "
                                     "Connectez-vous vous-même : aucun mot de passe n'est lu "
                                     "ni conservé."))
        self.login_btn.clicked.connect(self._login)
        lb.addWidget(self.login_btn)
        self.test_btn = QPushButton(tr("Tester la connexion"))
        self.test_btn.setToolTip(tr("Vérifie, sans rien supprimer ni modifier, que l'application "
                                    "voit votre compte, lit la grille de photos, reconnaît la "
                                    "visionneuse et sait télécharger un original."))
        self.test_btn.clicked.connect(self._test)
        lb.addWidget(self.test_btn)
        lb.addStretch(1)
        right.addLayout(lb)
        pr = QHBoxLayout()
        pr.addWidget(QLabel(tr("Ce compte voit aussi les photos de :")))
        self.partner = QComboBox()
        self.partner.setToolTip(tr(
            "Partage avec un partenaire Google Photos : les photos de l'autre compte "
            "apparaissent dans celui-ci. Elles restent à leur propriétaire et ne sont jamais "
            "nettoyées depuis ce compte."))
        self.partner.currentIndexChanged.connect(self._partner_changed)
        pr.addWidget(self.partner, 1)
        right.addLayout(pr)
        self.takeouts = QListWidget()
        right.addWidget(QLabel(tr("Exports Takeout du compte sélectionné (facultatif)")))
        right.addWidget(self.takeouts)
        tb = QHBoxLayout()
        for text, slot in ((tr("Ajouter des archives ZIP…"), self._add_zips),
                           (tr("Ajouter un dossier extrait…"), self._add_takeout_dir),
                           (tr("Retirer"), self._rm_takeout)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            tb.addWidget(b)
        right.addLayout(tb)
        g3l.addLayout(left, 1)
        g3l.addLayout(right, 2)
        lay.addWidget(g3)

        # backup policy
        g4 = QGroupBox(tr("Politique de sauvegarde"))
        g4l = QVBoxLayout(g4)
        self.policy_group = QButtonGroup(self)
        self.policy_radios = {
            BackupPolicy.STANDARD: QRadioButton(tr("Standard : une copie permanente vérifiée")),
            BackupPolicy.RECOMMENDED: QRadioButton(
                tr("Recommandée : deux copies vérifiées sur deux supports physiques distincts")),
            BackupPolicy.CUSTOM: QRadioButton(tr("Personnalisée : nombre de copies "
                                                 "indépendantes vérifiées")),
        }
        for r in self.policy_radios.values():
            self.policy_group.addButton(r)
            g4l.addWidget(r)
            r.toggled.connect(self._emit)
        self.copies = QSpinBox()
        self.copies.setRange(1, 9)
        self.copies.valueChanged.connect(self._emit)
        cr = QHBoxLayout()
        cr.addWidget(QLabel(tr("Copies exigées (personnalisée)")))
        cr.addWidget(self.copies)
        cr.addStretch(1)
        g4l.addLayout(cr)
        self.attested = QLabel()
        attest = QPushButton(tr("Attester qu'un partage réseau n'est pas hébergé sur ce poste…"))
        attest.clicked.connect(self._attest)
        g4l.addWidget(self.attested)
        g4l.addWidget(attest)
        g4l.addWidget(QLabel(tr("Deux dossiers ou deux partitions d'un même disque ne comptent "
                                "que pour un support.")))
        lay.addWidget(g4)

        # speed
        g5 = QGroupBox(tr("Vitesse"))
        f5 = QFormLayout(g5)
        self.tabs_spin = QSpinBox()
        self.tabs_spin.setRange(1, 6)
        self.tabs_spin.setToolTip(tr("Nombre d'onglets du navigateur qui téléchargent des "
                                     "originaux en même temps, pour chaque compte (mode "
                                     "direct). Au-delà de 3, Google peut ralentir ou demander "
                                     "une vérification."))
        self.pause_spin = QDoubleSpinBox()
        self.pause_spin.setRange(0.0, 10.0)
        self.pause_spin.setSingleStep(0.5)
        self.pause_spin.setSuffix(" s")
        self.ssd_spin = QSpinBox()
        self.ssd_spin.setRange(1, 16)
        self.hdd_spin = QSpinBox()
        self.hdd_spin.setRange(1, 4)
        self.hdd_spin.setToolTip(tr("Un disque dur classique est plus rapide lu par un seul "
                                    "fil : n'augmentez qu'avec prudence."))
        self.quick_check = QCheckBox(tr("Parcours rapide de la grille Google Photos"))
        self.quick_check.setToolTip(tr("Arrête le défilement dès qu'une longue série de photos "
                                       "déjà connues est atteinte, et reprend le reste depuis "
                                       "la base. Un parcours complet est refait au moins une "
                                       "fois par semaine : lui seul voit les photos retirées "
                                       "de Google, et les photos anciennes ajoutées depuis."))
        self.quick_check.toggled.connect(self._emit)
        for spin in (self.tabs_spin, self.ssd_spin, self.hdd_spin):
            spin.valueChanged.connect(self._emit)
        self.pause_spin.valueChanged.connect(self._emit)
        f5.addRow(tr("Onglets en parallèle par compte (Google Photos)"), self.tabs_spin)
        f5.addRow(tr("Pause entre deux téléchargements, par onglet"), self.pause_spin)
        f5.addRow(tr("Fils de lecture par disque SSD"), self.ssd_spin)
        f5.addRow(tr("Fils de lecture par disque dur"), self.hdd_spin)
        f5.addRow(self.quick_check)
        self.cap_spin = QSpinBox()
        self.cap_spin.setRange(1, 5000)
        self.cap_spin.setSingleStep(100)
        self.trash_pause_spin = QDoubleSpinBox()
        self.trash_pause_spin.setRange(0.0, 60.0)
        self.trash_pause_spin.setSingleStep(1.0)
        self.trash_pause_spin.setSuffix(" s")
        self.cap_spin.valueChanged.connect(self._emit)
        self.trash_pause_spin.valueChanged.connect(self._emit)
        f5.addRow(tr("Mises à la corbeille par jour (maximum)"), self.cap_spin)
        f5.addRow(tr("Pause entre deux mises à la corbeille"), self.trash_pause_spin)
        lay.addWidget(g5)

        # near-identical photos
        g6 = QGroupBox(tr("Photos quasi identiques"))
        f6 = QFormLayout(g6)
        self.similar_check = QCheckBox(tr("Nettoyer aussi une photo quasi identique quand la "
                                          "copie locale est de qualité égale ou supérieure"))
        self.similar_check.setToolTip(tr(
            "Désactivé par défaut. Une photo de Google peut alors aller à la corbeille si sa "
            "copie locale est la même image (pixels identiques, ou ressemblance au moins égale "
            "au seuil avec la même seconde de prise de vue et le même nom de fichier) et "
            "qu'elle a au moins autant de pixels (et autant d'octets à taille égale). Les "
            "autres contrôles restent : deux copies selon la politique, simulation, "
            "approbation, et original Google retéléchargé juste avant la corbeille. Si la "
            "version Google est meilleure, c'est elle qui est gardée."))
        self.similar_spin = QDoubleSpinBox()
        self.similar_spin.setRange(97.0, 100.0)
        self.similar_spin.setSingleStep(0.5)
        self.similar_spin.setDecimals(1)
        self.similar_spin.setSuffix(" %")
        self.similar_check.toggled.connect(self._emit)
        self.similar_spin.valueChanged.connect(self._emit)
        f6.addRow(self.similar_check)
        f6.addRow(tr("Ressemblance minimale"), self.similar_spin)
        lay.addWidget(g6)
        lay.addStretch(1)
        self.roots.cellChanged.connect(lambda *_: self._emit())

    # -------------------------------------------------------------- config in / out
    def set_config(self, cfg: GPhotosConfig) -> None:
        self._loading = True
        self._cfg = cfg
        self.roots.setRowCount(0)
        for r in cfg.local_roots:
            self._append_root(r)
        self.excl.clear()
        self.excl.addItems(cfg.excluded_dirs)
        self.exts.setText(", ".join(cfg.excluded_extensions))
        self.min_date.setText(cfg.min_date)
        self.max_date.setText(cfg.max_date)
        self.accounts.clear()
        for a in cfg.accounts:
            self.accounts.addItem(a.email)
        if cfg.accounts:
            self.accounts.setCurrentRow(0)
        self.policy_radios[cfg.backup_policy].setChecked(True)
        self.copies.setValue(cfg.custom_copies)
        self.tabs_spin.setValue(cfg.direct_workers)
        self.pause_spin.setValue(cfg.direct_interval_s)
        self.quick_check.setChecked(cfg.direct_quick_crawl)
        self.cap_spin.setValue(cfg.daily_cap)
        self.trash_pause_spin.setValue(cfg.interval_s)
        self.similar_check.setChecked(cfg.similar_cleanup)
        self.similar_spin.setValue(round(cfg.similar_min_score * 100, 1))
        self.ssd_spin.setValue(cfg.hash_workers_ssd)
        self.hdd_spin.setValue(cfg.hash_workers_hdd)
        self.attested.setText(tr("Partages attestés : ") + (", ".join(cfg.attested_independent)
                                                          or tr("aucun")))
        self._loading = False
        self._account_selected(self.accounts.currentRow())

    def _append_root(self, r: LocalRoot) -> None:
        i = self.roots.rowCount()
        self.roots.insertRow(i)
        item = QTableWidgetItem(r.path)
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.roots.setItem(i, 0, item)
        combo = QComboBox()
        for role, label in ROLE_LABELS.items():
            combo.addItem(tr(label), str(role))
        combo.setCurrentIndex(max(0, combo.findData(str(r.role))))
        combo.currentIndexChanged.connect(lambda *_: self._emit())
        self.roots.setCellWidget(i, 1, combo)
        v = QTableWidgetItem(r.validated[:19] if r.validated else "")
        v.setFlags(v.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.roots.setItem(i, 2, v)

    def config(self) -> GPhotosConfig:
        cfg = self._cfg
        roots = []
        for i in range(self.roots.rowCount()):
            path_item = self.roots.item(i, 0)
            combo = self.roots.cellWidget(i, 1)
            val = self.roots.item(i, 2)
            if path_item is None or not isinstance(combo, QComboBox):
                continue
            roots.append(LocalRoot(path_item.text(), RootRole(combo.currentData()),
                                   val.text() if val is not None else ""))
        policy = next((p for p, r in self.policy_radios.items() if r.isChecked()),
                      BackupPolicy.RECOMMENDED)
        return cfg.copy(
            local_roots=roots,
            excluded_dirs=[self.excl.item(i).text() for i in range(self.excl.count())],
            excluded_extensions=[e for e in self.exts.text().replace(";", ",").split(",")
                                 if e.strip()],
            min_date=self.min_date.text().strip(), max_date=self.max_date.text().strip(),
            backup_policy=policy, custom_copies=self.copies.value(),
            direct_workers=self.tabs_spin.value(), direct_interval_s=self.pause_spin.value(),
            direct_quick_crawl=self.quick_check.isChecked(),
            daily_cap=self.cap_spin.value(), interval_s=self.trash_pause_spin.value(),
            similar_cleanup=self.similar_check.isChecked(),
            similar_min_score=self.similar_spin.value() / 100,
            hash_workers_ssd=self.ssd_spin.value(), hash_workers_hdd=self.hdd_spin.value())

    def _emit(self) -> None:
        if not self._loading:
            self._cfg = self.config()
            self.changed.emit()

    # -------------------------------------------------------------- actions
    def _add_root(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr("Dossier ou lecteur local"))
        if d:
            self._append_root(LocalRoot(d, RootRole.PERMANENT))
            self._emit()

    def _remove_root(self) -> None:
        rows = sorted({i.row() for i in self.roots.selectedIndexes()}, reverse=True)
        for r in rows:
            self.roots.removeRow(r)
        self._emit()

    def _promote(self) -> None:
        rows = sorted({i.row() for i in self.roots.selectedIndexes()})
        if not rows:
            return
        answer = QMessageBox.question(
            self, tr("Promouvoir en bibliothèque permanente"),
            tr("Ce dossier comptera désormais comme une sauvegarde permanente. Confirmez qu'il "
               "s'agit bien d'un emplacement définitif, que vous conservez et sauvegardez."))
        if answer != QMessageBox.StandardButton.Yes:
            return
        stamp = datetime.now().astimezone().isoformat(timespec="seconds")
        for r in rows:
            combo = self.roots.cellWidget(r, 1)
            if isinstance(combo, QComboBox):
                combo.setCurrentIndex(combo.findData(str(RootRole.PERMANENT)))
            self.roots.setItem(r, 2, QTableWidgetItem(stamp))
        self._emit()

    def _add_excl(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr("Sous-dossier à exclure"))
        if d:
            self.excl.addItem(d)
            self._emit()

    def _rm_excl(self) -> None:
        for it in self.excl.selectedItems():
            self.excl.takeItem(self.excl.row(it))
        self._emit()

    def _account_selected(self, row: int) -> None:
        self.takeouts.clear()
        acc = self._cfg.accounts[row] if 0 <= row < len(self._cfg.accounts) else None
        self.login_btn.setEnabled(acc is not None)
        self.test_btn.setEnabled(acc is not None)
        if acc is None:
            self.mode.setText(tr("Ajoutez un compte Google."))
            return
        self.takeouts.addItems(acc.takeout_sources)
        self.partner.blockSignals(True)
        self.partner.clear()
        self.partner.addItem(tr("(aucun partage)"), "")
        for other in self._cfg.accounts:
            if other is not acc:
                self.partner.addItem(other.email, other.email)
        current = acc.sees_photos_of[0] if acc.sees_photos_of else ""
        self.partner.setCurrentIndex(max(0, self.partner.findData(current)))
        self.partner.blockSignals(False)
        if acc.direct:
            self.mode.setText(tr(
                "Mode direct : la bibliothèque Google Photos de ce compte sera lue dans son "
                "navigateur, sans export Takeout. Ouvrez le navigateur de connexion, "
                "connectez-vous et laissez la fenêtre ouverte pendant l'analyse."))
        else:
            self.mode.setText(tr(
                "Mode Takeout : l'inventaire vient des exports ci-dessous. Retirez-les tous "
                "pour passer en mode direct."))
        item = self.accounts.item(row)
        if item is not None:
            item.setToolTip(tr("Mode direct") if acc.direct else tr("Mode Takeout"))

    def _partner_changed(self) -> None:
        acc = self._current_account()
        if acc is None:
            return
        email = str(self.partner.currentData() or "")
        acc.sees_photos_of = [email] if email else []
        self._emit()

    def _test(self) -> None:
        acc = self._current_account()
        if acc is not None:
            self.test_requested.emit(acc.email)

    def _login(self) -> None:
        acc = self._current_account()
        if acc is not None:
            self.login_requested.emit(acc.email)

    def _add_account(self) -> None:
        email, ok = QInputDialog.getText(self, tr("Compte Google"),
                                         tr("Adresse du compte Google (aucun mot de passe "
                                            "n'est demandé ni conservé) :"))
        email = email.strip()
        if ok and email:
            if "@" not in email or self._cfg.account(email) is not None:
                QMessageBox.warning(self, tr("Compte Google"),
                                    tr("Adresse invalide ou déjà présente."))
                return
            self._cfg.accounts.append(AccountConfig(email))
            self.accounts.addItem(email)
            self.accounts.setCurrentRow(self.accounts.count() - 1)
            self._emit()

    def _rm_account(self) -> None:
        row = self.accounts.currentRow()
        if 0 <= row < len(self._cfg.accounts):
            gone = self._cfg.accounts[row].email.casefold()
            del self._cfg.accounts[row]
            for other in self._cfg.accounts:
                other.sees_photos_of = [x for x in other.sees_photos_of if x.casefold() != gone]
            self.accounts.takeItem(row)
            self._emit()

    def _current_account(self) -> AccountConfig | None:
        row = self.accounts.currentRow()
        return self._cfg.accounts[row] if 0 <= row < len(self._cfg.accounts) else None

    def _add_zips(self) -> None:
        acc = self._current_account()
        if acc is None:
            return
        files, _ = QFileDialog.getOpenFileNames(self, tr("Archives Google Takeout"), "",
                                                "ZIP (*.zip)")
        for f in files:
            if f not in acc.takeout_sources:
                acc.takeout_sources.append(f)
        self._account_selected(self.accounts.currentRow())
        self._emit()

    def _add_takeout_dir(self) -> None:
        acc = self._current_account()
        if acc is None:
            return
        d = QFileDialog.getExistingDirectory(self, tr("Dossier Takeout extrait"))
        if d and d not in acc.takeout_sources:
            acc.takeout_sources.append(d)
            self._account_selected(self.accounts.currentRow())
            self._emit()

    def _rm_takeout(self) -> None:
        acc = self._current_account()
        if acc is None:
            return
        for it in self.takeouts.selectedItems():
            if it.text() in acc.takeout_sources:
                acc.takeout_sources.remove(it.text())
        self._account_selected(self.accounts.currentRow())
        self._emit()

    def _attest(self) -> None:
        server, ok = QInputDialog.getText(
            self, tr("Partage réseau indépendant"),
            tr("Nom du serveur (par exemple NAS pour \\\\NAS\\photos). Vous attestez que ce "
               "partage n'est pas hébergé sur ce poste ; l'attestation est tracée."))
        server = server.strip().strip("\\").split("\\")[0].casefold()
        if ok and server:
            dev = f"net:\\\\{server}"
            if dev not in self._cfg.attested_independent:
                self._cfg.attested_independent.append(dev)
            self.attest_requested.emit(dev)
            self.attested.setText(tr("Partages attestés : ") +
                                  ", ".join(self._cfg.attested_independent))
            self._emit()
