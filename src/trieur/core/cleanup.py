"""Find and remove the folders left empty by a sort.

A folder counts as empty when it holds no sub-folder (after removal of its own empty
sub-folders) and only clutter files matching ``Config.junk_patterns``, such as
``desktop.ini`` or ``Thumbs.db``. Media files and sidecars never count as clutter, and
anything else (a document, a link, an unreadable entry) keeps the folder.

Search is read-only. Removal checks every folder again just before acting, deletes only
the clutter files that were listed, then removes the folder with a plain ``rmdir``:
nothing that appeared in between can be lost. Source roots, the destination root,
excluded folders and (unless sorting in place) the destination tree are never touched.
"""

from __future__ import annotations

import fnmatch
import os
from collections.abc import Iterator
from dataclasses import dataclass, field

from trieur.core import fsops, paths
from trieur.core.config import Config
from trieur.core.events import ControlToken, EventSink, Phase, PhaseEvent, Progress, null_sink
from trieur.core.scanner import ExclusionRules, _is_link_dir


@dataclass(frozen=True, slots=True)
class EmptyDir:
    path: str
    junk: tuple[str, ...] = ()  # names of the clutter files it contains


@dataclass
class CleanupResult:
    removed: list[EmptyDir] = field(default_factory=list)
    kept: list[tuple[str, str]] = field(default_factory=list)  # (folder, reason)
    log_path: str = ""


class _Rules:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.excl = ExclusionRules.build(cfg.effective_exclusions(), cfg.exclude_patterns)
        self.media = {e.lower() for e in (*cfg.photo_extensions, *cfg.video_extensions,
                                         *cfg.sidecar_extensions)}
        self.patterns = [p.casefold() for p in cfg.junk_patterns]
        self.protected = {paths.key(s) for s in cfg.sources}
        if cfg.destination.strip():
            self.protected.add(paths.key(cfg.destination))

    def is_junk(self, name: str) -> bool:
        if os.path.splitext(name)[1].lower() in self.media:
            return False
        low = name.casefold()
        return any(fnmatch.fnmatchcase(low, p) for p in self.patterns)

    def off_limits(self, path: str) -> bool:
        if self.excl.dir_excluded(path, os.path.basename(path)):
            return True
        dest = self.cfg.destination
        return bool(dest.strip()) and not self.cfg.in_place and paths.is_within(path, dest)


def _listing(path: str, rules: _Rules) -> tuple[list[str], list[str], bool] | None:
    """(sub-folders, clutter files, has other content); None if unreadable."""
    subdirs: list[str] = []
    junk: list[str] = []
    other = False
    try:
        with os.scandir(paths.fs(path)) as it:
            for entry in it:
                if _is_link_dir(entry) or entry.is_symlink():
                    other = True
                elif entry.is_dir(follow_symlinks=False):
                    subdirs.append(os.path.join(path, entry.name))
                elif entry.is_file(follow_symlinks=False) and rules.is_junk(entry.name):
                    junk.append(entry.name)
                else:
                    other = True
    except OSError:
        return None
    return subdirs, junk, other


def _walk(path: str, rules: _Rules, token: ControlToken,
          out: list[EmptyDir]) -> bool:
    """Post-order search; True when *path* would be empty once its empty children go."""
    token.checkpoint()
    listing = _listing(path, rules)
    if listing is None:
        return False
    subdirs, junk, other = listing
    empty = not other
    for sub in sorted(subdirs, key=paths.key):
        if rules.off_limits(sub):
            empty = False
            continue
        if not _walk(sub, rules, token, out):
            empty = False
    if empty and paths.key(path) not in rules.protected:
        out.append(EmptyDir(path, tuple(sorted(junk))))
    return empty


def find_empty_dirs(cfg: Config, token: ControlToken | None = None) -> list[EmptyDir]:
    """Empty folders below the sources, deepest first. Reads only."""
    token = token or ControlToken()
    rules = _Rules(cfg)
    out: list[EmptyDir] = []
    seen: set[str] = set()
    for root in cfg.sources:
        k = paths.key(root)
        if k in seen or not os.path.isdir(paths.fs(root)) or rules.off_limits(root):
            continue
        seen.add(k)
        _walk(root, rules, token, out)
    return out


def _iter_checked(dirs: list[EmptyDir], rules: _Rules) -> Iterator[tuple[EmptyDir, str]]:
    for d in dirs:
        if paths.key(d.path) in rules.protected or rules.off_limits(d.path):
            yield d, "dossier protégé"
            continue
        listing = _listing(d.path, rules)
        if listing is None:
            yield d, "dossier illisible ou disparu"
            continue
        subdirs, junk, other = listing
        if other or subdirs:
            yield d, "n'est plus vide"
        elif not set(junk) <= set(d.junk):
            yield d, "nouveaux fichiers apparus"
        else:
            yield d, ""


def remove_empty_dirs(cfg: Config, dirs: list[EmptyDir], token: ControlToken | None = None,
                      sink: EventSink = null_sink) -> CleanupResult:
    """Remove the listed folders (deepest first) after checking each one again."""
    token = token or ControlToken()
    rules = _Rules(cfg)
    result = CleanupResult()
    progress = Progress(sink, Phase.EXECUTE, total=len(dirs))
    sink(PhaseEvent(Phase.EXECUTE, "Suppression des dossiers vides"))
    ordered = sorted(dirs, key=lambda d: paths.key(d.path).count("/"), reverse=True)
    for d, reason in _iter_checked(ordered, rules):
        token.checkpoint()
        if not reason:
            try:
                for name in d.junk:
                    p = os.path.join(d.path, name)
                    if os.path.lexists(paths.fs(p)):
                        fsops.remove_junk_file(p)
                fsops.remove_dir_if_empty(d.path)
                result.removed.append(d)
            except (OSError, fsops.SafetyError) as exc:
                result.kept.append((d.path, f"suppression impossible : {exc}"))
        else:
            result.kept.append((d.path, reason))
        progress.advance(1, current=d.path)
    progress.advance(0, force=True)
    return result
