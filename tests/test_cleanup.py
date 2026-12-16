"""Removal of the folders left empty by a sort (clutter files such as desktop.ini ignored)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from trieur.core.api import Engine
from trieur.core.cleanup import EmptyDir, find_empty_dirs, remove_empty_dirs
from trieur.core.config import Config
from trieur.core.models import Mode


def _cfg(tmp_path: Path, **kw: object) -> Config:
    return Config(sources=[str(tmp_path / "src")], destination=str(tmp_path / "dst"),
                  free_space_margin_bytes=0).copy(**kw)


def _mk(root: Path, rel: str, data: bytes = b"x") -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def _rel(dirs: list[EmptyDir], root: Path) -> set[str]:
    return {Path(d.path).relative_to(root).as_posix() for d in dirs}


def test_finds_only_really_empty_folders(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _mk(src, "a/desktop.ini")
    _mk(src, "a/Thumbs.db")
    (src / "a" / "b" / "c").mkdir(parents=True)          # nested empty
    _mk(src, "keep/IMG_0001.jpg")                         # media keeps a folder
    _mk(src, "keep2/notes.txt")                           # any other file keeps it
    _mk(src, "keep3/photo.xmp")                           # sidecars are never clutter
    _mk(src, "mixed/desktop.ini")
    _mk(src, "mixed/sub/IMG_0002.jpg")                    # non-empty child keeps parent
    (src / "excluded" / "empty").mkdir(parents=True)
    cfg = _cfg(tmp_path, excluded_dirs=[str(src / "excluded")])
    found = find_empty_dirs(cfg)
    assert _rel(found, src) == {"a", "a/b", "a/b/c"}
    a = next(d for d in found if d.path.endswith(os.sep + "a"))
    assert set(a.junk) == {"desktop.ini", "Thumbs.db"}
    # deepest first
    order = [Path(d.path).relative_to(src).as_posix() for d in found]
    assert order.index("a/b/c") < order.index("a/b") < order.index("a")
    assert str(src) not in {d.path for d in found}  # a source root is never removed


def test_removal_rechecks_each_folder(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _mk(src, "a/desktop.ini")
    (src / "b").mkdir(parents=True)
    (src / "c").mkdir(parents=True)
    cfg = _cfg(tmp_path)
    found = find_empty_dirs(cfg)
    assert _rel(found, src) == {"a", "b", "c"}
    _mk(src, "b/IMG_new.jpg")                             # appeared after the search
    _mk(src, "c/desktop.ini")                             # clutter not listed at search time
    res = remove_empty_dirs(cfg, found)
    assert {Path(d.path).name for d in res.removed} == {"a"}
    assert not (src / "a").exists()
    assert (src / "b" / "IMG_new.jpg").exists()
    assert (src / "c" / "desktop.ini").exists()
    assert {Path(p).name for p, _ in res.kept} == {"b", "c"}


@pytest.mark.skipif(os.name == "nt", reason="POSIX read-only file semantics")
def test_read_only_clutter_is_removed(tmp_path: Path) -> None:
    src = tmp_path / "src"
    ini = _mk(src, "a/desktop.ini")
    ini.chmod(0o444)
    res = remove_empty_dirs(_cfg(tmp_path), find_empty_dirs(_cfg(tmp_path)))
    assert len(res.removed) == 1 and not (src / "a").exists()


def test_destination_tree_untouched_unless_in_place(tmp_path: Path) -> None:
    src = tmp_path / "src"
    (src / "sorted" / "2020" / "empty").mkdir(parents=True)
    (src / "old").mkdir(parents=True)
    cfg = Config(sources=[str(src)], destination=str(src / "sorted"))
    assert _rel(find_empty_dirs(cfg), src) == {"old"}
    in_place = Config(sources=[str(src)], destination=str(src))
    assert _rel(find_empty_dirs(in_place), src) == {"old", "sorted", "sorted/2020",
                                                    "sorted/2020/empty"}


def test_links_are_not_followed_nor_removed(tmp_path: Path) -> None:
    src = tmp_path / "src"
    target = tmp_path / "elsewhere"
    target.mkdir()
    (src / "a").mkdir(parents=True)
    try:
        os.symlink(target, src / "a" / "link", target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    if not os.path.lexists(src / "a" / "link"):
        pytest.skip("symlink reported created but missing (Wine)")
    assert find_empty_dirs(_cfg(tmp_path)) == []
    assert target.exists()


def test_after_move_engine_cleans_and_logs(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _mk(src, "trip/IMG_20200101_100000.jpg", b"a")
    _mk(src, "trip/desktop.ini", b"[.ShellClassInfo]")
    _mk(src, "trip/day2/IMG_20200102_100000.jpg", b"b")
    eng = Engine(tmp_path / "state", pool_factory=lambda c: None)
    try:
        cfg = _cfg(tmp_path)
        run, _ = eng.preview(cfg)
        x = eng.execute(run, cfg, Mode.MOVE)
        found = eng.find_empty_dirs(cfg)
        assert _rel(found, src) == {"trip", "trip/day2"}
        res = eng.remove_empty_dirs(cfg, found)
        assert len(res.removed) == 2 and not (src / "trip").exists() and src.exists()
        assert Path(res.log_path).read_text(encoding="utf-8").count(str(src / "trip")) >= 2
        assert (tmp_path / "dst" / "2020" / "01" / "IMG_20200102_100000.jpg").exists()
        eng.undo(x)  # the removed folders are recreated by an undo
        assert (src / "trip" / "day2" / "IMG_20200102_100000.jpg").read_bytes() == b"b"
    finally:
        eng.close()
