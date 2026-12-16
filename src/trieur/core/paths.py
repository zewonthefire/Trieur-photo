"""Path helpers: Windows long paths, display form, comparison keys, reserved names.

Every system call in the engine goes through :func:`fs` so that paths longer than
260 characters, UNC shares and Unicode names work on Windows. Comparisons go
through :func:`key`, which is case-insensitive and Unicode-normalised (NFC).
"""

from __future__ import annotations

import ntpath
import os
import posixpath
import unicodedata

IS_WINDOWS = os.name == "nt"

_LONG_PREFIX = "\\\\?\\"
_LONG_UNC_PREFIX = "\\\\?\\UNC\\"

RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)


def to_long(path: str, windows: bool = IS_WINDOWS) -> str:
    """Return the extended-length form of an absolute Windows path.

    ``C:\\a`` becomes ``\\\\?\\C:\\a`` and ``\\\\srv\\share\\a`` becomes
    ``\\\\?\\UNC\\srv\\share\\a``. Relative paths and non-Windows paths are returned
    unchanged (relative paths cannot use the prefix).
    """
    if not windows or not path:
        return path
    if path.startswith(_LONG_PREFIX):
        return path
    p = path.replace("/", "\\")
    if p.startswith("\\\\.\\"):
        return p
    if p.startswith("\\\\"):
        return _LONG_UNC_PREFIX + ntpath.normpath(p)[2:]
    if len(p) >= 2 and p[1] == ":" and p[0].isalpha():
        return _LONG_PREFIX + ntpath.normpath(p)
    return path


def to_display(path: str) -> str:
    """Strip the extended-length prefix for display."""
    if path.startswith(_LONG_UNC_PREFIX):
        return "\\\\" + path[len(_LONG_UNC_PREFIX) :]
    if path.startswith(_LONG_PREFIX):
        return path[len(_LONG_PREFIX) :]
    return path


def fs(path: str) -> str:
    """Path to hand to the operating system."""
    return to_long(path)


def normalize(path: str) -> str:
    """Absolute, normalised, NFC display form of *path* (no long prefix)."""
    p = unicodedata.normalize("NFC", to_display(path.strip()))
    return os.path.abspath(os.path.expanduser(p)) if p else p


def key(path: str, windows: bool = IS_WINDOWS) -> str:
    """Comparison key: normalised, NFC, case-folded, ``/`` separators."""
    p = unicodedata.normalize("NFC", to_display(path))
    p = ntpath.normpath(p.replace("/", "\\")).replace("\\", "/") if windows else (
        posixpath.normpath(p)
    )
    p = p.rstrip("/") or "/"
    return p.casefold()


def name_key(name: str) -> str:
    """Comparison key for a single file name (case-insensitive, NFC)."""
    return unicodedata.normalize("NFC", name).casefold()


def is_within(child: str, parent: str, windows: bool = IS_WINDOWS) -> bool:
    """True if *child* equals *parent* or lies below it (case-insensitive)."""
    c = key(child, windows)
    p = key(parent, windows)
    if c == p:
        return True
    prefix = p if p.endswith("/") else p + "/"
    return c.startswith(prefix)


def split_name(name: str) -> tuple[str, str]:
    """Split ``IMG_1.JPG`` into (``IMG_1``, ``.JPG``). Dotfiles keep their name as stem."""
    stem, ext = os.path.splitext(name)
    if not stem:
        return name, ""
    return stem, ext


def is_reserved_name(name: str) -> bool:
    """True for names Windows refuses or silently alters (``CON``, ``nul.txt``, ``a.``)."""
    if not name:
        return True
    if name.endswith((".", " ")):
        return True
    base = name.split(".", 1)[0].upper().rstrip(" ")
    return base in RESERVED_NAMES


def safe_component(name: str) -> str:
    """Make a generated path component acceptable on Windows."""
    cleaned = "".join("_" if ch in '<>:"/\\|?*' or ord(ch) < 32 else ch for ch in name)
    cleaned = cleaned.rstrip(". ") or "_"
    if is_reserved_name(cleaned):
        cleaned = "_" + cleaned
    return cleaned


def numbered_name(name: str, n: int, stem: str | None = None) -> str:
    """``IMG_1234.jpg`` with n=1 gives ``IMG_1234_001.jpg``.

    *stem* is the master stem when *name* is a sidecar such as ``IMG_1234.jpg.xmp``:
    the suffix is inserted right after that stem so sidecars stay paired.
    """
    if n <= 0:
        return name
    if stem is not None and name_key(name).startswith(name_key(stem)) and len(stem) <= len(name):
        return f"{name[: len(stem)]}_{n:03d}{name[len(stem) :]}"
    s, ext = split_name(name)
    return f"{s}_{n:03d}{ext}"


def join(*parts: str) -> str:
    return os.path.join(*parts)
