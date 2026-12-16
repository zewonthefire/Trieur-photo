"""Synthetic media and Google Takeout exports for the Google Photos tests."""

from __future__ import annotations

import io
import json
import zipfile
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from PIL import Image

PREFIX = "Takeout/Google Photos"


def image(seed: int, size: tuple[int, int] = (96, 72)) -> Image.Image:
    """A deterministic picture with structure (blocks), stable under resizing."""
    rng = np.random.default_rng(seed)
    small = rng.integers(0, 255, size=(6, 8, 3), dtype=np.uint8)
    img = Image.fromarray(small, "RGB").resize(size, Image.Resampling.BILINEAR)
    return img


def jpeg_bytes(seed: int, size: tuple[int, int] = (96, 72), quality: int = 92,
               date: str | None = "2021:05:04 10:11:12", model: str = "SynthCam",
               orientation: int | None = None) -> bytes:
    img = image(seed, size)
    exif = Image.Exif()
    if model:
        exif[272] = model
    if date:
        exif[306] = date
        exif.get_ifd(0x8769)[36867] = date
    if orientation:
        exif[0x0112] = orientation
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality, exif=exif.tobytes())
    return buf.getvalue()


def ts(date: str = "2021-05-04 10:11:12") -> int:
    return int(datetime.fromisoformat(date).replace(tzinfo=UTC).timestamp())


def sidecar(title: str, url: str | None, taken: int | None = None, **extra: object) -> bytes:
    d: dict[str, object] = {"title": title, "description": "",
                            "creationTime": {"timestamp": str(taken or ts())},
                            "photoTakenTime": {"timestamp": str(taken or ts())},
                            "geoData": {"latitude": 0.0, "longitude": 0.0}}
    if url:
        d["url"] = url
    d.update(extra)
    return json.dumps(d).encode()


def album_meta(title: str) -> bytes:
    return json.dumps({"title": title, "description": "", "access": "protected",
                       "date": {"timestamp": "1600000000"}}).encode()


def url(n: int) -> str:
    return f"https://photos.google.com/photo/AF1QipSYNTH{n:06d}"


def write_zip(path: Path, entries: Iterable[tuple[str, bytes]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:
        for name, data in entries:
            z.writestr(name, data)
    return path


def write_dir(root: Path, entries: Iterable[tuple[str, bytes]]) -> Path:
    for name, data in entries:
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    return root


def media_with_json(folder: str, name: str, data: bytes, n: int,
                    json_name: str | None = None, with_url: bool = True,
                    title: str | None = None) -> list[tuple[str, bytes]]:
    jn = json_name or f"{name}.supplemental-metadata.json"
    return [(f"{PREFIX}/{folder}/{name}", data),
            (f"{PREFIX}/{folder}/{jn}", sidecar(title or name, url(n) if with_url else None))]
