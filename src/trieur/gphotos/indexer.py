"""Index of the local libraries: roots, roles, devices, incremental scan, invalidation.

A file whose size and modification time did not change keeps its hashes and is not
read again. Any change of size or time clears its hashes; a changed volume serial for
the same root marks the whole root "to re-check". A disconnected drive keeps its files
in the index, but they do not count until the drive is back and re-checked.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from trieur.core import paths
from trieur.core.config import Config
from trieur.core.events import (
    ControlToken,
    EventSink,
    LogEvent,
    Phase,
    PhaseEvent,
    null_sink,
)
from trieur.core.scanner import Scanner
from trieur.core.store import now_iso
from trieur.gphotos.config import GPhotosConfig, LocalRoot
from trieur.gphotos.db import GPStore
from trieur.gphotos.devices import DeviceResolver
from trieur.gphotos.models import (
    MEDIA_PHOTO_EXTS,
    MEDIA_VIDEO_EXTS,
    DeviceInfo,
    RootRole,
    mime_for,
)


@dataclass
class IndexResult:
    roots: int = 0
    disconnected: list[str] = field(default_factory=list)
    files_seen: int = 0
    new: int = 0
    changed: int = 0
    unchanged: int = 0
    missing: int = 0
    rechecked_roots: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)


def root_accessible(path: str) -> bool:
    try:
        return os.path.isdir(paths.fs(path)) and bool(os.listdir(paths.fs(path)) is not None)
    except OSError:
        return False


def store_device(gp: GPStore, info: DeviceInfo) -> None:
    if not info.device_id:
        return
    with gp.tx() as c:
        c.execute(
            "INSERT INTO gp_device(device_id,kind,model,bus,verified,detail,updated) "
            "VALUES(?,?,?,?,?,?,?) ON CONFLICT(device_id) DO UPDATE SET kind=excluded.kind, "
            "model=excluded.model, bus=excluded.bus, verified=excluded.verified, "
            "detail=excluded.detail, updated=excluded.updated",
            (info.device_id, str(info.kind), info.model, info.bus, int(info.verified),
             info.detail, now_iso()))


def sync_roots(gp: GPStore, cfg: GPhotosConfig) -> None:
    """Make gp_library_root mirror the configured roots (index rows only)."""
    wanted = {paths.key(r.path): r for r in cfg.local_roots}
    existing = {r["path_key"]: r for r in gp.all("SELECT * FROM gp_library_root")}
    with gp.tx() as c:
        for k, row in existing.items():
            if k not in wanted:
                c.execute("DELETE FROM gp_local_file WHERE root_id=?", (row["root_id"],))
                c.execute("DELETE FROM gp_library_root WHERE root_id=?", (row["root_id"],))
        for k, r in wanted.items():
            if k in existing:
                c.execute("UPDATE gp_library_root SET path=?, role=?, validated=? "
                          "WHERE path_key=?", (paths.normalize(r.path), str(r.role),
                                               r.validated, k))
            else:
                c.execute("INSERT INTO gp_library_root(path,path_key,role,validated) "
                          "VALUES(?,?,?,?)", (paths.normalize(r.path), k, str(r.role),
                                              r.validated))


def _scan_config(root: LocalRoot, cfg: GPhotosConfig, extra_excluded: list[str]) -> Config:
    patterns = [f"*{e}" for e in cfg.excluded_extensions]
    excluded = [d for d in cfg.excluded_dirs if paths.is_within(d, root.path)]
    excluded += [d for d in extra_excluded if paths.is_within(d, root.path)
                 and paths.key(d) != paths.key(root.path)]
    return Config(sources=[root.path], excluded_dirs=excluded, exclude_patterns=patterns,
                  destination="", photo_extensions=sorted(MEDIA_PHOTO_EXTS),
                  video_extensions=sorted(MEDIA_VIDEO_EXTS), sidecar_extensions=[],
                  follow_links=False, skip_offline=True)


def _fs_date(mtime_ns: int) -> str:
    try:
        return datetime.fromtimestamp(mtime_ns / 1e9).strftime("%Y-%m-%d %H:%M:%S")
    except (OverflowError, OSError, ValueError):
        return ""


def index_libraries(gp: GPStore, cfg: GPhotosConfig, resolver: DeviceResolver,
                    token: ControlToken | None = None, sink: EventSink = null_sink,
                    is_accessible: Callable[[str], bool] = root_accessible) -> IndexResult:
    token = token or ControlToken()
    res = IndexResult()
    sync_roots(gp, cfg)
    stamp = f"{now_iso()}#{uuid.uuid4().hex[:8]}"  # unique per scan
    takeout_dirs = [s for a in cfg.accounts for s in a.takeout_sources
                    if not s.lower().endswith(".zip")]
    sink(PhaseEvent(Phase.SCAN, "Indexation des bibliothèques locales"))
    for root in cfg.local_roots:
        if root.role == RootRole.EXCLUDED:
            continue
        token.checkpoint()
        res.roots += 1
        row = gp.one("SELECT * FROM gp_library_root WHERE path_key=?", (paths.key(root.path),))
        assert row is not None
        root_id = int(row["root_id"])
        if not is_accessible(root.path):
            with gp.tx() as c:
                c.execute("UPDATE gp_library_root SET state='disconnected' WHERE root_id=?",
                          (root_id,))
            res.disconnected.append(root.path)
            sink(LogEvent("warning", "Dossier local inaccessible (débranché ?) : ses fichiers "
                          "restent indexés mais ne comptent pas", root.path))
            continue
        info = resolver.resolve(root.path)
        store_device(gp, info)
        recheck = bool(row["volume_serial"]) and bool(info.volume_serial) and \
            row["volume_serial"] != info.volume_serial
        with gp.tx() as c:
            c.execute("UPDATE gp_library_root SET device_id=?, volume_serial=?, state='ok', "
                      "last_scan=? WHERE root_id=?",
                      (info.device_id, info.volume_serial, stamp.split("#", maxsplit=1)[0],
                       root_id))
            if recheck:
                c.execute("UPDATE gp_local_file SET sha256='', sha256_at='', pixel_hash='', "
                          "phash=NULL, dhash=NULL, ahash=NULL, meta_done=0, state='recheck' "
                          "WHERE root_id=?", (root_id,))
        if recheck:
            res.rechecked_roots.append(root.path)
            sink(LogEvent("warning", "Le support de ce dossier a changé : tout est à revérifier",
                          root.path))
        scanner = Scanner(_scan_config(root, cfg, takeout_dirs))
        for batch in scanner.scan(token, sink):
            keys = [paths.key(f.path) for f in batch]
            q = ",".join("?" * len(keys))
            known = {r["path_key"]: r for r in gp.all(
                f"SELECT file_id, path_key, size, mtime_ns, root_id FROM gp_local_file "
                f"WHERE path_key IN ({q})", keys)}
            with gp.tx() as c:
                for f, k in zip(batch, keys, strict=True):
                    res.files_seen += 1
                    old = known.get(k)
                    name = os.path.basename(f.path)
                    if old is None:
                        c.execute(
                            "INSERT INTO gp_local_file(root_id,path,path_key,name,ext,mime,size,"
                            "mtime_ns,device_id,offline,fs_date,state,seen_scan) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (root_id, f.path, k, name, f.ext, mime_for(f.ext), f.size,
                             f.mtime_ns, info.device_id, int(f.offline), _fs_date(f.mtime_ns),
                             "ok", stamp))
                        res.new += 1
                    elif old["size"] == f.size and old["mtime_ns"] == f.mtime_ns:
                        c.execute("UPDATE gp_local_file SET seen_scan=?, offline=?, device_id=?, "
                                  "root_id=?, state=CASE WHEN state IN ('missing') THEN 'ok' "
                                  "ELSE state END WHERE file_id=?",
                                  (stamp, int(f.offline), info.device_id, root_id,
                                   old["file_id"]))
                        res.unchanged += 1
                    else:
                        c.execute(
                            "UPDATE gp_local_file SET size=?, mtime_ns=?, sha256='', sha256_at='', "
                            "pixel_hash='', phash=NULL, dhash=NULL, ahash=NULL, meta_done=0, "
                            "width=0, height=0, duration=0, exif_date='', fs_date=?, "
                            "state='ok', seen_scan=?, offline=?, device_id=?, root_id=? "
                            "WHERE file_id=?",
                            (f.size, f.mtime_ns, _fs_date(f.mtime_ns), stamp, int(f.offline),
                             info.device_id, root_id, old["file_id"]))
                        res.changed += 1
        res.issues.extend(f"{i.path} : {i.message}" for i in scanner.stats.issues)
        with gp.tx() as c:
            cur = c.execute("UPDATE gp_local_file SET state='missing' WHERE root_id=? AND "
                            "seen_scan<>? AND state<>'missing'", (root_id, stamp))
            res.missing += cur.rowcount
    sink(LogEvent("info", "Indexation locale terminée"))
    return res


def counted_roots_sql(alias: str = "r") -> str:
    """Roots whose files may count as backups: permanent, connected."""
    return f"{alias}.role='permanent' AND {alias}.state='ok'"
