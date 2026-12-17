"""Google Takeout sources: extracted folders and ZIP archives read without extraction.

Every source lists its entries with a POSIX inner path. Several sources of one import
are merged into a single tree, because a JSON file may sit in another archive than its
media. Folder names vary with the export language ("Photos from 2019", "Photos de
2019"), so nothing here relies on them: the product folder is recognised by structure.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import posixpath
import re
import unicodedata
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from typing import IO

from trieur.core import paths
from trieur.gphotos.models import is_media_ext

CHUNK = 1 << 20


class TakeoutError(Exception):
    """A Takeout source cannot be read."""


_SPACES = re.compile(r"[\s\u00a0\u2007\u202f]+")


def loose_name(name: str) -> str:
    """A file or folder name with every kind of space as one plain space, NFC, casefolded."""
    return _SPACES.sub(" ", unicodedata.normalize("NFC", name)).strip().casefold()


@dataclass(frozen=True, slots=True)
class Entry:
    source_index: int
    inner_path: str  # path inside the source, "/" separators
    size: int
    crc: int = 0

    @property
    def name(self) -> str:
        return posixpath.basename(self.inner_path)

    @property
    def ext(self) -> str:
        return paths.split_name(self.name)[1].lower()


class TakeoutSource:
    """One ZIP archive or one extracted folder."""

    def __init__(self, path: str, index: int = 0):
        self.path = paths.normalize(path)
        self.index = index
        fs = paths.fs(self.path)
        if os.path.isdir(fs):
            self.kind = "dir"
        elif os.path.isfile(fs) and zipfile.is_zipfile(fs):
            self.kind = "zip"
        elif os.path.isfile(fs) and self.path.lower().endswith((".tgz", ".tar.gz")):
            raise TakeoutError(f"Archive .tgz non prise en charge, extrayez-la d'abord : {path}")
        else:
            raise TakeoutError(f"Source Takeout introuvable ou illisible : {path}")
        self._zip: zipfile.ZipFile | None = None
        self._dir_cache: dict[str, list[str]] = {}

    def close(self) -> None:
        if self._zip is not None:
            self._zip.close()
            self._zip = None

    def _zipfile(self) -> zipfile.ZipFile:
        if self._zip is None:
            try:
                self._zip = zipfile.ZipFile(paths.fs(self.path))  # read-only
            except (OSError, zipfile.BadZipFile) as exc:
                raise TakeoutError(f"Archive ZIP illisible : {self.path} ({exc})") from exc
        return self._zip

    @property
    def size(self) -> int:
        if self.kind == "zip":
            return os.path.getsize(paths.fs(self.path))
        return 0

    def entries(self) -> Iterator[Entry]:
        if self.kind == "zip":
            for info in self._zipfile().infolist():
                if info.is_dir():
                    continue
                inner = info.filename.replace("\\", "/")
                yield Entry(self.index, inner, info.file_size, info.CRC)
            return
        root = paths.fs(self.path)
        stack = [root]
        while stack:
            d = stack.pop()
            try:
                it = os.scandir(d)
            except OSError:
                continue
            with it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                        elif e.is_file(follow_symlinks=False):
                            rel = os.path.relpath(e.path, root).replace(os.sep, "/")
                            yield Entry(self.index, rel, e.stat(follow_symlinks=False).st_size)
                    except OSError:
                        continue

    def fingerprint(self, entries: list[Entry]) -> str:
        """Cheap identity of an archive: its listing (names, sizes, CRC) and total size."""
        h = hashlib.sha256()
        h.update(f"{self.kind}|{self.size}|".encode())
        for e in sorted(entries, key=lambda x: x.inner_path):
            h.update(f"{e.inner_path}|{e.size}|{e.crc}\n".encode())
        return h.hexdigest()

    def open(self, inner_path: str) -> IO[bytes]:
        if self.kind == "zip":
            z = self._zipfile()
            try:
                return z.open(inner_path, "r")
            except KeyError as exc:
                want = "/".join(loose_name(p) for p in inner_path.split("/"))
                found = [n for n in z.namelist()
                         if "/".join(loose_name(p) for p in n.split("/")) == want]
                if len(found) != 1:
                    raise TakeoutError(f"Entrée absente de l'archive : {inner_path}") from exc
                return z.open(found[0], "r")
        plain = os.path.join(self.path, *inner_path.split("/"))
        try:
            return open(paths.fs(plain), "rb")
        except FileNotFoundError:
            # some virtual drives (cloud sync clients) list but do not open "\\?\" paths
            if paths.fs(plain) != plain and len(plain) < 260:
                with contextlib.suppress(FileNotFoundError):
                    return open(plain, "rb")
            # French exports name folders with non-breaking spaces ("Photos de 2016"), which
            # some extraction tools or copies turn into plain spaces (or the reverse)
            loose = self._loose_path(inner_path)
            if loose is None:
                raise
            return open(paths.fs(loose), "rb")

    def _loose_path(self, inner_path: str) -> str | None:
        """The real file whose path matches *inner_path* up to spaces, Unicode form and
        case, component by component; None when there is none or more than one."""
        cur = self.path
        for part in inner_path.split("/"):
            exact = os.path.join(cur, part)
            if os.path.exists(paths.fs(exact)):
                cur = exact
                continue
            names = self._dir_cache.get(cur)
            if names is None:
                try:
                    names = os.listdir(paths.fs(cur))
                except OSError:
                    return None
                self._dir_cache[cur] = names
            want = loose_name(part)
            found = [n for n in names if loose_name(n) == want]
            if len(found) != 1:
                return None
            cur = os.path.join(cur, found[0])
        return cur

    def read_bytes(self, inner_path: str, limit: int = 32 << 20) -> bytes:
        with self.open(inner_path) as f:
            return f.read(limit)

    def sha256(self, inner_path: str) -> str:
        h = hashlib.sha256()
        with self.open(inner_path) as f:
            while True:
                block = f.read(CHUNK)
                if not block:
                    break
                h.update(block)
        return h.hexdigest()

    def local_path(self, inner_path: str) -> str | None:
        """Real file path for an extracted folder, None for a ZIP entry."""
        if self.kind == "dir":
            return os.path.join(self.path, *inner_path.split("/"))
        return None


def photos_products(entries: list[Entry]) -> set[str]:
    """Prefixes (``Takeout/Google Photos/``, ``Google Fotos/`` or "") of the photo product.

    A folder qualifies when it holds a JSON named after one of its media files. Its
    product prefix is ``Takeout/<product>/`` in a full Takeout tree, ``<product>/`` when
    the "Takeout" folder itself was picked, and "" when the product folder was picked.
    Drive or Mail exports in the same Takeout are thus ignored.
    """
    by_folder: dict[str, tuple[set[str], list[str]]] = {}
    for e in entries:
        folder, name = posixpath.split(e.inner_path)
        media, jsons = by_folder.setdefault(folder, (set(), []))
        if name.lower().endswith(".json"):
            jsons.append(name.casefold())
        elif is_media_ext(e.ext):
            media.add(name.casefold())
    products: set[str] = set()
    for folder, (media, jsons) in by_folder.items():
        if not media or not jsons:
            continue
        if not any(any(j.startswith(m[: min(len(m), 40)]) or
                       j.startswith(paths.split_name(m)[0]) for m in media) for j in jsons):
            continue
        parts = folder.split("/") if folder else []
        if len(parts) >= 3 and parts[0].casefold() == "takeout":
            products.add("/".join(parts[:2]) + "/")
        elif len(parts) >= 2:
            products.add(parts[0] + "/")
        else:
            products.add("")
    return products


def product_of(inner_path: str, products: set[str]) -> str | None:
    """The product prefix *inner_path* belongs to, or None when it is outside them all."""
    best: str | None = None
    low = inner_path.casefold()
    for p in products:
        if low.startswith(p.casefold()) and (best is None or len(p) > len(best)):
            best = p
    return best


def in_products(inner_path: str, products: set[str]) -> bool:
    return not products or product_of(inner_path, products) is not None


def strip_product(inner_paths: list[str], products: set[str] | None = None,
                  ) -> tuple[str, dict[str, str]]:
    """Map inner paths to paths relative to their Google Photos product folder."""
    out: dict[str, str] = {}
    prods = products or set()
    for p in inner_paths:
        pre = product_of(p, prods) if prods else ""
        out[p] = p[len(pre):] if pre else p
    return ",".join(sorted(prods)), out
