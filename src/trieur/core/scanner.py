"""Streaming directory scan with exclusions, link handling and sidecar pairing.

The scan is iterative (no recursion limit) and yields one batch per directory, so
memory does not grow with the size of the collection. Excluded directories and
the destination are pruned before being listed.
"""

from __future__ import annotations

import fnmatch
import os
import re
import stat
from collections.abc import Iterator
from dataclasses import dataclass, field

from trieur.core import paths
from trieur.core.config import PART_SUFFIX, Config
from trieur.core.events import ControlToken, EventSink, Phase, Progress, null_sink
from trieur.core.models import MediaKind, ScanIssue, ScannedFile

FILE_ATTRIBUTE_OFFLINE = 0x1000
FILE_ATTRIBUTE_RECALL_ON_OPEN = 0x40000
FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS = 0x400000
_OFFLINE_MASK = (FILE_ATTRIBUTE_OFFLINE | FILE_ATTRIBUTE_RECALL_ON_OPEN
                 | FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS)

ALWAYS_SKIPPED_DIRS = frozenset({"$recycle.bin", "system volume information", "recycler"})
RAW_EXTENSIONS = frozenset({
    ".cr2", ".cr3", ".crw", ".nef", ".nrw", ".arw", ".srf", ".sr2", ".raf", ".dng", ".orf",
    ".rw2", ".pef", ".srw", ".x3f", ".3fr", ".iiq", ".rwl",
})
_EXT_PATTERN = re.compile(r"^\*?\.[A-Za-z0-9]{1,5}$")


@dataclass
class ExclusionRules:
    """Directory exclusions and patterns, compiled for fast matching."""

    dir_keys: list[str] = field(default_factory=list)
    ext_patterns: set[str] = field(default_factory=set)
    name_patterns: list[str] = field(default_factory=list)
    path_patterns: list[str] = field(default_factory=list)

    @classmethod
    def build(cls, excluded_dirs: list[str], patterns: list[str]) -> ExclusionRules:
        rules = cls(dir_keys=[paths.key(d) for d in excluded_dirs])
        for raw in patterns:
            p = raw.strip()
            if not p:
                continue
            if _EXT_PATTERN.match(p):
                rules.ext_patterns.add(p.lstrip("*").casefold())
            elif "/" in p or "\\" in p:
                rules.path_patterns.append(p.replace("\\", "/").casefold())
            else:
                rules.name_patterns.append(p.casefold())
        return rules

    def dir_excluded(self, path: str, name: str) -> bool:
        k = paths.key(path)
        for d in self.dir_keys:
            if k == d or k.startswith(d.rstrip("/") + "/"):
                return True
        n = name.casefold()
        if n in ALWAYS_SKIPPED_DIRS:
            return True
        if any(fnmatch.fnmatchcase(n, pat) for pat in self.name_patterns):
            return True
        return self._path_match(k)

    def file_excluded(self, path: str, name: str, ext: str) -> bool:
        if ext in self.ext_patterns:
            return True
        n = name.casefold()
        if any(fnmatch.fnmatchcase(n, pat) for pat in self.name_patterns):
            return True
        return bool(self.path_patterns) and self._path_match(paths.key(path))

    def _path_match(self, k: str) -> bool:
        return any(fnmatch.fnmatchcase(k, pat) or fnmatch.fnmatchcase(k, "*/" + pat)
                   for pat in self.path_patterns)


@dataclass
class ScanStats:
    directories: int = 0
    files: int = 0
    ignored: int = 0
    excluded_dirs: int = 0
    links_skipped: int = 0
    issues: list[ScanIssue] = field(default_factory=list)


def _is_link_dir(entry: os.DirEntry[str]) -> bool:
    try:
        if entry.is_symlink():
            return True
        is_junction = getattr(entry, "is_junction", None)
        return bool(is_junction and is_junction())
    except OSError:
        return True


def _offline(st: os.stat_result) -> bool:
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & _OFFLINE_MASK)


def attach_sidecars(files: list[ScannedFile]) -> None:
    """Pair sidecars with their master inside one directory (in place)."""
    masters = [f for f in files if f.kind != MediaKind.SIDECAR]
    by_name: dict[str, ScannedFile] = {}
    by_stem: dict[str, list[ScannedFile]] = {}
    for m in masters:
        name = os.path.basename(m.path)
        by_name[paths.name_key(name)] = m
        stem = paths.split_name(name)[0]
        by_stem.setdefault(paths.name_key(stem), []).append(m)
    for group in by_stem.values():
        group.sort(key=lambda f: (f.ext not in RAW_EXTENSIONS, paths.name_key(f.path)))
    for f in files:
        if f.kind != MediaKind.SIDECAR:
            continue
        name = os.path.basename(f.path)
        inner = paths.split_name(name)[0]  # photo.jpg.xmp -> photo.jpg ; photo.xmp -> photo
        master = by_name.get(paths.name_key(inner))
        if master is None:
            cands = by_stem.get(paths.name_key(inner))
            if cands:
                master = cands[0]
        if master is not None:
            f.master = master.path
            master.sidecars.append(f.path)


class Scanner:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.rules = ExclusionRules.build(cfg.effective_exclusions(), cfg.exclude_patterns)
        self.photo_exts = frozenset(cfg.photo_extensions)
        self.video_exts = frozenset(cfg.video_extensions)
        self.sidecar_exts = frozenset(cfg.sidecar_extensions)
        self.stats = ScanStats()
        self.listed_dirs: list[str] = []  # for tests: every directory actually opened

    def classify(self, ext: str) -> MediaKind | None:
        if ext in self.photo_exts:
            return MediaKind.PHOTO
        if ext in self.video_exts:
            return MediaKind.VIDEO
        if ext in self.sidecar_exts:
            return MediaKind.SIDECAR
        return None

    def roots(self) -> list[str]:
        """Sources, normalised, with nested duplicates removed."""
        out: list[str] = []
        for s in sorted((paths.normalize(x) for x in self.cfg.sources), key=paths.key):
            if not any(paths.is_within(s, o) for o in out):
                out.append(s)
        return out

    def scan(self, token: ControlToken | None = None, sink: EventSink = null_sink,
             ) -> Iterator[list[ScannedFile]]:
        """Yield the media files of each directory, sidecars attached."""
        token = token or ControlToken()
        progress = Progress(sink, Phase.SCAN)
        visited: set[tuple[int, int]] = set()
        for root in self.roots():
            if self.rules.dir_excluded(root, os.path.basename(root)):
                self.stats.excluded_dirs += 1
                continue
            stack = [root]
            while stack:
                token.checkpoint()
                directory = stack.pop()
                if self.cfg.follow_links:
                    try:
                        st = os.stat(paths.fs(directory))
                        ident = (st.st_dev, st.st_ino)
                        if ident in visited and st.st_ino:
                            continue
                        visited.add(ident)
                    except OSError as exc:
                        self.stats.issues.append(ScanIssue(directory, str(exc)))
                        continue
                batch, subdirs = self._list(directory)
                stack.extend(sorted(subdirs, key=paths.key, reverse=True))
                if batch:
                    attach_sidecars(batch)
                    progress.advance(len(batch), sum(f.size for f in batch),
                                     current=directory)
                    yield batch
        progress.advance(0, force=True)

    def _list(self, directory: str) -> tuple[list[ScannedFile], list[str]]:
        files: list[ScannedFile] = []
        subdirs: list[str] = []
        self.stats.directories += 1
        self.listed_dirs.append(directory)
        try:
            it = os.scandir(paths.fs(directory))
        except OSError as exc:
            self.stats.issues.append(ScanIssue(directory, f"Dossier illisible : {exc}"))
            return files, subdirs
        with it:
            for entry in it:
                name = entry.name
                full = os.path.join(directory, name)
                try:
                    if not self.cfg.follow_links and _is_link_dir(entry):
                        self.stats.links_skipped += 1
                        continue
                    if entry.is_dir(follow_symlinks=self.cfg.follow_links):
                        if self.rules.dir_excluded(full, name):
                            self.stats.excluded_dirs += 1
                            continue
                        subdirs.append(full)
                        continue
                    if not entry.is_file(follow_symlinks=self.cfg.follow_links):
                        continue
                except OSError as exc:
                    self.stats.issues.append(ScanIssue(full, str(exc)))
                    continue
                if name.endswith(PART_SUFFIX):
                    self.stats.ignored += 1
                    continue
                ext = paths.split_name(name)[1].lower()
                kind = self.classify(ext)
                if kind is None or self.rules.file_excluded(full, name, ext):
                    self.stats.ignored += 1
                    continue
                try:
                    st = entry.stat(follow_symlinks=self.cfg.follow_links)
                except OSError as exc:
                    self.stats.issues.append(ScanIssue(full, str(exc)))
                    continue
                if not stat.S_ISREG(st.st_mode):
                    continue
                self.stats.files += 1
                files.append(ScannedFile(
                    path=paths.to_display(full), size=st.st_size, mtime_ns=st.st_mtime_ns,
                    kind=kind, ext=ext, offline=_offline(st)))
        return files, subdirs


def walk_destination(root: str, token: ControlToken | None = None,
                     ) -> Iterator[tuple[str, int, int]]:
    """Read-only listing of an existing destination: (path, size, mtime_ns)."""
    token = token or ControlToken()
    if not os.path.isdir(paths.fs(root)):
        return
    stack = [root]
    while stack:
        token.checkpoint()
        d = stack.pop()
        try:
            it = os.scandir(paths.fs(d))
        except OSError:
            continue
        with it:
            for e in it:
                full = os.path.join(d, e.name)
                try:
                    if e.is_dir(follow_symlinks=False):
                        if not _is_link_dir(e):
                            stack.append(full)
                    elif e.is_file(follow_symlinks=False) and not e.name.endswith(PART_SUFFIX):
                        st = e.stat(follow_symlinks=False)
                        yield paths.to_display(full), st.st_size, st.st_mtime_ns
                except OSError:
                    continue
