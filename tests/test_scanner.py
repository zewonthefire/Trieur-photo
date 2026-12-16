"""Directory scan: exclusions, links, sidecars, Unicode, long paths, memory."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from trieur.core.config import Config
from trieur.core.models import MediaKind
from trieur.core.scanner import ExclusionRules, Scanner, attach_sidecars, walk_destination


def touch(p: Path, data: bytes = b"x") -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def scan_all(cfg: Config) -> tuple[Scanner, dict[str, object]]:
    sc = Scanner(cfg)
    out = {}
    for batch in sc.scan():
        for f in batch:
            out[f.path] = f
    return sc, out


def test_classification_and_exclusions(tmp_path: Path) -> None:
    src = tmp_path / "src"
    touch(src / "a" / "p.JPG")
    touch(src / "a" / "v.mp4")
    touch(src / "a" / "p.xmp")
    touch(src / "a" / "doc.txt")
    touch(src / "a" / "skip.tmp")
    touch(src / "excl" / "deep" / "x.jpg")
    touch(src / "b" / "MyCache" / "y.jpg")
    touch(src / "b" / ".thumbnails" / "t.jpg")
    touch(src / "b" / "z.jpg.trieur-part")
    touch(src / "$RECYCLE.BIN" / "r.jpg")
    cfg = Config(sources=[str(src)], destination=str(tmp_path / "dst"),
                 excluded_dirs=[str(src / "EXCL")],
                 exclude_patterns=["*cache*", ".thumbnails", "*.mp4"])
    sc, files = scan_all(cfg)
    names = sorted(os.path.relpath(p, src) for p in files)
    assert names == [os.path.join("a", "p.JPG"), os.path.join("a", "p.xmp")]
    assert files[str(src / "a" / "p.JPG")].kind == MediaKind.PHOTO  # type: ignore[attr-defined]
    listed = [os.path.relpath(d, src) for d in sc.listed_dirs]
    # excluded folders are pruned before being listed
    assert not any(d.startswith(("excl", os.path.join("b", "MyCache"), "$RECYCLE")) for d in listed)


def test_destination_inside_source_not_listed(tmp_path: Path) -> None:
    src = tmp_path / "src"
    touch(src / "a.jpg")
    touch(src / "sorted" / "2020" / "b.jpg")
    cfg = Config(sources=[str(src)], destination=str(src / "sorted"))
    sc, files = scan_all(cfg)
    assert list(files) == [str(src / "a.jpg")]
    assert str(src / "sorted") not in sc.listed_dirs


def test_overlapping_sources_scanned_once(tmp_path: Path) -> None:
    src = tmp_path / "src"
    touch(src / "a" / "1.jpg")
    cfg = Config(sources=[str(src), str(src / "a")], destination=str(tmp_path / "d"))
    _, files = scan_all(cfg)
    assert len(files) == 1


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_symlinks_not_followed_by_default(tmp_path: Path) -> None:
    src = tmp_path / "src"
    other = tmp_path / "other"
    touch(other / "o.jpg")
    touch(src / "real.jpg")
    src.joinpath("link").symlink_to(other, target_is_directory=True)
    src.joinpath("loop").symlink_to(src, target_is_directory=True)
    src.joinpath("filelink.jpg").symlink_to(src / "real.jpg")
    cfg = Config(sources=[str(src)], destination=str(tmp_path / "d"))
    sc, files = scan_all(cfg)
    assert list(files) == [str(src / "real.jpg")]
    assert sc.stats.links_skipped == 3
    # followed on request, without infinite loop
    _, files2 = scan_all(cfg.copy(follow_links=True))
    assert str(src / "link" / "o.jpg") in files2


@pytest.mark.skipif(sys.platform != "win32", reason="NTFS junctions")
def test_junction_not_followed(tmp_path: Path) -> None:  # pragma: no cover - Windows CI
    import _winapi

    src = tmp_path / "src"
    other = tmp_path / "other"
    touch(other / "o.jpg")
    touch(src / "real.jpg")
    try:
        _winapi.CreateJunction(str(other), str(src / "junction"))
    except OSError as exc:  # e.g. Wine
        pytest.skip(f"junctions unsupported here: {exc}")
    _, files = scan_all(Config(sources=[str(src)], destination=str(tmp_path / "d")))
    assert list(files) == [str(src / "real.jpg")]


def test_unicode_and_long_paths(tmp_path: Path) -> None:
    src = tmp_path / "src"
    names = ["été à Noël.jpg", "фото.jpg", "写真.jpg", "📷 emoji.jpg"]
    for n in names:
        touch(src / n)
    deep = src
    for i in range(12):
        deep = deep / f"un_dossier_assez_long_numero_{i:02d}"
    if sys.platform == "win32":
        from trieur.core import paths

        os.makedirs(paths.fs(str(deep)), exist_ok=True)
        with open(paths.fs(str(deep / "long.jpg")), "wb") as f:
            f.write(b"x")
    else:
        touch(deep / "long.jpg")
    assert len(str(deep / "long.jpg")) > 260
    _, files = scan_all(Config(sources=[str(src)], destination=str(tmp_path / "d")))
    assert len(files) == len(names) + 1


def test_sidecar_attachment() -> None:
    from trieur.core.models import ScannedFile

    def f(name: str, kind: MediaKind) -> ScannedFile:
        return ScannedFile(path=f"/d/{name}", size=1, mtime_ns=0, kind=kind,
                           ext=os.path.splitext(name)[1].lower())

    files = [f("A.CR2", MediaKind.PHOTO), f("A.JPG", MediaKind.PHOTO),
             f("a.xmp", MediaKind.SIDECAR),
             f("B.jpg", MediaKind.PHOTO), f("B.jpg.xmp", MediaKind.SIDECAR),
             f("C.aae", MediaKind.SIDECAR)]
    attach_sidecars(files)
    assert files[2].master == "/d/A.CR2"  # RAW preferred
    assert files[4].master == "/d/B.jpg"
    assert files[5].master is None


def test_rules_patterns() -> None:
    r = ExclusionRules.build([], ["*.tmp", ".thumbnails", "*/private/*", "IMG_*"])
    assert r.file_excluded("/x/a.tmp", "a.tmp", ".tmp")
    assert r.dir_excluded("/x/.thumbnails", ".thumbnails")
    assert r.dir_excluded("/x/private/y", "y")
    assert r.file_excluded("/x/IMG_1.jpg", "IMG_1.jpg", ".jpg")
    assert not r.file_excluded("/x/DSC.jpg", "DSC.jpg", ".jpg")


def test_unreadable_directory_is_reported(tmp_path: Path) -> None:
    cfg = Config(sources=[str(tmp_path / "missing")], destination=str(tmp_path / "d"))
    sc, files = scan_all(cfg)
    assert not files and sc.stats.issues


def test_walk_destination(tmp_path: Path) -> None:
    touch(tmp_path / "d" / "2020" / "01" / "a.jpg")
    touch(tmp_path / "d" / "b.jpg.trieur-part")
    assert [os.path.basename(p) for p, _, _ in walk_destination(str(tmp_path / "d"))] == ["a.jpg"]
    assert list(walk_destination(str(tmp_path / "none"))) == []


def test_pause_and_cancel(tmp_path: Path) -> None:
    from trieur.core.events import Cancelled, ControlToken

    for i in range(5):
        touch(tmp_path / "src" / f"d{i}" / "a.jpg")
    t = ControlToken()
    t.cancel()
    with pytest.raises(Cancelled):
        list(Scanner(Config(sources=[str(tmp_path / "src")],
                            destination=str(tmp_path / "x"))).scan(t))
