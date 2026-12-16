"""Application-owned temporary folder for media read out of ZIP archives.

Only this module creates and removes files there, and it refuses any path outside
``<data>/gphotos/staging``. Nothing in it ever touches a user library or a Takeout
archive: entries are copied out, used (ExifTool, ffmpeg, recovery copy), then removed.
"""

from __future__ import annotations

import os
import shutil
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from trieur.core import paths
from trieur.core.config import data_dir
from trieur.gphotos.takeout import TakeoutSource


class StagingError(Exception):
    pass


def staging_root() -> Path:
    return data_dir() / "gphotos" / "staging"


def _guard(p: Path) -> None:
    root = staging_root().resolve()
    if not paths.is_within(str(p.resolve()), str(root)) or p.resolve() == root:
        raise StagingError(f"Chemin hors du dossier de transit : {p}")


def new_dir() -> Path:
    d = staging_root() / uuid.uuid4().hex
    d.mkdir(parents=True, exist_ok=False)
    return d


def remove_tree(d: Path) -> None:
    _guard(d)
    shutil.rmtree(d, ignore_errors=True)


def downloads_dir() -> Path:
    """Where the browser itself writes downloads (shared by all tabs of all sessions)."""
    d = staging_root() / "downloads"
    d.mkdir(parents=True, exist_ok=True)
    return d


def take_download(candidates: Callable[[], list[Path]], target: Path,
                  wait_s: float = 15.0) -> Path:
    """Copy the browser's finished download to *target* (in staging). *candidates* lists
    where it may be; the copy found is removed only if it lies in the staging root."""
    import time

    _guard(target)
    end = time.monotonic() + wait_s
    while True:
        src = next((c for c in candidates() if c.is_file()), None)
        if src is not None:
            break
        if time.monotonic() > end:
            raise StagingError(f"Téléchargement introuvable : {target.name}")
        time.sleep(0.2)
    with open(src, "rb") as f, open(target, "xb") as out:
        shutil.copyfileobj(f, out, 1 << 20)
    if paths.is_within(str(src), str(staging_root())):
        src.unlink(missing_ok=True)
    return target


def purge() -> int:
    """Remove leftovers of earlier sessions (crash). Returns the number of folders."""
    root = staging_root()
    if not root.is_dir():
        return 0
    n = 0
    for child in root.iterdir():
        if child.name == "downloads" and child.is_dir():
            for f in child.iterdir():  # the folder stays: open browsers write into it
                _guard(f)
                if f.is_file():
                    f.unlink(missing_ok=True)
            continue
        if child.is_dir():
            remove_tree(child)
            n += 1
        else:
            _guard(child)
            child.unlink(missing_ok=True)
    return n


def extract(source: TakeoutSource, inner_path: str, target_dir: Path, name: str) -> Path:
    """Copy one entry into *target_dir* (inside the staging root) without overwriting."""
    _guard(target_dir / "x")
    safe = paths.safe_component(name)
    dest = target_dir / safe
    i = 1
    while dest.exists():
        stem, ext = os.path.splitext(safe)
        dest = target_dir / f"{stem}_{i}{ext}"
        i += 1
    with source.open(inner_path) as src, open(dest, "xb") as out:
        shutil.copyfileobj(src, out, 1 << 20)
    return dest


@contextmanager
def materialize(source: TakeoutSource, inner_path: str) -> Iterator[str]:
    """A real file path for an entry: the file itself for a folder, a staged copy for a ZIP."""
    real = source.local_path(inner_path)
    if real is not None:
        yield real
        return
    d = new_dir()
    try:
        yield str(extract(source, inner_path, d, inner_path.rsplit("/", 1)[-1]))
    finally:
        remove_tree(d)
