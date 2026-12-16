"""Metadata needed by the matching levels 2 to 4 and by the video comparison.

Local files and extracted exports go through the read-only ExifTool pool when it is
available (videos need it); images inside ZIP archives are read with Pillow.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import IO, Any

from trieur.core.events import ControlToken

GP_TAGS: tuple[str, ...] = (
    "DateTimeOriginal", "CreateDate", "MediaCreateDate", "Model", "ImageWidth", "ImageHeight",
    "Orientation#", "Duration#", "VideoFrameRate#", "CompressorID", "VideoCodec",
    "CompressorName", "GPSLatitude#", "GPSLongitude#", "FileType", "Error",
)

_DATE = re.compile(r"(\d{4})[:\-](\d{2})[:\-](\d{2})[ T](\d{2}):(\d{2}):(\d{2})")


@dataclass(slots=True)
class MediaMeta:
    width: int = 0
    height: int = 0
    duration: float = 0.0
    codec: str = ""
    fps: float = 0.0
    exif_date: str = ""  # "YYYY-MM-DD HH:MM:SS", local time as written by the camera
    model: str = ""
    lat: float | None = None
    lon: float | None = None
    error: str = ""


def norm_date(value: Any) -> str:
    if value is None:
        return ""
    m = _DATE.search(str(value))
    if not m:
        return ""
    y, mo, d, h, mi, s = (int(x) for x in m.groups())
    if y < 1900 or mo == 0 or d == 0:
        return ""
    try:
        return datetime(y, mo, d, h, mi, s).strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return ""


def _first(tags: dict[str, Any], name: str) -> Any:
    for k, v in tags.items():
        base = k.split(":", 1)[-1].rstrip("#")
        if base == name and v not in (None, "", "0000:00:00 00:00:00"):
            return v
    return None


def _num(v: Any) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def from_exiftool(tags: dict[str, Any] | None, error: str = "") -> MediaMeta:
    if not tags:
        return MediaMeta(error=error or "métadonnées illisibles")
    m = MediaMeta(error=error)
    m.width = int(_num(_first(tags, "ImageWidth")))
    m.height = int(_num(_first(tags, "ImageHeight")))
    if int(_num(_first(tags, "Orientation"))) in (5, 6, 7, 8):
        m.width, m.height = m.height, m.width
    m.duration = _num(_first(tags, "Duration"))
    m.fps = round(_num(_first(tags, "VideoFrameRate")), 3)
    m.codec = str(_first(tags, "CompressorID") or _first(tags, "VideoCodec")
                  or _first(tags, "CompressorName") or "")
    m.exif_date = norm_date(_first(tags, "DateTimeOriginal") or _first(tags, "CreateDate")
                            or _first(tags, "MediaCreateDate"))
    m.model = str(_first(tags, "Model") or "").strip()
    lat, lon = _first(tags, "GPSLatitude"), _first(tags, "GPSLongitude")
    if lat is not None and lon is not None and (_num(lat) or _num(lon)):
        m.lat, m.lon = _num(lat), _num(lon)
    return m


def from_pillow(stream: IO[bytes] | str) -> MediaMeta:
    """Dimensions (oriented), EXIF date, camera model and GPS of an image, via Pillow."""
    try:
        from trieur.gphotos.imaging import _pil

        image_mod = _pil()
        with image_mod.open(stream) as img:
            w, h = img.size
            exif = img.getexif()
            if exif.get(0x0112) in (5, 6, 7, 8):
                w, h = h, w
            sub = exif.get_ifd(0x8769)
            date = norm_date(sub.get(36867) or sub.get(36868) or exif.get(306))
            model = str(exif.get(272) or "").strip()
            lat = lon = None
            gps = exif.get_ifd(0x8825)
            if gps and 2 in gps and 4 in gps:
                lat = _dms(gps[2], gps.get(1, "N"))
                lon = _dms(gps[4], gps.get(3, "E"))
            return MediaMeta(width=w, height=h, exif_date=date, model=model, lat=lat, lon=lon)
    except Exception as exc:  # noqa: BLE001 - unreadable image
        return MediaMeta(error=str(exc))


def _dms(v: Any, ref: Any) -> float | None:
    try:
        d, m, s = (float(x) for x in v)
    except (TypeError, ValueError):
        return None
    val = d + m / 60 + s / 3600
    return -val if str(ref).upper() in ("S", "W") else val


class MetaReader:
    """Reads metadata of real files: ExifTool pool if possible, Pillow otherwise."""

    def __init__(self, workers: int = 2, use_exiftool: bool = True):
        self._pool: Any = None
        if use_exiftool:
            try:
                from trieur.core.exiftool import ExifToolPool

                self._pool = ExifToolPool(workers=workers, batch_size=100, tags=GP_TAGS)
                _ = self._pool.version
            except Exception:  # noqa: BLE001 - ExifTool missing or broken: Pillow fallback
                self._pool = None

    @property
    def has_exiftool(self) -> bool:
        return self._pool is not None

    def close(self) -> None:
        if self._pool is not None:
            self._pool.close()

    def read(self, files: Sequence[str], token: ControlToken | None = None,
             ) -> Iterator[tuple[str, MediaMeta]]:
        if self._pool is not None:
            for r in self._pool.read(list(files), token):
                yield r.path, from_exiftool(r.tags, r.error)
            return
        for f in files:
            if token is not None:
                token.checkpoint()
            yield f, from_pillow(f)
