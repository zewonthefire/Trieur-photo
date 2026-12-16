"""Thumbnails (256 px, PNG) generated on demand and cached on disk by content key.

Never computed during the analysis. The cache lives in the application data folder;
it can be deleted at any time.
"""

from __future__ import annotations

import hashlib
import io
import shutil
import subprocess
from pathlib import Path
from typing import IO

from trieur.core import paths
from trieur.core.config import data_dir
from trieur.gphotos import imaging
from trieur.gphotos.models import is_video_ext

SIZE = 256


def cache_dir() -> Path:
    return data_dir() / "gphotos" / "thumbs"


def _cached(key: str) -> Path:
    return cache_dir() / key[:2] / f"{key}.png"


def _render(stream: IO[bytes] | str, size: int) -> bytes:
    image_mod = imaging._pil()  # shared lazy import
    from PIL import ImageOps

    with image_mod.open(stream) as img:
        img.draft("RGB", (size * 2, size * 2))
        oriented = ImageOps.exif_transpose(img) or img
        rgb = oriented.convert("RGB")
        rgb.thumbnail((size, size))
        buf = io.BytesIO()
        rgb.save(buf, "PNG")
        return buf.getvalue()


def _video_frame(path: str, size: int) -> bytes | None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return None
    try:
        proc = subprocess.run(
            [ffmpeg, "-v", "error", "-ss", "1", "-i", path, "-frames:v", "1", "-vf",
             f"scale='min({size},iw)':-2", "-f", "image2pipe", "-vcodec", "png", "-"],
            capture_output=True, timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout if proc.returncode == 0 and proc.stdout else None


def thumbnail(key: str, opener: IO[bytes] | str, ext: str, size: int = SIZE) -> bytes | None:
    """PNG bytes for the media identified by *key* (its SHA-256 or a stable id)."""
    if not key:
        key = hashlib.sha256(str(opener).encode()).hexdigest()
    target = _cached(f"{key}-{size}")
    if target.exists():
        return target.read_bytes()
    data: bytes | None
    try:
        if is_video_ext(ext):
            data = _video_frame(opener, size) if isinstance(opener, str) else None
        elif imaging.decodable(ext):
            data = _render(opener, size)
        else:
            data = None
    except Exception:  # noqa: BLE001 - unreadable media: no thumbnail
        data = None
    if data:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return data


def local_thumbnail(path: str, sha256: str, size: int = SIZE) -> bytes | None:
    return thumbnail(sha256 or hashlib.sha256(paths.key(path).encode()).hexdigest(),
                     paths.fs(path), paths.split_name(path)[1].lower(), size)
