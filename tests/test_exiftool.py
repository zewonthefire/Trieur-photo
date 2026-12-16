"""ExifTool driver: read-only whitelist, batches, bisection, crash recovery, cleanup."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from tests.conftest import needs_exiftool
from tests.datasets.meta_writer import write_tags
from trieur.core import exiftool as et
from trieur.core.exiftool import ExifToolPool, UnsafeCommand, assert_read_only, build_read_args


@pytest.mark.parametrize("args", [
    ["-DateTimeOriginal=2020:01:01 00:00:00"], ["-overwrite_original"], ["-tagsFromFile", "x"],
    ["-o", "out.jpg"], ["-all="], ["-XMP:all<EXIF:all"], ["-DateTimeOriginal+=1"],
    ["-geotag", "track.gpx"], ["-w", "txt"], ["-config", "evil.cfg"], ["-if", "1"],
    ["-delete_original!"], ["-Comment-=x"], ["-api", "Something=1"], ["-unknownoption"],
])
def test_write_options_are_refused(args: list[str]) -> None:
    with pytest.raises(UnsafeCommand):
        assert_read_only(args)


def test_read_args_whitelisted_and_absolute_paths_only() -> None:
    args = build_read_args([os.path.abspath("a.jpg")])
    assert "-json" in args and "-G1" in args
    with pytest.raises(UnsafeCommand):
        build_read_args(["relative.jpg"])
    with pytest.raises(UnsafeCommand):
        build_read_args([os.path.abspath("a\nb.jpg")])


def test_module_exposes_no_write_entry_point() -> None:
    public = [n for n in dir(et) if not n.startswith("_")]
    assert not [n for n in public if "write" in n.lower() or "set_tag" in n.lower()]


def _jpeg(p: Path, seed: int = 0) -> Path:
    from PIL import Image

    Image.new("RGB", (8, 8), (seed, 0, 0)).save(p)
    return p


@needs_exiftool
def test_reads_batches_and_isolates_bad_files(tmp_path: Path) -> None:
    good = []
    for i in range(7):
        p = _jpeg(tmp_path / f"ok_{i}.jpg", i)
        write_tags(p, {"DateTimeOriginal": f"2020:01:0{i + 1} 10:00:00"})
        good.append(str(p))
    empty = tmp_path / "empty.jpg"
    empty.write_bytes(b"")
    fake = tmp_path / "fake.jpg"
    fake.write_text("hello")
    trunc = tmp_path / "trunc.jpg"
    trunc.write_bytes(Path(good[0]).read_bytes()[:40])
    files = [*good, str(empty), str(fake), str(trunc), str(tmp_path / "missing.jpg")]
    with ExifToolPool(workers=2, batch_size=3) as pool:
        res = {r.path: r for r in pool.read(files)}
        assert pool.calls == 4
    assert len(res) == len(files)
    for i, g in enumerate(good):
        assert res[g].tags is not None
        assert res[g].tags["ExifIFD:DateTimeOriginal"] == f"2020:01:0{i + 1} 10:00:00"
    assert res[str(tmp_path / "missing.jpg")].tags is None
    assert res[str(empty)].error


@needs_exiftool
def test_unicode_paths(tmp_path: Path) -> None:
    p = _jpeg(tmp_path / "été 写真 фото 📷.jpg")
    write_tags(p, {"DateTimeOriginal": "2021:02:03 04:05:06"})
    with ExifToolPool(workers=1) as pool:
        (r,) = list(pool.read([str(p)]))
    assert r.tags is not None and r.tags["ExifIFD:DateTimeOriginal"] == "2021:02:03 04:05:06"


@needs_exiftool
def test_killed_process_is_restarted(tmp_path: Path) -> None:
    files = [str(_jpeg(tmp_path / f"{i}.jpg", i)) for i in range(6)]
    pool = ExifToolPool(workers=1, batch_size=2)
    try:
        first = list(pool.read(files[:2]))
        assert all(r.tags is not None for r in first)
        for pid in pool.pids():
            os.kill(pid, 9)
        again = list(pool.read(files))
        assert len(again) == 6 and all(r.tags is not None for r in again)
    finally:
        pool.close()


@needs_exiftool
def test_timeout_bisects_to_the_faulty_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                             ) -> None:
    files = [str(_jpeg(tmp_path / f"{i}.jpg", i)) for i in range(4)]
    bad = files[2]
    real = et.ExifToolProcess.execute

    def slow(self, args, timeout):  # type: ignore[no-untyped-def]
        if bad in args:
            raise et.BatchFailed("délai dépassé")
        return real(self, args, timeout)

    monkeypatch.setattr(et.ExifToolProcess, "execute", slow)
    with ExifToolPool(workers=1, batch_size=4) as pool:
        res = {r.path: r for r in pool.read(files)}
    assert res[bad].tags is None and "délai" in res[bad].error
    assert all(res[f].tags is not None for f in files if f != bad)


@needs_exiftool
def test_no_process_survives(tmp_path: Path) -> None:
    files = [str(_jpeg(tmp_path / f"{i}.jpg", i)) for i in range(4)]
    pool = ExifToolPool(workers=2, batch_size=1)
    list(pool.read(files))
    pids = pool.pids()
    assert pids
    pool.close()
    for pid in pids:
        if os.name == "nt":  # pragma: no cover
            continue
        try:
            os.kill(pid, 0)
            alive = not _is_zombie(pid)
        except ProcessLookupError:
            alive = False
        assert not alive, pid


def _is_zombie(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().split()[2] == "Z"
    except OSError:
        return True


@needs_exiftool
def test_cancel_between_batches(tmp_path: Path) -> None:
    from trieur.core.events import Cancelled, ControlToken

    files = [str(_jpeg(tmp_path / f"{i}.jpg", i)) for i in range(4)]
    t = ControlToken()
    t.cancel()
    with ExifToolPool(workers=1, batch_size=1) as pool, pytest.raises(Cancelled):
        list(pool.read(files, t))


def test_locate_prefers_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = tmp_path / "exiftool"
    fake.write_text("#!/bin/sh\n")
    monkeypatch.setenv("TRIEUR_EXIFTOOL", str(fake))
    assert et.locate_exiftool() == str(fake)
