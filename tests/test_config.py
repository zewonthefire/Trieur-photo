"""Configuration validation, guard rails and fingerprint."""

from __future__ import annotations

from pathlib import Path

import pytest

from trieur.core.config import DEFAULT_DESTINATION, DEFAULT_SOURCE, Config, validate
from trieur.core.models import DuplicatePolicy, Hierarchy, Reliability


def test_defaults() -> None:
    c = Config()
    assert c.sources == [DEFAULT_SOURCE] == ["C:\\Photos"]
    assert c.destination == DEFAULT_DESTINATION == "C:\\Photos_sorted"
    assert c.hierarchy == Hierarchy.YEAR_MONTH
    assert c.duplicate_policy == DuplicatePolicy.SKIP_IDENTICAL
    assert c.min_reliability == Reliability.MEDIUM
    for ext in (".jpg", ".jpeg", ".png", ".heic", ".heif", ".tif", ".tiff", ".webp", ".avif",
                ".gif", ".cr2", ".cr3", ".nef", ".arw", ".raf", ".dng", ".orf", ".rw2"):
        assert ext in c.photo_extensions
    for ext in (".mp4", ".mov", ".avi", ".mkv", ".mts", ".m2ts", ".wmv"):
        assert ext in c.video_extensions


def test_in_place_allowed_but_destination_containing_source_refused(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    same = Config(sources=[str(tmp_path / "src")], destination=str(tmp_path / "src"))
    v = validate(same)
    assert v.ok and same.in_place and any("sur place" in w for w in v.warnings)
    assert str(tmp_path / "src") not in same.effective_exclusions()
    (tmp_path / "dst" / "inner").mkdir(parents=True)
    inside = Config(sources=[str(tmp_path / "dst" / "inner")], destination=str(tmp_path / "dst"))
    assert any("dans la destination" in e for e in validate(inside).errors)


def test_destination_inside_source_is_auto_excluded(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    c = Config(sources=[str(tmp_path / "src")], destination=str(tmp_path / "src" / "sorted"))
    v = validate(c)
    assert v.ok and v.auto_excluded == [str(tmp_path / "src" / "sorted")]
    assert str(tmp_path / "src" / "sorted") in c.effective_exclusions()


def test_missing_source_and_bad_values(tmp_path: Path) -> None:
    v = validate(Config(sources=[str(tmp_path / "nope")], destination=str(tmp_path / "d"),
                        min_year=1500, video_timezone="Mars/Olympus"))
    assert len(v.errors) == 3
    assert not validate(Config(sources=[], destination="")).ok


def test_fingerprint_stable_and_sensitive() -> None:
    base = Config(sources=["C:\\a"], destination="D:\\b")
    assert base.fingerprint() == Config(sources=["C:\\a"], destination="D:\\b").fingerprint()
    changes = [
        {"hierarchy": Hierarchy.YEAR_MONTH_DAY}, {"duplicate_policy": DuplicatePolicy.KEEP_ALL},
        {"destination": "D:\\c"}, {"sources": ["C:\\x"]}, {"excluded_dirs": ["C:\\a\\x"]},
        {"exclude_patterns": ["*cache*"]}, {"min_reliability": Reliability.LOW},
        {"min_year": 2000}, {"video_timezone": "Europe/Paris"}, {"month_language": "fr"},
        {"photo_extensions": [".jpg"]}, {"follow_links": True},
    ]
    seen = {base.fingerprint()}
    for ch in changes:
        fp = base.copy(**ch).fingerprint()
        assert fp not in seen, ch
        seen.add(fp)
    # cosmetic options do not invalidate the plan
    assert base.copy(exiftool_workers=3, csv_separator=",").fingerprint() == base.fingerprint()


def test_json_roundtrip(tmp_path: Path) -> None:
    c = Config(sources=["C:\\é"], hierarchy=Hierarchy.YEAR_MONTH_NAME,
               photo_extensions=["JPG", ".png"])
    assert c.photo_extensions == [".jpg", ".png"]
    p = tmp_path / "cfg" / "config.json"
    c.save(p)
    assert Config.load(p) == c
    p.write_text("{broken", encoding="utf-8")
    assert Config.load(p) == Config()


@pytest.mark.parametrize("lang, expected", [("en", "08 - August"), ("fr", "08 - Août")])
def test_month_folder(lang: str, expected: str) -> None:
    assert Config(month_language=lang).month_folder(8) == expected
