"""Verified copy and move, journal, resume after crashes, undo, faults."""

from __future__ import annotations

import errno
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.conftest import make_config
from tests.datasets.builder import snapshot_tree
from trieur.core import fsops
from trieur.core.api import Engine, ExecutionRefused, PlanOutdated
from trieur.core.config import Config
from trieur.core.models import Mode, RunState

ROOT = Path(__file__).resolve().parents[1]


def hashes(tree: dict[str, tuple[int, int, str]]) -> list[str]:
    return sorted(v[2] for v in tree.values())


def small_tree(root: Path) -> Config:
    """A compact tree without ExifTool needs: names carry the dates."""
    src = root / "src"
    files = {
        "a/IMG_20200101_100000.jpg": b"alpha" * 50,
        "a/IMG_20200101_100000.xmp": b"<xmp/>",
        "a/IMG_20200202_100000.jpg": b"bravo" * 60,
        "b/IMG_20200202_100000.jpg": b"charlie" * 70,  # same name, other content
        "b/copy.jpg": b"alpha" * 50,  # exact duplicate (other name, no date)
        "c/VID_20210303_101010.mp4": b"\x00\x01video" * 300,
        "c/Ünïcødé 写真 20220404.jpg": b"unicode" * 10,
    }
    for rel, data in files.items():
        p = src / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        os.utime(p, (1_500_000_000, 1_500_000_000))
    return Config(sources=[str(src)], destination=str(root / "dst"), free_space_margin_bytes=0)


def no_exiftool(_cfg: Config) -> None:
    return None


@pytest.fixture
def eng(tmp_path: Path):  # type: ignore[no-untyped-def]
    e = Engine(tmp_path / "state", pool_factory=no_exiftool)  # type: ignore[arg-type]
    yield e
    e.close()


def planned_dests(engine: Engine, run: str) -> dict[str, str]:
    return {r["path"]: r["dest_path"] for r in engine.store.item_rows(
        run, "action IN ('transfer','transfer_duplicate')")}


def test_copy_matches_plan(eng: Engine, tmp_path: Path) -> None:
    cfg = small_tree(tmp_path)
    before = snapshot_tree(tmp_path / "src")
    run, stats = eng.preview(cfg)
    dests = planned_dests(eng, run)
    x = eng.execute(run, cfg, Mode.COPY)
    info = eng.run(x)
    assert info is not None and info.state == RunState.COMPLETED
    assert snapshot_tree(tmp_path / "src") == before  # sources untouched
    for src, dst in dests.items():
        s, d = os.stat(src), os.stat(dst)
        assert d.st_mtime_ns == s.st_mtime_ns  # mtime preserved
        assert Path(dst).read_bytes() == Path(src).read_bytes()
    after = snapshot_tree(tmp_path / "dst")
    assert len(after) == stats.to_transfer
    assert not list((tmp_path / "dst").rglob("*.trieur-part"))
    # manifest + reports exist
    rdir = Path(info.report_dir)
    assert (rdir / "manifest.jsonl").exists() and (rdir / "rapport.csv").exists()


def test_copy_is_idempotent(eng: Engine, tmp_path: Path) -> None:
    cfg = small_tree(tmp_path)
    run, _ = eng.preview(cfg)
    eng.execute(run, cfg, Mode.COPY)
    first = snapshot_tree(tmp_path / "dst")
    _, stats2 = eng.preview(cfg)
    assert stats2.to_transfer == 0
    # executing the old plan again copies nothing and creates no suffix
    run3, _ = eng.preview(cfg)
    eng.execute(run3, cfg, Mode.COPY)
    assert snapshot_tree(tmp_path / "dst") == first
    # re-executing a stale plan whose files are already there: skipped, not duplicated
    x = eng.execute(run, cfg, Mode.COPY) if eng.plan_is_current(run, cfg) else None
    if x:
        assert snapshot_tree(tmp_path / "dst") == first


def test_refuses_outdated_plan_and_dry_run(eng: Engine, tmp_path: Path) -> None:
    cfg = small_tree(tmp_path)
    run, _ = eng.preview(cfg)
    with pytest.raises(PlanOutdated):
        eng.execute(run, cfg.copy(hierarchy="year_month_day"), Mode.COPY)
    with pytest.raises(ExecutionRefused):
        eng.execute(run, cfg, Mode.DRY_RUN)
    assert not (tmp_path / "dst").exists()


def test_move_then_undo_roundtrip(eng: Engine, tmp_path: Path) -> None:
    cfg = small_tree(tmp_path)
    before = snapshot_tree(tmp_path / "src")
    run, stats = eng.preview(cfg)
    x = eng.execute(run, cfg, Mode.MOVE)
    assert eng.run(x).state == RunState.COMPLETED  # type: ignore[union-attr]
    moved = snapshot_tree(tmp_path / "dst")
    assert len(moved) == stats.to_transfer
    remaining = snapshot_tree(tmp_path / "src")
    assert sorted(hashes(moved) + hashes(remaining)) == hashes(before)  # no byte lost
    u = eng.undo(x)
    assert eng.run(u).state == RunState.COMPLETED  # type: ignore[union-attr]
    assert snapshot_tree(tmp_path / "src") == before
    assert not any(p.is_file() for p in (tmp_path / "dst").rglob("*"))
    assert not (tmp_path / "dst" / "2020").exists()  # created folders removed
    # undo twice is harmless
    u2 = eng.undo(x)
    assert snapshot_tree(tmp_path / "src") == before
    assert json.loads(eng.run(u2).totals_json)["skipped"] >= 1  # type: ignore[union-attr]


def test_move_across_volumes(eng: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                             ) -> None:
    cfg = small_tree(tmp_path)
    before = snapshot_tree(tmp_path / "src")
    monkeypatch.setattr(fsops, "same_volume", lambda a, b: False)
    deletes: list[str] = []
    real = fsops.delete_verified_source

    def spy(proof, confirms, rehash=True):  # type: ignore[no-untyped-def]
        row = eng.store.journal_get(proof.journal_ref.split("/")[0],
                                    int(proof.journal_ref.split("/")[1]))
        assert row is not None and row["state"] == "COPIED_VERIFIED"
        deletes.append(proof.src)
        return real(proof, confirms, rehash)

    monkeypatch.setattr(fsops, "delete_verified_source", spy)
    run, stats = eng.preview(cfg)
    eng.execute(run, cfg, Mode.MOVE)
    assert len(deletes) == stats.to_transfer
    assert sorted(hashes(snapshot_tree(tmp_path / "dst"))
                  + hashes(snapshot_tree(tmp_path / "src"))) == hashes(before)


def test_never_overwrites_appeared_file(eng: Engine, tmp_path: Path) -> None:
    cfg = small_tree(tmp_path)
    run, _ = eng.preview(cfg)
    dests = planned_dests(eng, run)
    victim = sorted(dests.values())[0]
    Path(victim).parent.mkdir(parents=True, exist_ok=True)
    Path(victim).write_bytes(b"precious")
    x = eng.execute(run, cfg, Mode.MOVE)
    assert Path(victim).read_bytes() == b"precious"
    failed = [r for r in eng.store.item_rows(x, "status='failed'")]
    assert len(failed) == 1 and "écrasement" in failed[0]["error"]
    assert os.path.exists(failed[0]["path"])  # source kept


def test_corrupted_copy_detected(eng: Engine, tmp_path: Path,
                                 monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fsops, "same_volume", lambda a, b: False)
    cfg = small_tree(tmp_path)
    before = snapshot_tree(tmp_path / "src")
    run, _ = eng.preview(cfg)

    def corrupt(point: str, path: str) -> None:
        if point == "after_temp_write":
            with open(path, "r+b") as f:
                f.write(b"#")

    fsops.set_fault_hook(corrupt)
    try:
        x = eng.execute(run, cfg, Mode.MOVE)
    finally:
        fsops.set_fault_hook(None)
    assert snapshot_tree(tmp_path / "src") == before
    assert not list((tmp_path / "dst").rglob("*.trieur-part"))
    rows = list(eng.store.item_rows(x, "action='transfer'"))
    assert all(r["status"] == "failed" and "Vérification" in r["error"] for r in rows)


def test_modified_source_is_skipped(eng: Engine, tmp_path: Path) -> None:
    cfg = small_tree(tmp_path)
    run, _ = eng.preview(cfg)
    f = tmp_path / "src" / "a" / "IMG_20200202_100000.jpg"
    f.write_bytes(b"changed")
    x = eng.execute(run, cfg, Mode.MOVE)
    row = next(eng.store.item_rows(x, "path=?", (str(f),)))
    assert row["status"] == "modified_since_preview"
    assert f.read_bytes() == b"changed"


def test_disk_full_stops_cleanly(eng: Engine, tmp_path: Path,
                                 monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fsops, "same_volume", lambda a, b: False)
    cfg = small_tree(tmp_path)
    before = snapshot_tree(tmp_path / "src")
    run, _ = eng.preview(cfg)
    calls = {"n": 0}

    def full(point: str, path: str) -> None:
        if point == "write_block":
            calls["n"] += 1
            if calls["n"] == 3:
                raise OSError(errno.ENOSPC, "No space left on device")

    fsops.set_fault_hook(full)
    try:
        x = eng.execute(run, cfg, Mode.MOVE)
    finally:
        fsops.set_fault_hook(None)
    info = eng.run(x)
    assert info is not None and info.state == RunState.INTERRUPTED
    assert not list((tmp_path / "dst").rglob("*.trieur-part"))
    assert sorted(hashes(snapshot_tree(tmp_path / "dst"))
                  + hashes(snapshot_tree(tmp_path / "src"))) == hashes(before)
    # after "freeing space", resume finishes the job
    eng.resume(x, retry_failed=True)
    assert eng.run(x).state == RunState.COMPLETED  # type: ignore[union-attr]


@pytest.mark.skipif(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                    reason="POSIX permissions not enforced (Windows or root)")
def test_permission_denied_on_source_delete(eng: Engine, tmp_path: Path,
                                            monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = small_tree(tmp_path)
    monkeypatch.setattr(fsops, "same_volume", lambda a, b: False)
    run, _ = eng.preview(cfg)
    locked = tmp_path / "src" / "b"
    locked.chmod(0o555)
    try:
        x = eng.execute(run, cfg, Mode.MOVE)
    finally:
        locked.chmod(0o755)
    rows = list(eng.store.item_rows(x, "path LIKE ?", (str(locked) + "%",)))
    assert rows and all(r["status"] == "failed" for r in rows if r["action"] == "transfer")
    for r in rows:
        assert os.path.exists(r["path"])  # source kept
        if r["action"] == "transfer":
            assert os.path.exists(r["dest_path"])  # verified copy kept


def test_permission_denied_simulated(eng: Engine, tmp_path: Path,
                                     monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = small_tree(tmp_path)
    monkeypatch.setattr(fsops, "same_volume", lambda a, b: False)
    before = snapshot_tree(tmp_path / "src")
    run, _ = eng.preview(cfg)

    def deny(point: str, path: str) -> None:
        if point == "before_delete":
            raise PermissionError(errno.EACCES, "Permission denied")

    fsops.set_fault_hook(deny)
    try:
        x = eng.execute(run, cfg, Mode.MOVE)
    finally:
        fsops.set_fault_hook(None)
    assert snapshot_tree(tmp_path / "src") == before
    assert all(r["status"] == "failed" for r in eng.store.item_rows(x, "action='transfer'"))


def test_pause_and_cancel(eng: Engine, tmp_path: Path) -> None:
    import threading
    import time

    from trieur.core.events import ControlToken

    cfg = small_tree(tmp_path)
    run, _ = eng.preview(cfg)
    token = ControlToken()
    token.pause()
    result: dict[str, str] = {}

    def work() -> None:
        result["run"] = eng.execute(run, cfg, Mode.COPY, token)

    t = threading.Thread(target=work)
    t.start()
    time.sleep(0.6)
    assert not (tmp_path / "dst").exists() or not any((tmp_path / "dst").rglob("*.jpg"))
    token.cancel()
    t.join(30)
    info = eng.run(result["run"])
    assert info is not None and info.state == RunState.CANCELLED
    # resuming a cancelled run completes it
    eng.resume(result["run"])
    assert eng.run(result["run"]).state == RunState.COMPLETED  # type: ignore[union-attr]


def test_test_mode_guard_refuses_outside_tmp() -> None:
    with pytest.raises(fsops.SafetyError):
        fsops.rename_no_replace("/definitely/not/tmp/a", "/definitely/not/tmp/b")
    with pytest.raises(fsops.SafetyError):
        fsops.remove_temp("/tmp/not-a-part-file.jpg")


def test_delete_requires_proof(tmp_path: Path) -> None:
    a, b = tmp_path / "a.jpg", tmp_path / "b.jpg"
    a.write_bytes(b"x")
    b.write_bytes(b"x")
    h = hashlib.sha256(b"x").hexdigest()
    st = a.stat()
    bad = fsops.VerificationProof(str(a), str(b), h, "", 1, st.st_mtime_ns, "r/1")
    with pytest.raises(fsops.SafetyError):
        fsops.delete_verified_source(bad, lambda p: True)
    good = fsops.VerificationProof(str(a), str(b), h, h, 1, st.st_mtime_ns, "r/1")
    with pytest.raises(fsops.SafetyError):
        fsops.delete_verified_source(good, lambda p: False)
    fsops.delete_verified_source(good, lambda p: True)
    assert not a.exists() and b.exists()


def test_rename_no_replace(tmp_path: Path) -> None:
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_bytes(b"1")
    b.write_bytes(b"2")
    with pytest.raises(fsops.DestinationExists):
        fsops.rename_no_replace(str(a), str(b))
    assert b.read_bytes() == b"2" and a.exists()
    fsops.rename_no_replace(str(a), str(tmp_path / "c"))
    assert not a.exists() and (tmp_path / "c").read_bytes() == b"1"


def test_undo_skips_modified_and_occupied(eng: Engine, tmp_path: Path) -> None:
    cfg = small_tree(tmp_path)
    run, _ = eng.preview(cfg)
    x = eng.execute(run, cfg, Mode.MOVE)
    dests = planned_dests(eng, run)
    items = sorted(dests.items())
    (src1, dst1), (src2, dst2) = items[0], items[1]
    Path(dst1).write_bytes(b"edited after the move")
    Path(src2).parent.mkdir(parents=True, exist_ok=True)
    Path(src2).write_bytes(b"reappeared")
    u = eng.undo(x)
    assert Path(dst1).read_bytes() == b"edited after the move"
    assert not Path(src1).exists()
    assert Path(src2).read_bytes() == b"reappeared"
    assert Path(dst2).exists()
    assert json.loads(eng.run(u).totals_json)["failed"] == 2  # type: ignore[union-attr]


CRASH_POINTS = [
    ("journal_COPYING", 2), ("after_temp_write", 2), ("before_finalize", 2),
    ("journal_COPIED_VERIFIED", 2), ("before_delete", 2), ("journal_DONE", 2),
]
SAME_VOLUME_POINTS = [("journal_MOVING", 2), ("before_rename", 2), ("journal_DONE", 3)]


def _crash_and_resume(tmp_path: Path, point: str, nth: int, mode: Mode,
                      cross_volume: bool) -> None:
    cfg = small_tree(tmp_path)
    before = snapshot_tree(tmp_path / "src")
    eng = Engine(tmp_path / "state", pool_factory=no_exiftool)  # type: ignore[arg-type]
    run, stats = eng.preview(cfg)
    dests = planned_dests(eng, run)
    eng.close()
    cfg_path = tmp_path / "cfg.json"
    cfg_path.write_text(cfg.to_json(), encoding="utf-8")
    env = dict(os.environ, TRIEUR_TEST_MODE="1", TRIEUR_CRASH_AT=f"{point}:{nth}",
               PYTHONPATH=str(ROOT) + os.pathsep + str(ROOT / "src"))
    if cross_volume:
        env["TRIEUR_TEST_CROSS_VOLUME"] = "1"
    proc = subprocess.run(
        [sys.executable, "-c",
         "import os, sys\n"
         "from trieur.core import fsops\n"
         "if os.environ.get('TRIEUR_TEST_CROSS_VOLUME'):\n"
         "    fsops.same_volume = lambda a, b: False\n"
         "from tests.crash_runner import main\n"
         f"sys.argv = ['x', {str(tmp_path / 'state')!r}, {run!r}, {str(cfg_path)!r}, "
         f"{mode.value!r}]\n"
         "sys.exit(main())\n"],
        check=False, env=env, cwd=str(ROOT), capture_output=True, text=True,
        timeout=120)
    assert proc.returncode == 137, proc.stderr
    # invariant right after the crash: every original byte is somewhere
    mid = sorted(hashes(snapshot_tree(tmp_path / "src"))
                 + [h for k, h in ((k, v[2]) for k, v in snapshot_tree(tmp_path / "dst").items())
                    if not k.endswith(".trieur-part")])
    for h in hashes(before):
        assert h in mid
    eng = Engine(tmp_path / "state", pool_factory=no_exiftool)  # type: ignore[arg-type]
    try:
        crashed = eng.mark_crashed_runs()
        assert len(crashed) == 1
        if cross_volume:
            fsops_same = fsops.same_volume
            fsops.same_volume = lambda a, b: False  # type: ignore[assignment]
        try:
            eng.resume(crashed[0].run_id)
        finally:
            if cross_volume:
                fsops.same_volume = fsops_same  # type: ignore[assignment]
        info = eng.run(crashed[0].run_id)
        assert info is not None and info.state == RunState.COMPLETED, info
        assert not list((tmp_path / "dst").rglob("*.trieur-part"))
        for src, dst in dests.items():
            assert Path(dst).exists(), dst
            if mode == Mode.MOVE:
                assert not Path(src).exists(), src
        final = snapshot_tree(tmp_path / "src")
        final_dst = snapshot_tree(tmp_path / "dst")
        if mode == Mode.COPY:
            assert final == before
            assert len(final_dst) == stats.to_transfer
        else:
            assert sorted(hashes(final) + hashes(final_dst)) == hashes(before)
        entries = [json.loads(line) for line in
                   (Path(info.report_dir) / "manifest.jsonl").read_text().splitlines() if line]
        assert len({e["item_id"] for e in entries if e["type"] == "file"}) == stats.to_transfer
        if mode == Mode.MOVE:
            eng.undo(info.run_id)
            assert snapshot_tree(tmp_path / "src") == before
    finally:
        eng.close()


@pytest.mark.parametrize("point, nth", CRASH_POINTS)
def test_crash_resume_move_cross_volume(tmp_path: Path, point: str, nth: int) -> None:
    _crash_and_resume(tmp_path, point, nth, Mode.MOVE, cross_volume=True)


@pytest.mark.parametrize("point, nth", [p for p in CRASH_POINTS if p[0] != "before_delete"])
def test_crash_resume_copy(tmp_path: Path, point: str, nth: int) -> None:
    _crash_and_resume(tmp_path, point, nth, Mode.COPY, cross_volume=False)


@pytest.mark.parametrize("point, nth", SAME_VOLUME_POINTS)
def test_crash_resume_move_same_volume(tmp_path: Path, point: str, nth: int) -> None:
    _crash_and_resume(tmp_path, point, nth, Mode.MOVE, cross_volume=False)


def test_close_run_cleans_temps_only(tmp_path: Path) -> None:
    cfg = small_tree(tmp_path)
    before = snapshot_tree(tmp_path / "src")
    eng = Engine(tmp_path / "state", pool_factory=no_exiftool)  # type: ignore[arg-type]
    run, _ = eng.preview(cfg)
    eng.close()
    cfg_path = tmp_path / "cfg.json"
    cfg_path.write_text(cfg.to_json(), encoding="utf-8")
    env = dict(os.environ, TRIEUR_TEST_MODE="1", TRIEUR_CRASH_AT="after_temp_write:2",
               PYTHONPATH=str(ROOT) + os.pathsep + str(ROOT / "src"))
    subprocess.run([sys.executable, "-m", "tests.crash_runner", str(tmp_path / "state"), run,
                    str(cfg_path), "copy"], check=False, env=env, cwd=str(ROOT), timeout=120,
                   capture_output=True)
    assert list((tmp_path / "dst").rglob("*.trieur-part"))
    eng = Engine(tmp_path / "state", pool_factory=no_exiftool)  # type: ignore[arg-type]
    crashed = eng.mark_crashed_runs()
    assert eng.close_run(crashed[0].run_id) == 1
    assert not list((tmp_path / "dst").rglob("*.trieur-part"))
    assert snapshot_tree(tmp_path / "src") == before
    assert eng.run(crashed[0].run_id).state == RunState.CLOSED  # type: ignore[union-attr]
    with pytest.raises(ExecutionRefused):
        eng.resume(crashed[0].run_id)
    eng.close()


def test_insufficient_space(eng: Engine, tmp_path: Path) -> None:
    cfg = small_tree(tmp_path).copy(free_space_margin_bytes=1 << 62)
    run, _ = eng.preview(cfg)
    from trieur.core.api import InsufficientSpace

    with pytest.raises(InsufficientSpace):
        eng.execute(run, cfg, Mode.COPY)
    assert not (tmp_path / "dst").exists()


def test_standard_dataset_copy_and_move(engine: Engine, standard: Path) -> None:
    cfg = make_config(standard)
    src_before = snapshot_tree(standard / "src")
    dst_before = snapshot_tree(standard / "dst")
    run, _ = engine.preview(cfg)
    dests = planned_dests(engine, run)
    engine.execute(run, cfg, Mode.COPY)
    assert snapshot_tree(standard / "src") == src_before
    for k, v in dst_before.items():  # pre-existing destination files untouched
        assert snapshot_tree(standard / "dst")[k] == v
    for s, d in dests.items():
        assert Path(d).read_bytes() == Path(s).read_bytes()
    _, stats2 = engine.preview(cfg)
    assert stats2.to_transfer == 0


def test_lost_drive_interrupts_and_resumes(eng: Engine, tmp_path: Path,
                                           monkeypatch: pytest.MonkeyPatch) -> None:
    """A drive that disappears mid-run stops the run (no cascade of failures)."""
    from trieur.core import executor as ex

    monkeypatch.setattr(fsops, "same_volume", lambda a, b: False)
    cfg = small_tree(tmp_path)
    before = snapshot_tree(tmp_path / "src")
    run, _ = eng.preview(cfg)
    fake_root = str(tmp_path / "drive")
    monkeypatch.setattr(ex, "volume_root", lambda p: fake_root)
    os.mkdir(fake_root)
    calls = {"n": 0}

    def unplug(point: str, path: str) -> None:
        if point == "write_block":
            calls["n"] += 1
            if calls["n"] == 3:
                os.rmdir(fake_root)
                raise OSError(errno.EIO, "Device not ready")

    fsops.set_fault_hook(unplug)
    try:
        x = eng.execute(run, cfg, Mode.MOVE)
    finally:
        fsops.set_fault_hook(None)
    info = eng.run(x)
    assert info is not None and info.state == RunState.INTERRUPTED
    assert not list(eng.store.item_rows(x, "status='failed'"))
    os.mkdir(fake_root)  # drive plugged back in
    eng.resume(x)
    assert eng.run(x).state == RunState.COMPLETED  # type: ignore[union-attr]
    assert not list((tmp_path / "dst").rglob("*.trieur-part"))
    assert sorted(hashes(snapshot_tree(tmp_path / "dst"))
                  + hashes(snapshot_tree(tmp_path / "src"))) == hashes(before)
