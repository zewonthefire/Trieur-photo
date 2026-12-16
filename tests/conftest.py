"""Shared fixtures. Every test runs in test mode, inside temporary folders only."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

os.environ["TRIEUR_TEST_MODE"] = "1"
os.environ["TRIEUR_LANG"] = "fr"  # CLI tests read French output

from tests.datasets import builder
from tests.datasets.meta_writer import exiftool_path
from trieur.core.api import Engine
from trieur.core.config import Config

HAS_EXIFTOOL = exiftool_path() is not None
HAS_FFMPEG = shutil.which("ffmpeg") is not None

needs_exiftool = pytest.mark.skipif(not HAS_EXIFTOOL, reason="ExifTool not installed")
needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")


@pytest.fixture(autouse=True)
def _isolated_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRIEUR_TEST_MODE", "1")
    monkeypatch.setenv("TRIEUR_DATA_DIR", str(tmp_path / "_appdata"))


@pytest.fixture
def engine(tmp_path: Path):  # type: ignore[no-untyped-def]
    e = Engine(tmp_path / "state")
    yield e
    e.close()


def make_config(root: Path, **kw: object) -> Config:
    cfg = Config(sources=[str(root / "src")], destination=str(root / "dst"),
                 video_timezone=builder.VIDEO_TZ, free_space_margin_bytes=0,
                 excluded_dirs=[str(root / "src" / builder.STANDARD_EXCLUDED_DIR)],
                 exclude_patterns=list(builder.STANDARD_PATTERNS))
    return cfg.copy(**kw)


@pytest.fixture(scope="session")
def standard_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The standard dataset, built once per session; tests copy it."""
    if not (HAS_EXIFTOOL and HAS_FFMPEG):
        pytest.skip("ExifTool and ffmpeg are needed for the standard dataset")
    root = tmp_path_factory.mktemp("standard")
    builder.build_dataset(root, builder.standard_spec())
    return root


@pytest.fixture
def standard(standard_template: Path, tmp_path: Path) -> Path:
    root = tmp_path / "ds"
    shutil.copytree(standard_template, root, copy_function=shutil.copy2)
    return root


@pytest.fixture(autouse=True)
def _french_interface():  # type: ignore[no-untyped-def]
    """Tests expect French texts; a test that switches language must not leak it."""
    from trieur import i18n

    i18n.set_language("fr")
    yield
    i18n.set_language("fr")
