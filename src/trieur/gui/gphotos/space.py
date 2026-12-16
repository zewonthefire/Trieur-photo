"""« Google Photos cleanup » workspace: five tabs, its own task runner and status strip."""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from trieur import i18n
from trieur.core.api import Engine
from trieur.core.config import Config
from trieur.core.events import LogEvent, PhaseEvent, ProgressEvent
from trieur.gphotos.api import GPhotosEngine, ResultQuery
from trieur.gphotos.config import GPhotosConfig
from trieur.gui.common import human_duration, human_int, human_size, open_path, tr
from trieur.gui.gphotos.cleanup import CleanupPage
from trieur.gui.gphotos.dashboard import DashboardPage
from trieur.gui.gphotos.results import ResultsPage
from trieur.gui.gphotos.review import ReviewPage
from trieur.gui.gphotos.sources import SourcesPage
from trieur.gui.worker import Task, TaskRunner

APP = "Trieur Photo"


class GPhotosSpace(QWidget):
    def __init__(self, engine: Engine, sort_config: Callable[[], Config],
                 gpe: GPhotosEngine | None = None,
                 other_busy: Callable[[], bool] = lambda: False) -> None:
        super().__init__()
        self.other_busy = other_busy
        self.gpe = gpe or GPhotosEngine(engine)
        self.sort_config = sort_config
        self.runner = TaskRunner(self)
        self.cfg = self.gpe.load_config()
        self._on_success: Callable[[Any], None] | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        self.sources = SourcesPage()
        self.dashboard = DashboardPage()
        self.results = ResultsPage(self.gpe)
        self.review = ReviewPage(self.gpe)
        self.cleanup = CleanupPage(self.gpe)
        self.tabs.addTab(self.sources, tr("1. Sources"))
        self.tabs.addTab(self.dashboard, tr("2. Tableau de bord"))
        self.tabs.addTab(self.results, tr("3. Résultats"))
        self.tabs.addTab(self.review, tr("4. Revue manuelle"))
        self.tabs.addTab(self.cleanup, tr("5. Nettoyage"))
        lay.addWidget(self.tabs, 1)
        strip = QHBoxLayout()
        status = QVBoxLayout()
        status.setSpacing(1)
        self.phase_label = QLabel(tr("Prêt."))
        self.phase_label.setStyleSheet("font-weight: bold")
        self.web_label = QLabel(tr("🌐 Google Photos (navigateur) en cours"))
        self.web_label.setStyleSheet("color: #1a73e8; font-weight: bold")
        self.web_label.hide()
        top = QHBoxLayout()
        top.addWidget(self.phase_label, 1)
        top.addWidget(self.web_label)
        status.addLayout(top)
        self.detail_label = QLabel("")  # counts, rates, time left
        self.current_label = QLabel("")  # file, folder or item being processed
        self.current_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.current_label.setMinimumWidth(100)
        for lbl in (self.detail_label, self.current_label):
            lbl.setStyleSheet("color: palette(dark)")
            status.addWidget(lbl)
        self._current_full = ""
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(320)
        self.progress.hide()
        self.pause_btn = QPushButton(tr("Pause"))
        self.pause_btn.setCheckable(True)
        self.cancel_btn = QPushButton(tr("Annuler"))
        for w in (self.pause_btn, self.cancel_btn):
            w.hide()
        strip.addLayout(status, 1)
        strip.addWidget(self.progress)
        strip.addWidget(self.pause_btn)
        strip.addWidget(self.cancel_btn)
        lay.addLayout(strip)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(500)
        self._save_timer.timeout.connect(self._save)
        self.sources.changed.connect(self._sources_changed)
        self.sources.attest_requested.connect(self.gpe.attest_share)
        self.sources.login_requested.connect(self._open_login)
        self.sources.test_requested.connect(self.test_connection)
        self.dashboard.analyze_requested.connect(self.start_analysis)
        self.dashboard.category_requested.connect(self._show_category)
        self.dashboard.open_report_requested.connect(self._open_reports)
        self.dashboard.account_changed.connect(self._refresh_dashboard)
        self.results.review_requested.connect(self._review_item)
        self.results.recover_requested.connect(self.start_recovery)
        self.results.export_requested.connect(self._export_results)
        self.review.decided.connect(self._refresh_views)
        self.review.recover_requested.connect(self.start_recovery)
        self.cleanup.dry_run_requested.connect(self.start_dry_run)
        self.cleanup.cleanup_requested.connect(self.start_cleanup)
        self.cleanup.pause_requested.connect(self.runner.pause)
        self.cleanup.resume_requested.connect(self.runner.resume)
        self.cleanup.cancel_requested.connect(self._cancel)
        self.cleanup.audit_requested.connect(self._export_audit)
        self.pause_btn.toggled.connect(lambda on: self.runner.pause() if on
                                       else self.runner.resume())
        self.cancel_btn.clicked.connect(self._cancel)
        self.runner.busy_changed.connect(self._busy_changed)

        crashed = self.gpe.startup()
        self.sources.set_config(self.cfg)
        self.cleanup.set_config(self.cfg)
        self._refresh_views()
        if crashed:
            self.cleanup.add_log(tr("Campagne interrompue détectée : elle sera vérifiée au "
                                    "prochain démarrage du nettoyage."))

    # -------------------------------------------------------------- config
    def _sources_changed(self) -> None:
        self.cfg = self.sources.config()
        self._save_timer.start()

    def _save(self) -> None:
        with contextlib.suppress(OSError):
            self.gpe.save_config(self.cfg)
        self.cleanup.set_config(self.cfg)
        self._update_accounts()

    def flush(self) -> None:
        if self._save_timer.isActive():
            self._save_timer.stop()
            self._save()

    def _accounts(self) -> list[tuple[int, str]]:
        return [(self.gpe.account_id(a.email, a.label), a.email) for a in self.cfg.accounts]

    def _update_accounts(self) -> None:
        accs = self._accounts()
        self.dashboard.set_accounts(accs)
        self.results.set_accounts(accs)

    def _refresh_dashboard(self, account_id: int = 0) -> None:
        self.dashboard.show_data(self.gpe.dashboard(account_id or None))

    def _refresh_views(self) -> None:
        self._update_accounts()
        self._refresh_dashboard(int(self.dashboard.account.currentData() or 0))
        self.results.apply()
        self.cleanup.refresh()

    # -------------------------------------------------------------- tasks
    def _run(self, name: str, fn: Callable[[Any, Any], Any],
             on_success: Callable[[Any], None]) -> Task | None:
        if self.runner.busy or self.other_busy():
            QMessageBox.information(self, APP, tr("Une opération est déjà en cours."))
            return None
        self.flush()
        task = Task(fn, name)
        task.progress.connect(self._on_progress)
        task.phase.connect(self._on_phase)
        task.log.connect(self._on_log)
        # Bound methods of this widget, never lambdas: Qt then calls them in the GUI
        # thread (queued), not in the worker thread that emits the signal.
        self._on_success = on_success
        task.succeeded.connect(self._task_succeeded)
        task.failed.connect(self._on_failed)
        task.cancelled.connect(self._task_cancelled)
        self.runner.start(task)
        return task

    def _task_succeeded(self, result: object) -> None:
        callback, self._on_success = self._on_success, None
        if callback is not None:
            callback(result)

    def _task_cancelled(self) -> None:
        self._on_success = None
        self._finish(tr("Opération annulée."))

    def _busy_changed(self, busy: bool) -> None:
        self.progress.setVisible(busy)
        self.pause_btn.setVisible(busy)
        self.cancel_btn.setVisible(busy)
        if not busy:
            self.pause_btn.setChecked(False)
        self.sources.setEnabled(not busy)
        self.dashboard.analyze_btn.setEnabled(not busy)
        self.cleanup.set_busy(busy)

    def _on_progress(self, e: ProgressEvent) -> None:
        if e.total:
            self.progress.setRange(0, int(e.total))
            self.progress.setValue(min(int(e.done), int(e.total)))
        else:
            self.progress.setRange(0, 0)
        parts = []
        if e.total:
            parts.append(tr("{} sur {}").format(human_int(e.done), human_int(e.total)))
        elif e.done:
            parts.append(human_int(e.done))
        if e.bytes_total:
            parts.append(f"{human_size(e.bytes_done)} / {human_size(e.bytes_total)}")
        if e.files_per_s >= 0.05:
            rate = f"{e.files_per_s:.1f}"
            parts.append(tr("{} élément(s)/s").format(
                rate if i18n.language() == "en" else rate.replace(".", ",")))
        if e.bytes_per_s > 0:
            parts.append(f"{human_size(e.bytes_per_s)}/s")
        if e.eta_s is not None and e.total:
            parts.append(tr("reste environ {}").format(human_duration(e.eta_s)))
        self.detail_label.setText(" · ".join(parts))
        if e.current:
            self._set_current(tr(e.current))

    def _set_current(self, text: str) -> None:
        self._current_full = text
        self.web_label.setVisible("(web)" in text or "Google Photos" in text
                                  or "(browser)" in text)
        fm = QFontMetrics(self.current_label.font())
        width = max(200, self.current_label.width() - 4)
        self.current_label.setText(fm.elidedText(text, Qt.TextElideMode.ElideMiddle, width))
        self.current_label.setToolTip(text)

    def _on_phase(self, e: PhaseEvent) -> None:
        self.phase_label.setText(tr(e.message) if e.message else str(e.phase.value))
        self.detail_label.setText("")
        self.current_label.setText("")
        self.web_label.setVisible("Google Photos" in e.message or "navigateur" in e.message)

    def _on_log(self, e: LogEvent) -> None:
        self.cleanup.add_log(f"{datetime.now():%H:%M:%S} {tr(e.message)}")

    def _on_failed(self, message: str) -> None:
        self._finish(tr("Échec : ") + tr(message))
        QMessageBox.warning(self, APP, tr(message))

    def _finish(self, text: str) -> None:
        self.phase_label.setText(text)
        self.detail_label.setText("")
        self.current_label.setText("")
        self.web_label.hide()
        self.cleanup.add_log(f"{datetime.now():%H:%M:%S} {text}")
        self._refresh_views()

    def _cancel(self) -> None:
        if self.runner.busy:
            self.runner.cancel()
            self.phase_label.setText(tr("Arrêt en cours (l'élément en cours se termine)…"))

    def _check(self) -> bool:
        errors, warnings = self.gpe.validate(self.cfg)
        if errors:
            QMessageBox.warning(self, APP, "\n".join(tr(e) for e in errors))
            return False
        for w in warnings:
            self.cleanup.add_log(tr(w))
        return True

    def start_analysis(self) -> None:
        if not self._check():
            return
        cfg = self.cfg

        def done(res: Any) -> None:
            for email, d in res.direct.items():
                c = d.counters
                self.cleanup.add_log(tr("{} : {} élément(s) dans Google Photos, {} original(aux) "
                                        "téléchargé(s) et vérifié(s), {} déjà connu(s).")
                                     .format(email, c.get("grid_items", 0)
                                             + c.get("quick_known", 0),
                                             c.get("downloaded", 0),
                                             c.get("carried_files", 0)))
                for m in d.messages:
                    self.cleanup.add_log(f"{email} : {tr(m)}")
            for email, err in res.import_errors.items():
                self.cleanup.add_log(f"{email} : {tr(err)}")
            self._finish(tr("Analyse terminée : {} simulation(s) produite(s).")
                         .format(len(res.dry_runs)))
            self.tabs.setCurrentWidget(self.dashboard)
            if res.import_errors:
                QMessageBox.warning(self, APP, "\n\n".join(
                    f"{email} : {tr(err)}" for email, err in res.import_errors.items()))

        self._run("gp-analyze", lambda t, s: self.gpe.analyze(cfg, t, s), done)

    def start_dry_run(self) -> None:
        if not self._check():
            return
        cfg = self.cfg
        self._run("gp-dryrun", lambda t, s: self.gpe.dry_run(cfg, t, s),
                  lambda res: self._finish(tr("Simulation refaite pour {} compte(s).")
                                           .format(len(res))))

    def start_cleanup(self, dryrun_ids: list[int]) -> None:
        cfg = self.cfg
        factory = self.gpe.playwright_driver_factory(cfg)

        def done(res: dict[int, Any]) -> None:
            for line in self.cleanup.describe(res):
                self.cleanup.add_log(line)
            self._finish(tr("Nettoyage terminé. Vérifiez la corbeille Google Photos."))

        self._run("gp-cleanup", lambda t, s: self.gpe.run_cleanup(cfg, dryrun_ids, factory, t, s),
                  done)

    def start_recovery(self, item_ids: list[int]) -> None:
        if not item_ids:
            QMessageBox.information(self, APP, tr("Sélectionnez des éléments absents de la "
                                                  "bibliothèque locale (niveau 5)."))
            return
        sort_cfg = self.sort_config()
        dest = sort_cfg.destination
        if not dest:
            QMessageBox.warning(self, APP, tr("Choisissez d'abord une destination dans l'espace "
                                              "Tri des photos."))
            return
        answer = QMessageBox.question(
            self, APP, tr("Copier {} élément(s) depuis les exports Takeout vers {} en les "
                          "triant comme d'habitude ? Rien n'est supprimé.").format(
                len(item_ids), dest))
        if answer != QMessageBox.StandardButton.Yes:
            return

        def done(res: Any) -> None:
            for m in res.messages:
                self.cleanup.add_log(tr(m))
            self._finish(tr("Import terminé : {} copié(s), {} déjà présent(s), {} échec(s).")
                         .format(res.copied, res.already_present, res.failed))

        self._run("gp-recover", lambda t, s: self.gpe.recover_missing(item_ids, sort_cfg, dest,
                                                                       t, s), done)

    # -------------------------------------------------------------- misc
    def _review_item(self, item_id: int) -> None:
        self.review.show_item(item_id)
        self.tabs.setCurrentWidget(self.review)

    def _show_category(self, key: str) -> None:
        self.results.show_category(key)
        self.tabs.setCurrentWidget(self.results)

    def test_connection(self, email: str) -> None:
        cfg = self.sources.config()

        def done(lines: Any) -> None:
            ok = all(passed for passed, _c, _d in lines)
            text = "\n".join(f"{'✔' if passed else '✘'} {tr(check)} : {tr(detail)}"
                             for passed, check, detail in lines)
            for line in text.splitlines():
                self.cleanup.add_log(f"{datetime.now():%H:%M:%S} {email} {line}")
            self._finish(tr("Test de connexion réussi pour {}") .format(email) if ok
                         else tr("Test de connexion en échec pour {}").format(email))
            box = QMessageBox.information if ok else QMessageBox.warning
            box(self, tr("Test de connexion"), f"{email}\n\n{text}" + ("" if ok else "\n\n" + tr(
                "Vérifiez que le navigateur de connexion est ouvert, que vous y êtes connecté à "
                "ce compte et que la page Google Photos est affichée, puis recommencez.")))

        self._run("gp-test", lambda _t, _s: self.gpe.test_connection(cfg, email), done)

    def _open_login(self, email: str) -> None:
        try:
            self.gpe.open_login_browser(self.sources.config(), email)
        except Exception as exc:  # noqa: BLE001 - shown to the user
            QMessageBox.warning(self, tr("Navigateur"), tr(str(exc)))
            return
        self.cleanup.add_log(tr("Navigateur ouvert pour {} : connectez-vous vous-même, puis "
                                "laissez la fenêtre ouverte.").format(email))

    def _open_reports(self, account_id: int) -> None:
        if account_id:
            email = next((e for i, e in self._accounts() if i == account_id), "")
            path = self.gpe.report_dir_for(email) if email else self.gpe.reports_root
        else:
            path = self.gpe.reports_root
        for candidate in (path, self.gpe.reports_root):
            if candidate.is_dir():
                open_path(str(candidate))
                return
        QMessageBox.information(self, APP, tr("Aucune analyse pour l'instant."))

    def _export_results(self, q: ResultQuery) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("Exporter"), "resultats.csv", "CSV (*.csv)")
        if path:
            n = self.gpe.export_results(q, Path(path))
            self.cleanup.add_log(tr("{} ligne(s) exportée(s) vers {}").format(n, path))

    def _export_audit(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("Journal d'audit"), "audit.csv",
                                              "CSV (*.csv)")
        if path:
            n = self.gpe.export_audit(Path(path))
            self.cleanup.add_log(tr("{} ligne(s) exportée(s) vers {}").format(n, path))

    def config(self) -> GPhotosConfig:
        return self.cfg
