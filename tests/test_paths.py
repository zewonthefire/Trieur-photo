"""Windows long paths, UNC, case-insensitive NFC comparison, reserved names."""

from __future__ import annotations

import unicodedata

import pytest

from trieur.core import paths


@pytest.mark.parametrize("raw, expected", [
    ("C:\\photos\\a.jpg", "\\\\?\\C:\\photos\\a.jpg"),
    ("C:/photos/sub/../a.jpg", "\\\\?\\C:\\photos\\a.jpg"),
    ("\\\\server\\share\\a.jpg", "\\\\?\\UNC\\server\\share\\a.jpg"),
    ("\\\\?\\C:\\already", "\\\\?\\C:\\already"),
    ("relative\\a.jpg", "relative\\a.jpg"),
])
def test_to_long(raw: str, expected: str) -> None:
    assert paths.to_long(raw, windows=True) == expected


def test_to_long_noop_off_windows() -> None:
    assert paths.to_long("/home/a", windows=False) == "/home/a"


def test_display_roundtrip() -> None:
    for p in ("C:\\x\\y.jpg", "\\\\srv\\share\\z.jpg"):
        assert paths.to_display(paths.to_long(p, windows=True)) == p


def test_long_path_over_260() -> None:
    p = "C:\\" + "\\".join(["dossier_très_long"] * 20) + "\\photo.jpg"
    assert len(p) > 260
    assert paths.to_long(p, windows=True).startswith("\\\\?\\C:\\")


def test_key_case_and_nfc() -> None:
    nfd = unicodedata.normalize("NFD", "C:\\Photos\\Été\\IMG.JPG")
    assert paths.key(nfd, windows=True) == paths.key("c:/photos/été/img.jpg", windows=True)
    assert paths.key("C:\\A\\", windows=True) == paths.key("c:\\a", windows=True)


def test_is_within() -> None:
    assert paths.is_within("C:\\photos\\sorted", "c:\\Photos", windows=True)
    assert paths.is_within("C:\\photos", "C:\\photos", windows=True)
    assert not paths.is_within("C:\\photos_sorted", "C:\\photos", windows=True)
    assert not paths.is_within("C:\\ph", "C:\\photos", windows=True)


@pytest.mark.parametrize("name, reserved", [
    ("CON", True), ("con.txt", True), ("LPT1", True), ("COM9.jpg", True),
    ("name.", True), ("name ", True), ("", True), ("CONSOLE.jpg", False), ("photo.jpg", False),
])
def test_reserved(name: str, reserved: bool) -> None:
    assert paths.is_reserved_name(name) is reserved


def test_safe_component() -> None:
    assert paths.safe_component("a:b?c") == "a_b_c"
    assert paths.safe_component("NUL") == "_NUL"
    assert paths.safe_component("trail. ") == "trail"


def test_numbered_name() -> None:
    assert paths.numbered_name("IMG_1234.jpg", 0) == "IMG_1234.jpg"
    assert paths.numbered_name("IMG_1234.jpg", 1) == "IMG_1234_001.jpg"
    assert paths.numbered_name("IMG_1234.jpg", 2) == "IMG_1234_002.jpg"
    assert paths.numbered_name("IMG_1234.jpg.xmp", 1, stem="IMG_1234") == "IMG_1234_001.jpg.xmp"
    assert paths.numbered_name("img_1234.xmp", 3, stem="IMG_1234") == "img_1234_003.xmp"
    assert paths.numbered_name(".hidden", 1) == ".hidden_001"


def test_split_name() -> None:
    assert paths.split_name("a.b.JPG") == ("a.b", ".JPG")
    assert paths.split_name("noext") == ("noext", "")
