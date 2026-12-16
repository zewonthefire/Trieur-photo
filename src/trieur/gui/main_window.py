"""Main window: Configure → Preview → Execute, plus History. Dry Run at every start."""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from trieur import APP_NAME, __version__, i18n
from trieur.core.api import Engine, ExecutionRefused
from trieur.core.config import Config, data_dir
from trieur.core.events import Event, LogEvent, PhaseEvent, ProgressEvent
from trieur.core.models import Mode, RunState, Stats
from trieur.gui.common import free_space, human_duration, human_int, open_path, tr
from trieur.gui.config_page import ConfigPage
from trieur.gui.execute_page import ConfirmDialog, ExecutePage
from trieur.gui.history_page import HistoryPage
from trieur.gui.preview_page import PreviewPage
from trieur.gui.worker import Task, TaskRunner

PHASE_LABELS = {
    "scan": "Analyse des dossiers", "metadata": "Lecture des métadonnées (ExifTool)",
    "dates": "Détermination des dates", "hash": "Recherche des doublons (SHA-256)",
    "plan": "Calcul du plan", "execute": "Exécution", "undo": "Annulation",
    "report": "Rapports", "done": "Terminé",
}
POLICY_LABELS = {"skip_identical": "ignorés", "keep_all": "tous conservés",
                 "separate_folder": "placés dans _Duplicates"}


class MainWindow(QMainWindow):
    def __init__(self, engine: Engine, config_path: Path | None = None,
                 ask_unfinished: bool = True) -> None:
        super().__init__()
        self.engine = engine
        self.config_path = config_path or (data_dir() / "config.json")
        self.runner = TaskRunner(self)
        self.restart_requested = False
        self._cleanup_ctx: tuple[Config, bool] = (Config(), False)
        self._cleanup_dirs: list[Any] = []
        self.preview_run: str | None = None
        self.preview_stats: Stats | None = None
        self.preview_fingerprint = ""
        self.mode = Mode.DRY_RUN
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1320, 860)

        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)

        # Workspace selector: photo sorting, or Google Photos safe cleanup.
        head = QHBoxLayout()
        head.addWidget(QLabel(f"<b>{tr('Espace :')}</b>"))
        self.space_combo = QComboBox()
        self.space_combo.addItem(tr("Tri des photos"), "sort")
        self.space_combo.addItem(tr("Nettoyage Google Photos"), "gphotos")
        self.space_combo.currentIndexChanged.connect(self._change_space)
        head.addWidget(self.space_combo)
        head.addStretch(1)
        outer.addLayout(head)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        self.sort_space = QWidget()
        lay = QVBoxLayout(self.sort_space)
        lay.setContentsMargins(0, 0, 0, 0)
        self.stack.addWidget(self.sort_space)
        self.gphotos_space: Any = None

        # Mode selector, always visible, always Dry Run at start-up.
        top = QHBoxLayout()
        top.addWidget(QLabel(f"<b>{tr('Mode :')}</b>"))
        self.mode_group = QButtonGroup(self)
        self.mode_radios = {
            Mode.DRY_RUN: QRadioButton(tr("Dry Run (aperçu, aucun fichier modifié)")),
            Mode.COPY: QRadioButton(tr("Copier")),
            Mode.MOVE: QRadioButton(tr("Déplacer")),
        }
        for m, r in self.mode_radios.items():
            self.mode_group.addButton(r)
            top.addWidget(r)
            r.toggled.connect(lambda on, m=m: self._set_mode(m) if on else None)
        top.addStretch(1)
        self.plan_label = QLabel()
        top.addWidget(self.plan_label)
        top.addSpacing(16)
        self.lang_combo = QComboBox()
        for code, name in i18n.LANGUAGES.items():
            self.lang_combo.addItem(name, code)
        self.lang_combo.setCurrentIndex(max(0, self.lang_combo.findData(i18n.language())))
        self.lang_combo.setToolTip("Langue de l'interface / Interface language")
        self.lang_combo.currentIndexChanged.connect(self._change_language)
        head.addWidget(QLabel("🌐"))
        head.addWidget(self.lang_combo)
        lay.addLayout(top)

        self.tabs = QTabWidget()
        self.config_page = ConfigPage()
        self.preview_page = PreviewPage(engine)
        self.execute_page = ExecutePage()
        self.history_page = HistoryPage(engine)
        self.tabs.addTab(self.config_page, tr("1. Configurer"))
        self.tabs.addTab(self.preview_page, tr("2. Aperçu"))
        self.tabs.addTab(self.execute_page, tr("3. Exécuter"))
        self.tabs.addTab(self.history_page, tr("Historique"))
        lay.addWidget(self.tabs, 1)

        # Status / progress strip for previews and plan edits.
        strip = QHBoxLayout()
        self.phase_label = QLabel(tr("Prêt."))
        self._phase_text = tr("Prêt.")
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(320)
        self.progress.hide()
        self.speed_label = QLabel()
        self.pause_btn = QPushButton(tr("Pause"))
        self.cancel_btn = QPushButton(tr("Annuler"))
        self.pause_btn.setCheckable(True)
        for w in (self.pause_btn, self.cancel_btn):
            w.hide()
        strip.addWidget(self.phase_label, 1)
        strip.addWidget(self.speed_label)
        strip.addWidget(self.progress)
        strip.addWidget(self.pause_btn)
        strip.addWidget(self.cancel_btn)
        lay.addLayout(strip)

        # Wiring
        self.config_page.changed.connect(self._config_changed)
        self.config_page.preview_requested.connect(self.start_preview)
        self.preview_page.exclude_requested.connect(self._exclude)
        self.preview_page.date_requested.connect(self._set_date)
        self.preview_page.reports_requested.connect(self._export_reports)
        self.execute_page.start_requested.connect(self.start_execution)
        self.execute_page.pause_requested.connect(self.runner.pause)
        self.execute_page.resume_requested.connect(self.runner.resume)
        self.execute_page.cancel_requested.connect(self._cancel)
        self.execute_page.cleanup_requested.connect(lambda: self.offer_cleanup(auto=False))
        self.history_page.undo_requested.connect(self.start_undo)
        self.history_page.resume_requested.connect(self.start_resume)
        self.history_page.close_requested.connect(self._close_run)
        self.history_page.open_preview.connect(self._show_preview)
        self.pause_btn.toggled.connect(self._toggle_pause)
        self.cancel_btn.clicked.connect(self._cancel)
        self.runner.busy_changed.connect(self._busy_changed)

        self.config_page.set_config(Config.load(self.config_path))
        self.mode_radios[Mode.DRY_RUN].setChecked(True)
        self.history_page.refresh()
        self._update_state()
        if ask_unfinished:
            from PySide6.QtCore import QTimer

            QTimer.singleShot(300, self.check_unfinished)

    # ------------------------------------------------------------------ state machine
    def config(self) -> Config:
        return self.config_page.config()

    def plan_valid(self) -> bool:
        return bool(self.preview_run) and self.preview_fingerprint == self.config().fingerprint()

    def _set_mode(self, mode: Mode) -> None:
        self.mode = mode
        self._update_state()
        if mode != Mode.DRY_RUN and self.plan_valid():
            self.tabs.setCurrentWidget(self.execute_page)

    def _config_changed(self) -> None:
        self.config().save(self.config_path)
        self._update_state()

    def _update_state(self) -> None:
        valid = self.plan_valid()
        if self.preview_run is None:
            self.plan_label.setText(tr("Aucun aperçu"))
        elif valid:
            self.plan_label.setText("✔ " + tr("Aperçu à jour"))
        else:
            self.plan_label.setText("⚠ " + tr("Nouvel aperçu requis"))
        self.preview_page.set_outdated(self.preview_run is not None and not valid)
        busy = self.runner.busy
        if self.mode == Mode.DRY_RUN:
            reason = tr("Choisissez le mode Copier ou Déplacer en haut de la fenêtre.")
        elif self.preview_run is None:
            reason = tr("Lancez d'abord un aperçu (étape 1).")
        elif not valid:
            reason = tr("La configuration a changé : relancez l'aperçu avant d'exécuter.")
        elif busy:
            reason = tr("Une opération est en cours.")
        else:
            reason = ""
        ready = (not busy and valid and self.mode in (Mode.COPY, Mode.MOVE)
                 and self.preview_stats is not None and self.preview_stats.to_transfer > 0)
        if ready is False and not reason and self.preview_stats is not None \
                and self.preview_stats.to_transfer == 0:
            reason = tr("Rien à transférer dans ce plan.")
        self.execute_page.set_ready(ready, self.mode, reason, self.preview_stats if valid
                                    else None, self.config().destination)
        self.config_page.preview_btn.setEnabled(not busy and not self.config_page.validation()[0])

    def _busy_changed(self, busy: bool) -> None:
        self.preview_page.set_busy(busy)
        self.history_page.set_busy(busy)
        for r in self.mode_radios.values():
            r.setEnabled(not busy)
        self.config_page.setEnabled(not busy)
        if not busy:
            self.progress.hide()
            self.pause_btn.hide()
            self.cancel_btn.hide()
            self.pause_btn.setChecked(False)
            self.speed_label.clear()
        self._update_state()

    # ------------------------------------------------------------------ task plumbing
    def _run(self, name: str, fn: Callable[[Any, Any], Any],
             on_ok: Callable[[Any], None], show_strip: bool = True) -> Task | None:
        if self._busy():
            QMessageBox.information(self, APP_NAME, tr("Une opération est déjà en cours."))
            return None
        task = Task(fn, name)
        task.progress.connect(self._on_progress)
        task.phase.connect(self._on_phase)
        task.log.connect(self._on_log)
        task.succeeded.connect(on_ok)
        task.failed.connect(self._on_failed)
        task.cancelled.connect(self._on_cancelled)
        if show_strip:
            self.progress.show()
            self.progress.setRange(0, 0)
            self.pause_btn.show()
            self.cancel_btn.show()
        self.runner.start(task)
        return task

    def _on_progress(self, e: ProgressEvent) -> None:
        if e.total:
            self.progress.setRange(0, e.total)
            self.progress.setValue(min(e.done, e.total))
        else:
            self.progress.setRange(0, 0)
        eta = f" · {tr('reste')} {human_duration(e.eta_s)}" if e.eta_s is not None else ""
        self.speed_label.setText(f"{human_int(e.done)}"
                                 f"{'/' + human_int(e.total) if e.total else ''} · "
                                 f"{e.files_per_s:.0f} {tr('fichiers/s')}{eta}")
        if e.phase.value in ("execute", "undo"):
            self.execute_page.on_progress(e)

    def _on_phase(self, e: PhaseEvent) -> None:
        self._phase_text = tr(PHASE_LABELS.get(e.phase.value, e.message))
        paused = self.pause_btn.isVisible() and self.pause_btn.isChecked()
        self.phase_label.setText(tr("En pause") + " · " + self._phase_text if paused
                                 else self._phase_text)

    def _on_log(self, e: LogEvent) -> None:
        if e.level in ("warning", "error"):
            self.statusBar().showMessage(f"{tr(e.message)} {e.path}", 8000)

    def _on_failed(self, message: str) -> None:
        self.phase_label.setText(tr("Échec de l'opération."))
        message = tr(message)
        self.execute_page.finish(tr("Échec : ") + message, "")
        QMessageBox.critical(self, APP_NAME, tr("L'opération a échoué :\n\n") + message
                             + tr("\n\nAucun fichier source n'a été modifié sans vérification."))
        self.history_page.refresh()

    def _on_cancelled(self) -> None:
        self.phase_label.setText(tr("Opération annulée."))
        self.history_page.refresh()

    def _toggle_pause(self, paused: bool) -> None:
        if paused:
            self.runner.pause()
            self.pause_btn.setText(tr("Reprendre"))
            self.phase_label.setText(tr("En pause (les fichiers en cours se terminent)"))
        else:
            self.runner.resume()
            self.pause_btn.setText(tr("Pause"))
            self.phase_label.setText(self._phase_text)

    def _cancel(self) -> None:
        if self.runner.busy:
            self.runner.cancel()
            self.phase_label.setText(tr("Annulation en cours…"))

    # ------------------------------------------------------------------ preview
    def start_preview(self) -> None:
        cfg = self.config()
        errors, _ = self.config_page.validation()
        if errors:
            QMessageBox.warning(self, APP_NAME, "\n".join(tr(e) for e in errors))
            return
        cfg.save(self.config_path)

        def work(token: Any, sink: Callable[[Event], None]) -> tuple[str, Stats, str]:
            run_id, stats = self.engine.preview(cfg, token, sink)
            return run_id, stats, cfg.fingerprint()

        self._run("preview", work, self._preview_done)

    def _preview_done(self, result: tuple[str, Stats, str]) -> None:
        run_id, stats, fp = result
        self.preview_run, self.preview_stats, self.preview_fingerprint = run_id, stats, fp
        self.preview_page.set_run(run_id, stats)
        self.phase_label.setText(tr("Aperçu terminé : ") + human_int(stats.total_files)
                                 + tr(" fichiers analysés, aucun fichier modifié."))
        self.tabs.setCurrentWidget(self.preview_page)
        self.history_page.refresh()
        self._update_state()

    def _show_preview(self, run_id: str) -> None:
        run = self.engine.run(run_id)
        if run is None:
            return
        self.preview_run = run_id
        self.preview_stats = self.engine.stats(run_id)
        self.preview_fingerprint = run.fingerprint
        self.preview_page.set_run(run_id, self.preview_stats)
        self.tabs.setCurrentWidget(self.preview_page)
        self._update_state()

    def _exclude(self, ids: list[int], excluded: bool) -> None:
        run = self.preview_run
        if run is None:
            return
        self._run("exclude", lambda _t, _s: self.engine.set_excluded(run, ids, excluded),
                  self._plan_edited)

    def _set_date(self, ids: list[int], when: Any) -> None:
        run = self.preview_run
        if run is None:
            return
        self._run("date", lambda _t, _s: self.engine.set_manual_date(run, ids, when),
                  self._plan_edited)

    def _plan_edited(self, stats: Stats) -> None:
        self.preview_stats = stats
        self.preview_page.refresh(stats)
        self.phase_label.setText(tr("Plan mis à jour."))
        self._update_state()

    def _export_reports(self) -> None:
        if self.preview_run is None:
            return
        out = self.engine.write_reports(self.preview_run)
        open_path(out.get("html") or out["csv"])

    # ------------------------------------------------------------------ execution
    def start_execution(self) -> None:
        if not self.plan_valid() or self.mode not in (Mode.COPY, Mode.MOVE):
            QMessageBox.warning(self, APP_NAME, tr("Un aperçu à jour et le mode Copier ou "
                                                   "Déplacer sont nécessaires."))
            return
        assert self.preview_run is not None and self.preview_stats is not None
        cfg = self.config()
        dlg = ConfirmDialog(self, self.mode, self.preview_stats, cfg.destination,
                            free_space(cfg.destination),
                            tr(POLICY_LABELS.get(cfg.duplicate_policy.value, "")))
        if not dlg.exec():
            return
        if self.mode == Mode.MOVE and not dlg.tick.isChecked():
            return
        preview_run, mode = self.preview_run, self.mode
        self.execute_page.begin()
        self.tabs.setCurrentWidget(self.execute_page)
        task = self._run("execute", lambda t, s: self.engine.execute(preview_run, cfg, mode, t, s),
                         self._execution_done, show_strip=False)
        if task is not None:
            task.item.connect(self.execute_page.on_item)
            task.counters.connect(self.execute_page.on_counters)
            task.cancelled.connect(self._execution_cancelled)  # bound: runs in GUI thread

    def _execution_cancelled(self) -> None:
        self.execute_page.finish(
            tr("Annulé. Les fichiers déjà traités le restent ; rien n'est perdu."), "")

    def _execution_done(self, run_id: str) -> None:
        run = self.engine.run(run_id)
        self.history_page.refresh()
        if run is None:
            return
        import json

        totals = json.loads(run.totals_json or "{}")
        state = {RunState.COMPLETED: tr("Terminé"), RunState.CANCELLED: tr("Annulé"),
                 RunState.INTERRUPTED: tr("Interrompu")}.get(run.state, run.state.value)
        text = (f"<b>{state}</b> — {tr('réussis')} : {totals.get('done', 0)}, "
                f"{tr('ignorés')} : {totals.get('skipped', 0)}, "
                f"{tr('en erreur')} : {totals.get('failed', 0)}, "
                f"{tr('modifiés depuis l’aperçu')} : {totals.get('modified', 0)}")
        self.execute_page.finish(text, run.report_dir)
        self.phase_label.setText(tr("Exécution terminée."))
        if run.mode == Mode.MOVE and run.state == RunState.COMPLETED:
            QTimer.singleShot(0, lambda: self.offer_cleanup(auto=True))
        # The destination changed: the old plan is no longer a faithful preview.
        self.preview_fingerprint = ""
        self._update_state()

    # ------------------------------------------------------------------ empty folders
    def offer_cleanup(self, auto: bool) -> None:
        """Look for folders left empty in the sources, then offer to remove them."""
        if self.runner.busy:
            return
        cfg = self.config()
        self._cleanup_ctx = (cfg, auto)
        # A bound method (not a lambda), so that Qt calls it in the GUI thread.
        self._run("cleanup-scan", lambda t, s: self.engine.find_empty_dirs(cfg, t, s),
                  self._confirm_cleanup)

    def _confirm_cleanup(self, dirs: list[Any]) -> None:
        _cfg, auto = self._cleanup_ctx
        self.phase_label.setText(tr("Prêt."))
        if not dirs:
            if not auto:
                QMessageBox.information(self, APP_NAME, tr("Aucun dossier vide dans les sources."))
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(APP_NAME)
        box.setText(tr("{} dossier(s) vide(s) dans les sources.").format(human_int(len(dirs))))
        box.setInformativeText(tr("Ils ne contiennent aucun fichier, ou seulement des fichiers "
                                  "sans importance (desktop.ini, Thumbs.db…). Les supprimer ?\n"
                                  "Aucune photo, vidéo ou autre fichier n'est supprimé."))
        listing = [d.path + (f"   [{', '.join(d.junk)}]" if d.junk else "") for d in dirs[:2000]]
        if len(dirs) > 2000:
            listing.append(f"… (+{len(dirs) - 2000})")
        box.setDetailedText("\n".join(listing))
        yes = box.addButton(tr("Supprimer les dossiers vides"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(tr("Plus tard"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is not yes:
            return
        self._cleanup_dirs = dirs
        QTimer.singleShot(0, self._start_cleanup)

    def _start_cleanup(self) -> None:
        if self.runner.busy:  # the search task is still finishing
            QTimer.singleShot(50, self._start_cleanup)
            return
        cfg, _ = self._cleanup_ctx
        dirs = self._cleanup_dirs
        self._run("cleanup", lambda t, s: self.engine.remove_empty_dirs(cfg, dirs, t, s),
                  self._cleanup_done)

    def _cleanup_done(self, res: Any) -> None:
        msg = tr("{} dossier(s) vide(s) supprimé(s).").format(human_int(len(res.removed)))
        if res.kept:
            msg += "\n" + tr("{} dossier(s) conservé(s) car ils ont changé entre-temps."
                              ).format(human_int(len(res.kept)))
        self.phase_label.setText(msg.replace("\n", " "))
        box = QMessageBox(QMessageBox.Icon.Information, APP_NAME, msg, parent=self)
        if res.kept:
            box.setDetailedText("\n".join(f"{p} : {tr(why)}" for p, why in res.kept))
        box.exec()

    # ------------------------------------------------------------------ language
    def _change_language(self) -> None:
        lang = self.lang_combo.currentData()
        if lang == i18n.language():
            return
        base = self.config().copy(ui_language=lang)
        self.config_page._base = base
        with contextlib.suppress(OSError):
            base.save(self.config_path)
        msg = ("La langue sera appliquée au prochain démarrage. Redémarrer maintenant ?"
               if lang == "fr" else
               "The language will apply at the next start. Restart now?")
        if self._busy():
            QMessageBox.information(self, APP_NAME, msg.split(". ", maxsplit=1)[0] + ".")
            return
        answer = QMessageBox.question(self, APP_NAME, msg)
        if answer == QMessageBox.StandardButton.Yes:
            self.restart_requested = True
            self.close()

    def start_resume(self, run_id: str) -> None:
        self.execute_page.begin()
        self.tabs.setCurrentWidget(self.execute_page)
        task = self._run("resume", lambda t, s: self.engine.resume(run_id, t, s),
                         self._execution_done, show_strip=False)
        if task is not None:
            task.item.connect(self.execute_page.on_item)
            task.counters.connect(self.execute_page.on_counters)

    def start_undo(self, run_id: str) -> None:
        answer = QMessageBox.question(
            self, APP_NAME, tr("Remettre les fichiers de ce déplacement à leur emplacement "
                               "d'origine ?\n\nAucun fichier ne sera écrasé : un fichier "
                               "modifié ou un emplacement occupé est ignoré et signalé."))
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.execute_page.begin()
        self.tabs.setCurrentWidget(self.execute_page)
        task = self._run("undo", lambda t, s: self.engine.undo(run_id, t, s),
                         self._execution_done, show_strip=False)
        if task is not None:
            task.item.connect(self.execute_page.on_item)
            task.counters.connect(self.execute_page.on_counters)

    def _close_run(self, run_id: str) -> None:
        n = self.engine.close_run(run_id)
        QMessageBox.information(self, APP_NAME, tr("Exécution clôturée. Les fichiers restent "
                                                   "où ils sont. Fichiers temporaires "
                                                   "supprimés : ") + str(n))
        self.history_page.refresh()

    def check_unfinished(self) -> None:
        self.engine.mark_crashed_runs()
        for run in self.engine.unfinished_runs():
            box = QMessageBox(self)
            box.setWindowTitle(APP_NAME)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setText(tr("Une exécution n'est pas allée jusqu'au bout :\n") +
                        f"{run.run_id} ({run.mode.value}, {run.state.value})\n\n" +
                        tr("Voulez-vous la reprendre ou la clôturer ? Clôturer laisse tous "
                           "les fichiers où ils sont."))
            resume = box.addButton(tr("Reprendre"), QMessageBox.ButtonRole.AcceptRole)
            close = box.addButton(tr("Clôturer"), QMessageBox.ButtonRole.DestructiveRole)
            box.addButton(tr("Plus tard"), QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is resume:
                self.start_resume(run.run_id)
                return
            if box.clickedButton() is close:
                self._close_run(run.run_id)
        self.history_page.refresh()

    # ------------------------------------------------------------------ closing
    def _change_space(self) -> None:
        if self.space_combo.currentData() == "gphotos":
            if self.gphotos_space is None:
                try:
                    from trieur.gui.gphotos.space import GPhotosSpace

                    self.gphotos_space = GPhotosSpace(self.engine, self.config,
                                                      other_busy=lambda: self.runner.busy)
                except Exception as exc:
                    import logging

                    logging.getLogger(__name__).exception("Google Photos workspace")
                    QMessageBox.warning(self, APP_NAME, tr("L'espace Google Photos n'a pas pu "
                                                           "s'ouvrir : {}").format(exc))
                    self.space_combo.setCurrentIndex(0)
                    return
                self.stack.addWidget(self.gphotos_space)
            self.stack.setCurrentWidget(self.gphotos_space)
        else:
            self.stack.setCurrentWidget(self.sort_space)

    def _busy(self) -> bool:
        gp = self.gphotos_space
        return self.runner.busy or (gp is not None and gp.runner.busy)

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._busy():
            answer = QMessageBox.question(
                self, APP_NAME, tr("Une opération est en cours. L'arrêter proprement et "
                                   "quitter ?\nLe fichier en cours est terminé ou abandonné "
                                   "sans perte ; la suite pourra être reprise."))
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            for runner in (self.runner, getattr(self.gphotos_space, "runner", None)):
                if runner is not None and runner.busy:
                    runner.cancel()
                    runner.wait(120000)
        if self.gphotos_space is not None:
            self.gphotos_space.flush()
        with contextlib.suppress(OSError):
            self.config().save(self.config_path)
        event.accept()


def run_refused_message(exc: ExecutionRefused) -> str:
    return tr(str(exc))


__all__ = ["MainWindow", "Qt"]
