"""GUI behaviour with pytest-qt (offscreen): steps, guards, models, full journey."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QMessageBox

from tests.datasets.builder import snapshot_tree
from tests.test_executor import no_exiftool, small_tree
from trieur.core.api import Engine
from trieur.core.config import Config
from trieur.core.models import Mode
from trieur.gui import execute_page, main_window
from trieur.gui.main_window import MainWindow
from trieur.gui.models import COLUMNS
from trieur.gui.preview_page import TILES

pytestmark = pytest.mark.gui


@pytest.fixture
def win(qtbot, tmp_path: Path):  # type: ignore[no-untyped-def]
    cfg = small_tree(tmp_path)
    cfg_path = tmp_path / "appdata" / "config.json"
    cfg.save(cfg_path)
    eng = Engine(tmp_path / "state", pool_factory=no_exiftool)  # type: ignore[arg-type]
    w = MainWindow(eng, cfg_path, ask_unfinished=False)
    qtbot.addWidget(w)
    w.show()
    yield w
    w.runner.cancel()
    w.runner.wait()
    eng.close()


def wait_idle(qtbot, w: MainWindow, timeout: int = 30000) -> None:  # type: ignore[no-untyped-def]
    qtbot.waitUntil(lambda: not w.runner.busy, timeout=timeout)


def run_preview(qtbot, w: MainWindow) -> None:  # type: ignore[no-untyped-def]
    w.config_page.preview_btn.click()
    qtbot.waitUntil(lambda: w.preview_run is not None and not w.runner.busy, timeout=30000)


def test_first_start_defaults(qtbot, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    eng = Engine(tmp_path / "s", pool_factory=no_exiftool)  # type: ignore[arg-type]
    w = MainWindow(eng, tmp_path / "nothing" / "config.json", ask_unfinished=False)
    qtbot.addWidget(w)
    cfg = w.config()
    assert cfg.sources == ["C:\\Photos"]
    assert cfg.destination == "C:\\Photos_sorted"
    assert cfg.hierarchy.value == "year_month"
    assert w.mode == Mode.DRY_RUN and w.mode_radios[Mode.DRY_RUN].isChecked()
    eng.close()


def test_config_lists(qtbot, win: MainWindow, tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    page = win.config_page
    extra = tmp_path / "extra"
    extra.mkdir()
    page.sources.edit.setText(str(extra))
    page.sources.btn_add.click()
    assert str(extra) in page.config().sources
    from trieur.gui import config_page

    picked = tmp_path / "picked"
    picked.mkdir()
    monkeypatch.setattr(config_page, "pick_directories", lambda *a: [str(picked)])
    page.sources.btn_pick.click()
    assert str(picked) in page.config().sources
    page.sources.list.setCurrentRow(page.sources.list.count() - 1)
    page.sources.btn_remove.click()
    assert str(picked) not in page.config().sources
    page.excluded.edit.setText(str(tmp_path / "src" / "b"))
    page.excluded.btn_add.click()
    page.patterns.edit.setText("*cache*")
    page.patterns.btn_add.click()
    monkeypatch.setattr(config_page.QInputDialog, "getText",
                        lambda *a, **k: ("*thumb*", True))
    page.patterns.list.setCurrentRow(0)
    page.patterns.btn_edit.click()
    assert page.config().exclude_patterns == ["*thumb*"]
    page.patterns.btn_remove.click()
    assert page.config().exclude_patterns == []
    assert page.dest_space.text().startswith("Espace libre")


def test_destination_guards(qtbot, win: MainWindow, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    page = win.config_page
    page.dest.setText(str(tmp_path / "src" / "sorted"))
    assert "exclue automatiquement" in page.messages.text()
    assert page.preview_btn.isEnabled()
    page.dest.setText(str(tmp_path))
    assert "dans la destination" in page.messages.text()
    assert not page.preview_btn.isEnabled()


def test_config_restored_but_mode_resets(qtbot, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    cfg_path = tmp_path / "c.json"
    Config(sources=[str(tmp_path)], destination=str(tmp_path / "o"),
           hierarchy="year_month_day").save(cfg_path)  # type: ignore[arg-type]
    eng = Engine(tmp_path / "s", pool_factory=no_exiftool)  # type: ignore[arg-type]
    w = MainWindow(eng, cfg_path, ask_unfinished=False)
    qtbot.addWidget(w)
    assert w.config().hierarchy.value == "year_month_day"
    assert w.mode == Mode.DRY_RUN
    eng.close()


def test_preview_dashboard_table_tree(qtbot, win: MainWindow) -> None:  # type: ignore[no-untyped-def]
    run_preview(qtbot, win)
    page = win.preview_page
    assert len(TILES) == 13 and len(COLUMNS) == 11
    assert page.model.columnCount() == 11
    assert page.tiles["total_files"].value.text() == "7"
    assert page.model.rowCount() == 7
    page.search.setText("VID_")
    qtbot.wait(400)
    assert page.model.rowCount() == 1
    page.search.clear()
    qtbot.wait(400)
    page.f_dup.setCurrentIndex(page.f_dup.findData("identical"))
    assert page.model.rowCount() == 1
    page.clear_filters.click()
    # sorting is done in SQL
    page.table.sortByColumn(3, Qt.SortOrder.DescendingOrder)
    sizes = [page.model.item(i).size for i in range(page.model.rowCount())]  # type: ignore[union-attr]
    assert sizes == sorted(sizes, reverse=True)
    # tree click filters on that folder
    tm = page.tree.model()
    root = tm.index(0, 0)
    assert tm.rowCount(root) >= 1
    year = tm.index(0, 0, root)
    page._tree_clicked(year)
    assert 0 < page.model.rowCount() < 7
    page._tree_reset()
    # detail panel
    page.table.selectRow(0)
    assert "Date retenue" in page.detail.toHtml()


def test_exclude_and_date_edit(qtbot, win: MainWindow) -> None:  # type: ignore[no-untyped-def]
    from datetime import datetime

    run_preview(qtbot, win)
    page = win.preview_page
    before = win.preview_stats.to_transfer  # type: ignore[union-attr]
    page.table.selectRow(0)
    page.btn_exclude.click()
    wait_idle(qtbot, win)
    assert win.preview_stats.excluded >= 1  # master (and its sidecar)  # type: ignore[union-attr]
    assert win.preview_stats.to_transfer < before  # type: ignore[union-attr]
    ids = page.selected_ids() or [page.model.item(1).item_id]  # type: ignore[union-attr]
    win._set_date(ids, datetime(2001, 1, 1, 1, 1, 1))
    wait_idle(qtbot, win)
    row = win.engine.store.get_item(win.preview_run, ids[0])  # type: ignore[arg-type]
    assert row is not None and row["date_source"] == "manual"
    assert win.plan_valid()  # plan edits do not invalidate the plan


def test_option_change_invalidates_plan(qtbot, win: MainWindow) -> None:  # type: ignore[no-untyped-def]
    run_preview(qtbot, win)
    win.mode_radios[Mode.COPY].setChecked(True)
    assert win.execute_page.start_btn.isEnabled()
    from trieur.core.models import Hierarchy

    win.config_page.h_radios[Hierarchy.YEAR_MONTH_DAY].setChecked(True)
    assert not win.plan_valid()
    assert not win.execute_page.start_btn.isEnabled()
    assert "Nouvel aperçu requis" in win.plan_label.text()
    assert not win.preview_page.banner.isHidden()


def test_no_execution_without_plan_mode_and_confirmation(qtbot, win: MainWindow, monkeypatch,
                                                          tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    # no plan
    win.mode_radios[Mode.COPY].setChecked(True)
    assert not win.execute_page.start_btn.isEnabled()
    run_preview(qtbot, win)
    # dry run mode
    win.mode_radios[Mode.DRY_RUN].setChecked(True)
    assert not win.execute_page.start_btn.isEnabled()
    # declined confirmation
    win.mode_radios[Mode.COPY].setChecked(True)
    monkeypatch.setattr(execute_page.ConfirmDialog, "exec",
                        lambda self: QDialog.DialogCode.Rejected)
    win.execute_page.start_btn.click()
    assert not (tmp_path / "dst").exists()
    # move dialog requires the tick box
    win.mode_radios[Mode.MOVE].setChecked(True)
    dlg = execute_page.ConfirmDialog(win, Mode.MOVE, win.preview_stats, "x", 0, "ignorés")  # type: ignore[arg-type]
    assert not dlg.ok.isEnabled()
    dlg.tick.setChecked(True)
    assert dlg.ok.isEnabled()


def test_full_journey_copy_then_move_and_undo(qtbot, win: MainWindow, monkeypatch,
                                              tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    before = snapshot_tree(tmp_path / "src")

    def accept(self):  # type: ignore[no-untyped-def]
        self.tick.setChecked(True)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(execute_page.ConfirmDialog, "exec", accept)
    monkeypatch.setattr(main_window.QMessageBox, "question",
                        lambda *a, **k: QMessageBox.StandardButton.Yes)
    run_preview(qtbot, win)
    win.mode_radios[Mode.COPY].setChecked(True)
    win.execute_page.start_btn.click()
    wait_idle(qtbot, win)
    assert "Terminé" in win.execute_page.result.text()
    assert len(snapshot_tree(tmp_path / "dst")) == win.preview_stats.to_transfer  # type: ignore[union-attr]
    assert not win.plan_valid()  # destination changed: a new preview is required
    # move to a fresh destination, then undo from history
    win.config_page.dest.setText(str(tmp_path / "moved"))
    win.mode_radios[Mode.DRY_RUN].setChecked(True)
    run_preview(qtbot, win)
    win.mode_radios[Mode.MOVE].setChecked(True)
    win.execute_page.start_btn.click()
    wait_idle(qtbot, win)
    move = next(r for r in win.engine.history() if r.mode == Mode.MOVE)
    win.history_page.refresh()
    row = next(i for i, r in enumerate(win.history_page.runs) if r.run_id == move.run_id)
    win.history_page.table.selectRow(row)
    assert win.history_page.btn_undo.isEnabled()
    win.history_page.btn_undo.click()
    wait_idle(qtbot, win)
    after = snapshot_tree(tmp_path / "src")
    assert {k: v[2] for k, v in after.items()} == {k: v[2] for k, v in before.items()}


def test_pause_resume_cancel_buttons(qtbot, win: MainWindow, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(execute_page.ConfirmDialog, "exec",
                        lambda self: QDialog.DialogCode.Accepted)
    run_preview(qtbot, win)
    win.mode_radios[Mode.COPY].setChecked(True)
    win.runner_pause_first = True
    orig_start = win.runner.start

    def start_paused(task):  # type: ignore[no-untyped-def]
        task.token.pause()
        return orig_start(task)

    monkeypatch.setattr(win.runner, "start", start_paused)
    win.execute_page.start_btn.click()
    assert win.runner.busy
    assert win.execute_page.cancel_btn.isEnabled()
    win.execute_page.resume_btn.setEnabled(True)
    win.execute_page.cancel_btn.click()
    wait_idle(qtbot, win)
    run = next(r for r in win.engine.history() if r.mode == Mode.COPY)
    assert run.state.value == "cancelled"


def test_unfinished_run_offered_at_start(qtbot, tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    cfg = small_tree(tmp_path)
    eng = Engine(tmp_path / "state", pool_factory=no_exiftool)  # type: ignore[arg-type]
    run, _ = eng.preview(cfg)
    from trieur.core.events import ControlToken

    t = ControlToken()
    t.cancel()
    x = eng.execute(run, cfg, Mode.COPY, t)
    clicked = {}

    def fake_exec(box):  # type: ignore[no-untyped-def]
        btn = next(b for b in box.buttons() if b.text() == "Reprendre")
        clicked["text"] = box.text()
        box.clickedButton = lambda: btn
        return 0

    monkeypatch.setattr(main_window.QMessageBox, "exec", fake_exec)
    w = MainWindow(eng, tmp_path / "c.json", ask_unfinished=False)
    qtbot.addWidget(w)
    w.check_unfinished()
    assert x in clicked["text"]
    wait_idle(qtbot, w)
    assert eng.run(x).state.value == "completed"  # type: ignore[union-attr]
    eng.close()


def test_gui_never_calls_engine_in_main_thread_for_preview(qtbot, win: MainWindow,
                                                          monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import threading

    main = threading.get_ident()
    seen = {}
    real = win.engine.preview

    def spy(*a, **k):  # type: ignore[no-untyped-def]
        seen["thread"] = threading.get_ident()
        return real(*a, **k)

    monkeypatch.setattr(win.engine, "preview", spy)
    run_preview(qtbot, win)
    assert seen["thread"] != main


def test_english_interface(qtbot, tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from trieur import i18n

    i18n.set_language("en")
    try:
        cfg = small_tree(tmp_path)
        cfg_path = tmp_path / "appdata" / "config.json"
        cfg.save(cfg_path)
        eng = Engine(tmp_path / "state", pool_factory=no_exiftool)  # type: ignore[arg-type]
        w = MainWindow(eng, cfg_path, ask_unfinished=False)
        qtbot.addWidget(w)
        w.show()
        assert [w.tabs.tabText(i) for i in range(w.tabs.count())] == [
            "1. Settings", "2. Preview", "3. Run", "History"]
        assert w.config_page.preview_btn.text() == "Start preview"
        run_preview(qtbot, w)
        model = w.preview_page.table.model()
        headers = [model.headerData(c, Qt.Orientation.Horizontal) for c in range(len(COLUMNS))]
        assert "Proposed destination" in headers
        w.config_page.set_config(Config(sources=[str(tmp_path / "missing")],
                                        destination=str(tmp_path / "out")))
        w.config_page._refresh_feedback()
        assert w.config_page.sources_msg.text().startswith("The source folder does not exist")
        w.runner.cancel()
        w.runner.wait()
        eng.close()
    finally:
        i18n.set_language("fr")


def test_language_choice_is_saved(win, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    win.lang_combo.setCurrentIndex(win.lang_combo.findData("en"))
    assert Config.load(win.config_path).ui_language == "en"
    assert not win.restart_requested


def test_cleanup_offer_after_move(qtbot, win, tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    src = Path(win.config().sources[0])
    (src / "empty" / "deeper").mkdir(parents=True)
    (src / "empty" / "desktop.ini").write_text("[.ShellClassInfo]")
    clicked: dict[str, int] = {}

    def fake_exec(self: QMessageBox) -> int:
        for b in self.buttons():
            if self.buttonRole(b) == QMessageBox.ButtonRole.AcceptRole:
                clicked["n"] = clicked.get("n", 0) + 1
                b.click()
                return 0
        return 0

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    win.offer_cleanup(auto=False)
    wait_idle(qtbot, win)
    qtbot.waitUntil(lambda: not (src / "empty").exists(), timeout=10000)
    assert src.exists() and clicked["n"] >= 1
