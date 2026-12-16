"""Sorting in place: the destination is the source folder itself."""

from __future__ import annotations

import hashlib
from pathlib import Path

from trieur.core.api import Engine
from trieur.core.config import Config, validate
from trieur.core.models import Mode


def _hashes(root: Path) -> list[str]:
    return sorted(hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in root.rglob("*") if p.is_file())


def _tree(src: Path) -> None:
    (src / "2020" / "01").mkdir(parents=True)
    (src / "misc").mkdir()
    (src / "2020" / "01" / "IMG_20200115_100000.jpg").write_bytes(b"in place")
    (src / "misc" / "IMG_20210203_100000.jpg").write_bytes(b"to sort")
    (src / "misc" / "IMG_20200115_100000.jpg").write_bytes(b"same name, other content")
    (src / "misc" / "copy.jpg").write_bytes(b"in place")  # identical to the sorted one


def _actions(eng: Engine, run: str, src: Path) -> dict[str, tuple[str, str]]:
    return {Path(r["path"]).relative_to(src).as_posix(): (r["action"], r["dest_path"])
            for r in eng.store.item_rows(run, "1=1")}


def test_in_place_sort_move_and_undo(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _tree(src)
    before = _hashes(src)
    cfg = Config(sources=[str(src)], destination=str(src), free_space_margin_bytes=0)
    assert cfg.in_place
    v = validate(cfg)
    assert v.ok, v.errors
    assert any("sur place" in w for w in v.warnings)

    eng = Engine(tmp_path / "state", pool_factory=lambda c: None)
    try:
        run, stats = eng.preview(cfg)
        acts = _actions(eng, run, src)
        assert acts["2020/01/IMG_20200115_100000.jpg"][0] == "skip_in_place"
        assert acts["misc/copy.jpg"][0] == "skip_duplicate"
        assert acts["misc/IMG_20210203_100000.jpg"] == (
            "transfer", str(src / "2021" / "02" / "IMG_20210203_100000.jpg"))
        assert acts["misc/IMG_20200115_100000.jpg"] == (
            "transfer", str(src / "2020" / "01" / "IMG_20200115_100000_001.jpg"))
        assert stats.to_transfer == 2

        x = eng.execute(run, cfg, Mode.MOVE)
        assert (src / "2020" / "01" / "IMG_20200115_100000.jpg").read_bytes() == b"in place"
        assert (src / "2020" / "01" / "IMG_20200115_100000_001.jpg").read_bytes() \
            == b"same name, other content"
        assert (src / "2021" / "02" / "IMG_20210203_100000.jpg").exists()
        assert (src / "misc" / "copy.jpg").exists()  # duplicates are never deleted
        assert _hashes(src) == before

        # a second pass has nothing left to do
        _, stats2 = eng.preview(cfg)
        assert stats2.to_transfer == 0

        eng.undo(x)
        assert (src / "misc" / "IMG_20210203_100000.jpg").read_bytes() == b"to sort"
        assert (src / "misc" / "IMG_20200115_100000.jpg").exists()
        assert not (src / "2021").exists()
        assert _hashes(src) == before
    finally:
        eng.close()


def test_source_inside_destination_is_still_refused(tmp_path: Path) -> None:
    (tmp_path / "dst" / "src").mkdir(parents=True)
    cfg = Config(sources=[str(tmp_path / "dst" / "src")], destination=str(tmp_path / "dst"))
    assert not validate(cfg).ok
