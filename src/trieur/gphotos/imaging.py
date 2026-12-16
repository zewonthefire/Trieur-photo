"""Image decoding and hashes: decoded-pixel digest (level 2), pHash/dHash/aHash (level 3).

Perceptual hashes are written here with numpy (no scipy). Pillow and pillow-heif are
imported on demand: without them the module still works, images are then classified
"unsupported" for levels 2 and 3.
"""

from __future__ import annotations

import hashlib
import io
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from typing import IO, Any

from trieur.gphotos.models import DECODABLE_EXTS

_HEIF_READY: bool | None = None


class DecodeError(Exception):
    pass


def _pil() -> Any:
    global _HEIF_READY
    try:
        from PIL import Image
    except ImportError as exc:  # pragma: no cover - Pillow is a dependency
        raise DecodeError("Pillow absent") from exc
    if _HEIF_READY is None:
        try:
            import pillow_heif

            pillow_heif.register_heif_opener()
            _HEIF_READY = True
        except ImportError:  # pragma: no cover
            _HEIF_READY = False
    return Image


def decodable(ext: str) -> bool:
    return ext.lower() in DECODABLE_EXTS


@dataclass(frozen=True, slots=True)
class ImageHashes:
    width: int  # after orientation
    height: int
    pixel_hash: str  # sha256 of sRGB 8-bit pixels + dimensions ("" when not computed)
    phash: int
    dhash: int
    ahash: int


def to_signed(v: int) -> int:
    return v - (1 << 64) if v >= (1 << 63) else v


def to_unsigned(v: int) -> int:
    return v + (1 << 64) if v < 0 else v


def hamming(a: int, b: int) -> int:
    return (to_unsigned(a) ^ to_unsigned(b)).bit_count()


@lru_cache(maxsize=1)
def _dct_matrix() -> Any:
    import numpy as np

    n = 32
    k = np.arange(n).reshape(-1, 1)
    i = np.arange(n).reshape(1, -1)
    m = np.cos(np.pi * (2 * i + 1) * k / (2 * n)) * np.sqrt(2.0 / n)
    m[0, :] = np.sqrt(1.0 / n)
    return m


def _bits(flags: Iterable[bool]) -> int:
    v = 0
    for f in flags:
        v = (v << 1) | int(bool(f))
    return v


def perceptual(gray: Any) -> tuple[int, int, int]:
    """(pHash, dHash, aHash) of a grayscale PIL image, as signed 64-bit integers."""
    import numpy as np

    image_mod = _pil()
    resample = image_mod.Resampling.LANCZOS
    g32 = np.asarray(gray.resize((32, 32), resample), dtype=np.float64)
    m = _dct_matrix()
    dct = m @ g32 @ m.T
    low = dct[:8, :8].flatten()
    med = float(np.median(low[1:]))
    ph = _bits(low > med)
    g9 = np.asarray(gray.resize((9, 8), resample), dtype=np.int16)
    dh = _bits((g9[:, 1:] > g9[:, :-1]).flatten())
    g8 = np.asarray(gray.resize((8, 8), resample), dtype=np.float64)
    ah = _bits((g8 > g8.mean()).flatten())
    return to_signed(ph), to_signed(dh), to_signed(ah)


def _srgb(img: Any) -> Any:
    icc = img.info.get("icc_profile")
    if icc:
        try:
            from PIL import ImageCms

            src = ImageCms.ImageCmsProfile(io.BytesIO(icc))
            dst = ImageCms.createProfile("sRGB")
            return ImageCms.profileToProfile(img.convert("RGB"), src, dst, outputMode="RGB")
        except Exception:  # noqa: BLE001 - broken profile: fall back to a plain conversion
            pass
    return img.convert("RGB")


def hash_image(stream: IO[bytes] | str, with_pixels: bool = True) -> ImageHashes:
    """Decode once, apply the EXIF orientation, return dimensions and hashes."""
    image_mod = _pil()
    from PIL import ImageOps

    try:
        with image_mod.open(stream) as img:
            img.load()
            oriented = ImageOps.exif_transpose(img)
            if oriented is None:  # pragma: no cover - older Pillow
                oriented = img
            rgb = _srgb(oriented)
            w, h = rgb.size
            pixel = ""
            if with_pixels:
                d = hashlib.sha256(f"{w}x{h}|".encode())
                d.update(rgb.tobytes())
                pixel = d.hexdigest()
            ph, dh, ah = perceptual(rgb.convert("L"))
            return ImageHashes(w, h, pixel, ph, dh, ah)
    except DecodeError:
        raise
    except Exception as exc:
        raise DecodeError(str(exc)) from exc


class PerceptualIndex:
    """In-memory index for Hamming-radius queries over 64-bit hashes.

    The hash is split into 8 bytes; two hashes at distance <= 7 share at least one
    byte at the same position (pigeonhole), so candidates come from 8 buckets.
    """

    def __init__(self) -> None:
        self._buckets: list[dict[int, list[int]]] = [{} for _ in range(8)]
        self._values: dict[int, tuple[int, int, int]] = {}

    def __len__(self) -> int:
        return len(self._values)

    def add(self, key: int, phash: int, dhash: int, ahash: int) -> None:
        self._values[key] = (phash, dhash, ahash)
        u = to_unsigned(phash)
        for i in range(8):
            self._buckets[i].setdefault((u >> (8 * i)) & 0xFF, []).append(key)

    def query(self, phash: int, dhash: int, ahash: int, tp: int, td: int, ta: int,
              ) -> list[tuple[int, int, int, int]]:
        """Keys within every threshold: (key, d_phash, d_dhash, d_ahash)."""
        u = to_unsigned(phash)
        cands: set[int] = set()
        if tp <= 7:
            for i in range(8):
                cands.update(self._buckets[i].get((u >> (8 * i)) & 0xFF, ()))
        else:  # pragma: no cover - thresholds above 7 scan everything
            cands = set(self._values)
        out = []
        for k in cands:
            p, d, a = self._values[k]
            dp, dd, da = hamming(phash, p), hamming(dhash, d), hamming(ahash, a)
            if dp <= tp and dd <= td and da <= ta:
                out.append((k, dp, dd, da))
        out.sort(key=lambda t: (t[1] + t[2] + t[3], t[0]))
        return out
