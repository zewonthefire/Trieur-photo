"""GUI of the Google Photos workspace (pytest-qt, offscreen, fake Google Photos only)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QMessageBox

from tests.gphotos import synth
from tests.gphotos.fake_gphotos import FakeGooglePhotos, FakeItem, item_key, make_driver
from tests.gphotos.test_api_multi import _fix_temp, world  # noqa: F401 - fixture
from tests.gphotos.test_direct import direct_world  # noqa: F401 - fixture
from tests.test_executor import no_exiftool
from trieur.core.api import Engine
from trieur.core.config import Config
from trieur.gphotos.api import expected_phrase
from trieur.gui.gphotos.cleanup import ApprovalDialog
from trieur.gui.gphotos.space import GPhotosSpace
from trieur.gui.main_window import MainWindow

pytestmark = pytest.mark.gui


@pytest.fixture
def space(qtbot, world, tmp_path: Path, monkeypatch):  # type: ignore[no-untyped-def]  # noqa: F811
    g, cfg, acc = world
    _fix_temp(g, tmp_path)
    g.save_config(cfg)
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **k: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    sort_cfg = Config(sources=[], destination=str(tmp_path / "sorted"))
    s = GPhotosSpace(g.engine, lambda: sort_cfg, gpe=g)
    qtbot.addWidget(s)
    s.show()
    yield s, g, acc
    s.runner.cancel()
    s.runner.wait()


def idle(qtbot, s: GPhotosSpace) -> None:  # type: ignore[no-untyped-def]
    qtbot.waitUntil(lambda: not s.runner.busy, timeout=60000)


def test_workspace_selector_in_main_window(qtbot, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    eng = Engine(tmp_path / "state", pool_factory=no_exiftool)  # type: ignore[arg-type]
    w = MainWindow(eng, tmp_path / "cfg" / "config.json", ask_unfinished=False)
    qtbot.addWidget(w)
    assert w.stack.currentWidget() is w.sort_space
    w.space_combo.setCurrentIndex(w.space_combo.findData("gphotos"))
    assert w.gphotos_space is not None and w.stack.currentWidget() is w.gphotos_space
    assert w.gphotos_space.tabs.count() == 5
    w.space_combo.setCurrentIndex(0)
    assert w.stack.currentWidget() is w.sort_space
    w.close()
    eng.close()


def test_analysis_results_and_dashboard(qtbot, space) -> None:  # type: ignore[no-untyped-def]
    s, _g, _acc = space
    assert s.cleanup.table.rowCount() == 2
    s.dashboard.analyze_btn.click()
    idle(qtbot, s)
    assert s.dashboard.tiles["eligible"].text() == "4"
    assert s.results.model.total == 6
    s.results.colors["green"].setChecked(True)
    assert s.results.model.total == 4
    s.results.table.selectRow(0)
    assert s.results.detail.text()
    # open in review: side by side with a local candidate
    item_id = int(s.results.model.row(0)["item_id"])  # type: ignore[index]
    s.results.review_requested.emit(item_id)
    assert s.tabs.currentWidget() is s.review
    assert s.review.candidate.count() >= 1
    assert s.review.diff.rowCount() > 5
    s.review.zoom.setValue(50)


def test_approval_dialog_and_parallel_cleanup(qtbot, space, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    s, g, acc = space
    s.dashboard.analyze_btn.click()
    idle(qtbot, s)
    s.cleanup.refresh()
    fakes = {}
    for email, (_z, datas) in acc.items():
        f = FakeGooglePhotos(account=email)
        k = 0 if email.startswith("anne") else 1
        for i, d in enumerate(datas):
            f.items[item_key(synth.url(100 * (k + 1) + i))] = FakeItem(d, f"{i}.jpg")
        fakes[email] = f
    for row in range(2):
        info = s.cleanup.rows[row]
        # report not opened: refused even with everything else correct
        dlg = ApprovalDialog(s, g, info["dryrun_id"], info["email"], report_opened=False)
        dlg.phrase.setText(expected_phrase(2))
        dlg.account.setText(info["email"])
        dlg.sync_ack.setChecked(True)
        dlg.trash_ack.setChecked(True)
        dlg._approve()
        assert "rapport" in dlg.error.text()
        dlg = ApprovalDialog(s, g, info["dryrun_id"], info["email"], report_opened=True)
        dlg.phrase.setText("METTRE 3 ÉLÉMENTS À LA CORBEILLE")
        dlg.account.setText(info["email"])
        dlg.sync_ack.setChecked(True)
        dlg.trash_ack.setChecked(True)
        dlg._approve()
        assert "phrase" in dlg.error.text()
        dlg.phrase.setText(expected_phrase(2))
        dlg._approve()
        assert dlg.result() == 1
        g.confirm_pilot(info["account_id"])
    s.cleanup.refresh()
    assert all(r.get("approved") for r in s.cleanup.rows)
    monkeypatch.setattr(g, "playwright_driver_factory",
                        lambda cfg: (lambda email: make_driver(fakes[email])))
    s.cleanup.start_btn.click()
    idle(qtbot, s)
    for f in fakes.values():
        assert sum(it.trashed for it in f.items.values()) == 2
    logs = [s.cleanup.log.item(i).text() for i in range(s.cleanup.log.count())]
    assert any("2 à la corbeille" in t for t in logs), logs
    assert s.cleanup.manual.count() == 0


def test_english_space(qtbot, space, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from trieur import i18n

    _s, g, _acc = space
    i18n.set_language("en")
    try:
        other = GPhotosSpace(g.engine, Config, gpe=g)
        qtbot.addWidget(other)
        assert other.tabs.tabText(4) == "5. Cleanup"
    finally:
        i18n.set_language("fr")


def test_results_export_csv(qtbot, space, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    s, g, _acc = space
    s.dashboard.analyze_btn.click()
    idle(qtbot, s)
    n = g.export_results(s.results.current_query(), tmp_path / "out" / "r.csv")
    text = (tmp_path / "out" / "r.csv").read_text(encoding="utf-8-sig")
    assert n == 6 and text.count("\n") == 7 and "anne@example.com" in text


def test_task_results_are_handled_in_the_gui_thread(qtbot, space) -> None:  # type: ignore[no-untyped-def]
    import threading

    s, _g, _acc = space
    seen = []
    s._run("probe", lambda _t, _s: 42, lambda r: seen.append((r, threading.current_thread())))
    idle(qtbot, s)
    qtbot.waitUntil(lambda: bool(seen), timeout=5000)
    assert seen == [(42, threading.main_thread())]


def test_sources_show_direct_mode_and_open_the_login_browser(qtbot, space,  # type: ignore[no-untyped-def]
                                                             monkeypatch) -> None:
    s, g, _acc = space
    src = s.sources
    src.accounts.setCurrentRow(0)
    assert "Takeout" in src.mode.text()
    cfg = src.config()
    cfg.accounts[0].takeout_sources.clear()
    src.set_config(cfg)
    src.accounts.setCurrentRow(0)
    assert src.mode.text().startswith("Mode direct")
    opened: list[str] = []
    monkeypatch.setattr(g, "open_login_browser", lambda _cfg, email: opened.append(email))
    src.login_btn.click()
    assert opened == [cfg.accounts[0].email]


def test_review_of_a_direct_mode_item(qtbot, direct_world, tmp_path: Path,  # type: ignore[no-untyped-def]  # noqa: F811
                                      monkeypatch) -> None:
    g, cfg, fake, _keys = direct_world
    g.save_config(cfg)
    g.analyze(cfg, driver_factory=lambda _e: make_driver(fake))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    s = GPhotosSpace(g.engine, lambda: Config(sources=[], destination=str(tmp_path / "s")),
                     gpe=g)
    qtbot.addWidget(s)
    item_id = int(g.gp.scalar("SELECT item_id FROM gp_export_file LIMIT 1"))
    s.results.review_requested.emit(item_id)
    assert s.tabs.currentWidget() is s.review
    assert "mode direct" in s.review.left.label.text()
    assert s.review.candidate.count() >= 1


def test_status_line_shows_counts_current_item_and_web_work(qtbot, space) -> None:  # type: ignore[no-untyped-def]
    from trieur.core.events import Phase, PhaseEvent, ProgressEvent

    s, _g, _acc = space
    s._on_phase(PhaseEvent(Phase.HASH, "Comparaison exacte (taille puis SHA-256)"))
    s._on_progress(ProgressEvent(Phase.HASH, 1234, 5678, 10 << 20, 40 << 20,
                                 current="D:/Photos/2021/IMG_0001.jpg", files_per_s=12.5,
                                 bytes_per_s=3 << 20, eta_s=125))
    assert "1 234 sur 5 678" in s.detail_label.text()
    assert "12,5" in s.detail_label.text() and "reste environ 2 min" in s.detail_label.text()
    assert s.current_label.toolTip() == "D:/Photos/2021/IMG_0001.jpg"
    assert s.web_label.isHidden()
    s._on_progress(ProgressEvent(Phase.EXECUTE, 3, 25, current="a@example.com — mise à la "
                                 "corbeille (web) — IMG_1.jpg"))
    assert not s.web_label.isHidden()
    s._finish("ok")
    assert s.web_label.isHidden() and s.current_label.text() == ""


def test_direct_inventory_reports_what_it_downloads(direct_world) -> None:  # noqa: F811
    from trieur.core.events import ProgressEvent

    g, cfg, fake, _keys = direct_world
    seen: list[str] = []
    g.analyze(cfg, driver_factory=lambda _e: make_driver(fake),
              sink=lambda e: seen.append(e.current) if isinstance(e, ProgressEvent) else None)
    assert any("défilement de la grille" in c for c in seen)
    assert any("téléchargement et SHA-256" in c and "direct@example.com" in c for c in seen)


def test_connection_test_button(qtbot, space, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    s, g, acc = space
    shown: list[str] = []
    monkeypatch.setattr(QMessageBox, "information", lambda _p, _t, text: shown.append(text))
    monkeypatch.setattr(QMessageBox, "warning", lambda _p, _t, text: shown.append("W" + text))
    email = next(iter(acc))
    fake = FakeGooglePhotos(account=email)
    fake.items["AF1QipGUI0001"] = FakeItem(b"x", "a.jpg")
    monkeypatch.setattr(g, "playwright_driver_factory", lambda _cfg: lambda _e: make_driver(fake))
    s.sources.accounts.setCurrentRow(0)
    s.sources.test_btn.click()
    idle(qtbot, s)
    assert shown and "✔ Compte connecté" in shown[0] and "✘" not in shown[0]
    assert fake.trash_calls == []


def test_dashboard_categories_are_disjoint_and_open_the_list(qtbot, space) -> None:  # type: ignore[no-untyped-def]
    s, g, _acc = space
    s.dashboard.analyze_btn.click()
    idle(qtbot, s)
    stats = g.dashboard()["stats"]
    cats = {k: int(stats[k]) for k in ("cat_ready", "cat_blocked", "cat_review", "cat_missing",
                                       "cat_unchecked", "cat_kept")}
    assert sum(cats.values()) == stats["items"] and cats["cat_ready"] == 4
    assert cats["cat_missing"] == 2
    assert s.dashboard.cat_values["cat_ready"].text() == "4"
    assert "Peut aller à la corbeille : 4" in s.dashboard.summary.text()
    s.dashboard.category_requested.emit("cat_missing")
    assert s.tabs.currentWidget() is s.results and s.results.model.total == 2
    assert s.results.model.row(0)["category"] == "cat_missing"  # type: ignore[index]


def test_speed_settings_in_sources(qtbot, space) -> None:  # type: ignore[no-untyped-def]
    s, _g, _acc = space
    s.sources.tabs_spin.setValue(5)
    s.sources.pause_spin.setValue(2.5)
    cfg = s.sources.config()
    assert cfg.direct_workers == 5 and cfg.direct_interval_s == 2.5
