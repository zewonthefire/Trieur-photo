"""Cleanup automaton on the local simulator: success, every immediate stop, resume."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.gphotos import scenario as sc
from tests.gphotos.fake_gphotos import SimCrash, make_driver
from trieur.core.events import ControlToken
from trieur.gphotos.browser.driver import StopKind
from trieur.gphotos.cleanup.runner import (
    CampaignRefused,
    CleanupRunner,
    confirm_pilot,
    interrupted_items,
    mark_crashed_runs,
    recover,
)
from trieur.gphotos.models import RunState


def runner(s: sc.Scenario, **kw) -> CleanupRunner:  # type: ignore[no-untyped-def]
    return CleanupRunner(s.gp, s.cfg, s.ev, s.dryrun_id, s.factory, sleep=lambda _x: None, **kw)


def states(s: sc.Scenario) -> dict[str, bool]:
    return {k: v.trashed for k, v in s.fake.items.items()}


def test_success_moves_to_trash_and_confirms(gp, tmp_path: Path, resolver) -> None:
    s = sc.build(gp, tmp_path, resolver, n=3)
    confirm_pilot(gp, 1)
    res = runner(s).run()
    assert res.state == RunState.DONE, res.message
    assert res.trashed == 3
    assert all(states(s).values())
    rows = gp.all("SELECT step, state FROM gp_action WHERE item_id=1 ORDER BY action_id")
    assert [(r[0], r[1]) for r in rows] == [
        (1, "started"), (1, "ok"), (2, "started"), (2, "ok"), (3, "started"), (3, "ok"),
        (4, "started"), (5, "started"), (5, "ok"), (6, "ok")]
    # local files untouched
    for i, d in enumerate(s.datas):
        assert (tmp_path / "lib1" / f"IMG_{i}.jpg").read_bytes() == d


def test_pilot_limits_first_campaign(gp, tmp_path: Path, resolver) -> None:
    s = sc.build(gp, tmp_path, resolver, n=3, pilot_size=2)
    res = runner(s).run()
    assert res.trashed == 2 and "pilote" in res.message


def test_refused_without_approval(gp, tmp_path: Path, resolver) -> None:
    s = sc.build(gp, tmp_path, resolver, n=2, approve_it=False)
    with pytest.raises(CampaignRefused):
        runner(s).run()
    assert not s.fake.trash_calls


def test_refused_when_settings_change(gp, tmp_path: Path, resolver) -> None:
    s = sc.build(gp, tmp_path, resolver, n=2)
    s.cfg = s.cfg.copy(backup_policy="standard")
    s.ev.cfg = s.cfg
    with pytest.raises(CampaignRefused):
        runner(s).run()


@pytest.mark.parametrize(("setup", "kind"), [
    (lambda f: setattr(f, "session_expires_after", 0), StopKind.SESSION_EXPIRED),
    (lambda f: setattr(f, "ui_changed", True), StopKind.UI_CHANGED),
    (lambda f: setattr(f, "unexpected_dialog", True), StopKind.UNEXPECTED_DIALOG),
    (lambda f: setattr(f, "captcha_after", 0), StopKind.SECURITY_CHALLENGE),
    (lambda f: setattr(f, "other_account", "other@example.com"), StopKind.ACCOUNT_CHANGED),
    (lambda f: setattr(f, "download_override", b"different"), StopKind.VERIFICATION_FAILED),
    (lambda f: setattr(f, "silent_trash_failure", True), StopKind.UNCONFIRMED),
    (lambda f: setattr(f, "forbidden_dialog_on_trash", True), StopKind.UNEXPECTED_DIALOG),
    (lambda f: f.items.clear(), StopKind.ITEM_UNIDENTIFIED),
])
def test_immediate_stops(gp, tmp_path: Path, resolver, setup, kind) -> None:  # type: ignore[no-untyped-def]
    s = sc.build(gp, tmp_path, resolver, n=3)
    confirm_pilot(gp, 1)
    setup(s.fake)
    res = runner(s).run()
    assert res.state == RunState.STOPPED, res.message
    assert res.stop_kind == kind, res.message
    assert res.trashed == 0
    if kind != StopKind.UNCONFIRMED:
        assert not any(states(s).values())
    # never more than one trash request, and never after a stop
    assert len(s.fake.trash_calls) <= 1


def test_session_expiring_mid_campaign_stops(gp, tmp_path: Path, resolver) -> None:
    s = sc.build(gp, tmp_path, resolver, n=3)
    confirm_pilot(gp, 1)
    s.fake.session_expires_after = 5  # first item passes, then the login page appears
    res = runner(s).run()
    assert res.state == RunState.STOPPED and res.stop_kind == StopKind.SESSION_EXPIRED
    assert 1 <= res.trashed < 3


def test_local_file_changed_before_campaign_refuses(gp, tmp_path: Path, resolver) -> None:
    s = sc.build(gp, tmp_path, resolver, n=2)
    confirm_pilot(gp, 1)
    (tmp_path / "lib2" / "copy_0.jpg").write_bytes(b"changed")
    with pytest.raises(CampaignRefused):
        runner(s).run()
    assert not s.fake.trash_calls


def test_local_file_changed_during_campaign_stops(gp, tmp_path: Path, resolver) -> None:
    s = sc.build(gp, tmp_path, resolver, n=2)
    confirm_pilot(gp, 1)

    def sleep(_x: float) -> None:  # between item 1 and item 2
        (tmp_path / "lib2" / "copy_1.jpg").write_bytes(b"changed")

    r = CleanupRunner(s.gp, s.cfg, s.ev, s.dryrun_id, s.factory, sleep=sleep)
    res = r.run()
    assert res.state == RunState.STOPPED and res.stop_kind == StopKind.LOCAL_CHANGED
    assert res.trashed == 1 and len(s.fake.trash_calls) == 1


def test_same_content_modified_in_place_detected_by_rehash(gp, tmp_path: Path, resolver) -> None:
    import os

    s = sc.build(gp, tmp_path, resolver, n=1)
    confirm_pilot(gp, 1)
    p = tmp_path / "lib1" / "IMG_0.jpg"
    st = p.stat()
    data = bytearray(p.read_bytes())
    data[-3] ^= 0xFF  # same size, same mtime: only a fresh SHA-256 sees it
    p.write_bytes(bytes(data))
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
    res = runner(s).run()
    assert res.state == RunState.STOPPED and res.stop_kind == StopKind.LOCAL_CHANGED
    assert not s.fake.trash_calls


def test_local_file_missing_refuses(gp, tmp_path: Path, resolver) -> None:
    s = sc.build(gp, tmp_path, resolver, n=2)
    confirm_pilot(gp, 1)
    (tmp_path / "lib1" / "IMG_0.jpg").unlink()
    with pytest.raises(CampaignRefused):
        runner(s).run()  # the approved plan no longer matches the disk
    assert not s.fake.trash_calls


def test_cancel_between_items(gp, tmp_path: Path, resolver) -> None:
    s = sc.build(gp, tmp_path, resolver, n=3)
    confirm_pilot(gp, 1)
    token = ControlToken()
    calls = {"n": 0}

    def sleep(_x: float) -> None:
        calls["n"] += 1
        token.cancel()

    r = CleanupRunner(s.gp, s.cfg, s.ev, s.dryrun_id, s.factory, token=token, sleep=sleep)
    res = r.run()
    assert res.state == RunState.CANCELLED
    assert res.trashed == 1  # the first item completed its whole sequence


def test_crash_after_trash_click_then_resume_confirms(gp, tmp_path: Path, resolver) -> None:
    s = sc.build(gp, tmp_path, resolver, n=2)
    confirm_pilot(gp, 1)
    s.fake.crash_after_trash_click = True
    with pytest.raises(SimCrash):
        runner(s).run()
    assert mark_crashed_runs(gp)
    pending = interrupted_items(gp, 1)
    assert list(pending) == [1]
    s.fake.crash_after_trash_click = False
    rep = recover(gp, 1, make_driver(s.fake))
    assert rep.confirmed == [1]
    assert interrupted_items(gp, 1) == {}
    # next campaign skips item 1 and does not request its trash again
    calls_before = list(s.fake.trash_calls)
    res = runner(s).run()
    assert res.state == RunState.DONE, res.message
    assert s.fake.trash_calls[len(calls_before):] == [s.fake.trash_calls[-1]]
    assert res.trashed == 1


def test_crash_before_effect_requeues(gp, tmp_path: Path, resolver) -> None:
    s = sc.build(gp, tmp_path, resolver, n=1)
    confirm_pilot(gp, 1)
    s.fake.crash_after_trash_click = True
    with pytest.raises(SimCrash):
        runner(s).run()
    mark_crashed_runs(gp)
    for it in s.fake.items.values():
        it.trashed = False  # the click did not reach Google
    rep = recover(gp, 1, make_driver(s.fake))
    assert rep.requeued == [1]
    rep2 = recover(gp, 1, None)
    assert rep2.requeued == [] and rep2.manual == []


def test_unreadable_state_after_crash_goes_manual(gp, tmp_path: Path, resolver) -> None:
    s = sc.build(gp, tmp_path, resolver, n=1)
    confirm_pilot(gp, 1)
    s.fake.crash_after_trash_click = True
    with pytest.raises(SimCrash):
        runner(s).run()
    rep = recover(gp, 1, None)
    assert rep.manual == [1]


def test_audit_is_append_only(gp, tmp_path: Path, resolver) -> None:
    import sqlite3

    s = sc.build(gp, tmp_path, resolver, n=1)
    confirm_pilot(gp, 1)
    runner(s).run()
    with pytest.raises(sqlite3.DatabaseError):
        gp.conn.execute("UPDATE gp_action SET state='x'")
    with pytest.raises(sqlite3.DatabaseError):
        gp.conn.execute("DELETE FROM gp_action")


def test_confirmation_found_in_the_dialog_even_with_the_same_name_behind(
        gp, tmp_path: Path, resolver) -> None:  # type: ignore[no-untyped-def]
    """The viewer's trash button may carry the very name of the dialog's confirmation."""
    s = sc.build(gp, tmp_path, resolver, n=2)
    confirm_pilot(gp, 1)
    s.fake.trash_label = "Placer dans la corbeille"
    res = runner(s).run()
    assert res.state == RunState.DONE, res.message
    assert res.trashed == 2 and all(states(s).values())


def test_unknown_confirmation_names_the_buttons_seen(gp, tmp_path: Path, resolver) -> None:
    s = sc.build(gp, tmp_path, resolver, n=2)
    confirm_pilot(gp, 1)
    from dataclasses import replace

    from trieur.gphotos.browser.selectors import Sel
    strict = replace(s.fake.sel, trash_confirm=Sel("button", r"^Jeter$"))

    def factory(_e: str):  # type: ignore[no-untyped-def]
        d = make_driver(s.fake)
        d.sel = strict
        return d

    res = CleanupRunner(s.gp, s.cfg, s.ev, s.dryrun_id, factory, sleep=lambda _x: None).run()
    assert res.state == RunState.STOPPED and res.stop_kind == StopKind.UI_CHANGED
    assert "Annuler" in res.message and "Placer dans la corbeille" in res.message
    assert not any(states(s).values())
