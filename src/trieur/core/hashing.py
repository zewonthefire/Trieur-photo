"""Streaming SHA-256: full and partial (first + last MiB) digests, constant memory."""

from __future__ import annotations

import hashlib
import threading

from trieur.core import paths

CHUNK = 1 << 20  # 1 MiB


class HashCounter:
    """Counts hashing calls (tests check that unique sizes are never hashed)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.full = 0
        self.partial = 0
        self.full_paths: list[str] = []

    def add(self, kind: str, path: str) -> None:
        with self._lock:
            if kind == "full":
                self.full += 1
                self.full_paths.append(path)
            else:
                self.partial += 1


COUNTER = HashCounter()


def sha256_file(path: str, chunk: int = CHUNK) -> str:
    """SHA-256 of a whole file, read in blocks (hashlib releases the GIL)."""
    COUNTER.add("full", path)
    h = hashlib.sha256()
    with open(paths.fs(path), "rb") as f:
        while True:
            block = f.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def partial_hash(path: str, size: int, chunk: int = CHUNK) -> str:
    """SHA-256 of the first and last MiB plus the size; equals a full read for small files."""
    COUNTER.add("partial", path)
    h = hashlib.sha256()
    h.update(str(size).encode())
    with open(paths.fs(path), "rb") as f:
        h.update(f.read(chunk))
        if size > 2 * chunk:
            f.seek(size - chunk)
            h.update(f.read(chunk))
        elif size > chunk:
            h.update(f.read())
    return h.hexdigest()
