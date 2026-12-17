"""Multi-level matching engine between exported cloud media and local media.

Level 1 (same size, same SHA-256) is the only level that can ever lead to an
automated trash action. Levels 2 to 4 only propose candidates for manual review.

Order of work: sizes first (a local file is hashed only when its size exists in an
export, and the reverse), then levels 2 to 4 only for exported files left without a
level 1 match.
"""

from __future__ import annotations

import hashlib
import math
import shutil
import subprocess
import threading
from collections.abc import Callable, Iterable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from trieur.core import hashing, paths
from trieur.core.events import (
    ControlToken,
    EventSink,
    LogEvent,
    Phase,
    PhaseEvent,
    Progress,
    null_sink,
)
from trieur.core.store import now_iso
from trieur.gphotos import imaging, staging
from trieur.gphotos.config import GPhotosConfig
from trieur.gphotos.db import GPStore
from trieur.gphotos.importer import current_exports_sql
from trieur.gphotos.meta import MediaMeta, MetaReader, from_pillow
from trieur.gphotos.models import MatchLevel, is_video_ext
from trieur.gphotos.takeout import TakeoutError, TakeoutSource

MetaReaderFactory = Callable[[], MetaReader]


@dataclass
class MatchResult:
    local_hashed: int = 0
    export_hashed: int = 0
    level_counts: dict[int, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    lost_roots: list[str] = field(default_factory=list)


MAX_LOGGED_UNREADABLE = 20
GIVE_UP_AFTER = 50  # unreadable files in a row, from the start of one source


class SourceCache:
    """Opened Takeout sources by archive id (one handle per thread)."""

    def __init__(self, gp: GPStore):
        self.gp = gp
        self._local = threading.local()
        self._all: list[TakeoutSource] = []
        self._lock = threading.Lock()

    def get(self, archive_id: int) -> TakeoutSource:
        cache: dict[int, TakeoutSource] | None = getattr(self._local, "cache", None)
        if cache is None:
            cache = {}
            self._local.cache = cache
        src = cache.get(archive_id)
        if src is None:
            row = self.gp.one("SELECT path, kind FROM gp_archive WHERE archive_id=?",
                              (archive_id,))
            if row is None or row[1] == "direct":
                raise TakeoutError("élément lu en mode direct : aucun export local à lire")
            src = TakeoutSource(str(row[0]))
            cache[archive_id] = src
            with self._lock:
                self._all.append(src)
        return src

    def close(self) -> None:
        with self._lock:
            for s in self._all:
                s.close()
            self._all.clear()


def _current_present(alias: str = "e") -> str:
    return (f"{current_exports_sql(alias)} AND (SELECT state FROM gp_cloud_item ci2 WHERE "
            f"ci2.item_id={alias}.item_id) IN ('present')")


def _counted_local(alias: str = "l") -> str:
    return (f"{alias}.state IN ('ok','recheck') AND (SELECT r.state FROM gp_library_root r "
            f"WHERE r.root_id={alias}.root_id)='ok' AND (SELECT r.role FROM gp_library_root r "
            f"WHERE r.root_id={alias}.root_id)<>'excluded'")


def _workers_for(cfg: GPhotosConfig, kind: str, model: str, bus: str) -> int:
    if kind == "network":
        return max(1, cfg.hash_workers_network)
    text = f"{model} {bus}".casefold()
    if "ssd" in text or "nvme" in text:
        return max(1, cfg.hash_workers_ssd)
    return max(1, cfg.hash_workers_hdd)


def hash_local_files(gp: GPStore, cfg: GPhotosConfig, file_ids: list[int], token: ControlToken,
                     sink: EventSink, phase_total_bytes: int = 0) -> tuple[int, list[str]]:
    """SHA-256 of local files, in parallel per physical device, reusing the sort cache."""
    rows = []
    for i in range(0, len(file_ids), 500):
        chunk = file_ids[i : i + 500]
        q = ",".join("?" * len(chunk))
        rows += gp.all(f"SELECT l.file_id, l.path, l.path_key, l.size, l.mtime_ns, l.device_id, "
                       f"l.root_id, d.kind, d.model, d.bus FROM gp_local_file l LEFT JOIN "
                       f"gp_device d ON d.device_id=l.device_id WHERE l.file_id IN ({q})", chunk)
    sems: dict[str, threading.Semaphore] = {}
    for r in rows:
        if r["device_id"] not in sems:
            sems[r["device_id"]] = threading.Semaphore(
                _workers_for(cfg, r["kind"] or "", r["model"] or "", r["bus"] or ""))
    total_workers = max(1, sum(s._value for s in sems.values()))
    progress = Progress(sink, Phase.HASH, total=len(rows),
                        bytes_total=sum(int(r["size"]) for r in rows))
    lost_roots: set[int] = set()
    lost_paths: list[str] = []
    lock = threading.Lock()
    done = 0
    hashed: list[tuple[Any, ...]] = []

    def flush() -> None:
        if hashed:
            with gp.tx() as c:
                c.executemany("UPDATE gp_local_file SET sha256=?, sha256_at=?, last_verified=?, "
                              "state=CASE WHEN state='recheck' THEN 'ok' ELSE state END "
                              "WHERE file_id=? AND size=? AND mtime_ns=?", hashed)
            hashed.clear()

    def work(r: Any) -> tuple[Any, str, str]:
        if r["root_id"] in lost_roots:
            return r, "", "lost"
        with sems[r["device_id"]]:
            token.checkpoint()
            cached = gp.store.cache_get(r["path_key"], int(r["size"]), int(r["mtime_ns"]))
            if cached is not None and cached.sha256:
                return r, cached.sha256, ""
            try:
                digest = hashing.sha256_file(r["path"])
            except OSError as exc:
                return r, "", str(exc)
            gp.store.cache_put_hash(r["path_key"], int(r["size"]), int(r["mtime_ns"]),
                                    full=digest)
            return r, digest, ""

    def handle(fut: Future[tuple[Any, str, str]]) -> None:
        nonlocal done
        r, digest, err = fut.result()
        stamp = now_iso()
        with lock:
            done += 1
        if digest:
            hashed.append((digest, stamp, stamp, r["file_id"], r["size"], r["mtime_ns"]))
            if len(hashed) >= 500:
                flush()
        elif err and err != "lost":
            root = gp.one("SELECT path FROM gp_library_root WHERE root_id=?", (r["root_id"],))
            from trieur.gphotos.indexer import root_accessible

            if root is not None and not root_accessible(root["path"]):
                lost_roots.add(r["root_id"])
                lost_paths.append(root["path"])
                with gp.tx() as c:
                    c.execute("UPDATE gp_library_root SET state='disconnected' WHERE root_id=?",
                              (r["root_id"],))
                sink(LogEvent("warning", "Lecteur débranché pendant le calcul des empreintes : "
                              "ses fichiers ne comptent plus jusqu'à son retour", root["path"]))
            else:
                with gp.tx() as c:
                    c.execute("UPDATE gp_local_file SET state='unreadable' WHERE file_id=?",
                              (r["file_id"],))
                sink(LogEvent("warning", f"Fichier local illisible : {err}", r["path"]))
        progress.advance(1, int(r["size"]), current=r["path"])

    try:
        with ThreadPoolExecutor(max_workers=total_workers, thread_name_prefix="gp-hash") as ex:
            pending: set[Future[tuple[Any, str, str]]] = set()
            for r in rows:
                token.checkpoint()
                pending.add(ex.submit(work, r))
                if len(pending) >= total_workers * 4:
                    finished, pending = wait(pending, return_when=FIRST_COMPLETED)
                    for f in finished:
                        handle(f)
            while pending:
                finished, pending = wait(pending, timeout=0.5, return_when=FIRST_COMPLETED)
                for f in finished:
                    handle(f)
    finally:
        flush()  # hashes already computed are kept, even on cancel
    return done, lost_paths


def hash_export_files(gp: GPStore, sources: SourceCache, export_ids: list[int],
                      token: ControlToken, sink: EventSink) -> int:
    rows = []
    for i in range(0, len(export_ids), 500):
        chunk = export_ids[i : i + 500]
        q = ",".join("?" * len(chunk))
        rows += gp.all(f"SELECT export_id, archive_id, inner_path, size, crc FROM gp_export_file "
                       f"WHERE export_id IN ({q})", chunk)
    rows.sort(key=lambda r: (r["archive_id"], r["inner_path"]))
    progress = Progress(sink, Phase.HASH, total=len(rows),
                        bytes_total=sum(int(r["size"]) for r in rows))
    n = 0
    unreadable = 0
    seen: dict[tuple[int, str], str] = {}
    # a source whose first files all fail is given up at once (moved or deleted export)
    tried: dict[int, list[int]] = {}  # archive -> [readable, unreadable]
    given_up: set[int] = set()
    batch: list[tuple[str, int]] = []

    def flush() -> None:
        if batch:
            with gp.tx() as c:
                c.executemany("UPDATE gp_export_file SET sha256=? WHERE export_id=?", batch)
            batch.clear()

    try:
        for r in rows:
            token.checkpoint()
            key = (int(r["archive_id"]), r["inner_path"])
            digest = seen.get(key)
            if digest is None:
                aid = int(r["archive_id"])
                counts = tried.setdefault(aid, [0, 0])
                if aid in given_up:
                    unreadable += 1
                    progress.advance(1, int(r["size"]))
                    continue
                try:
                    digest = sources.get(aid).sha256(r["inner_path"])
                except (OSError, TakeoutError, ValueError) as exc:
                    unreadable += 1
                    counts[1] += 1
                    if unreadable <= MAX_LOGGED_UNREADABLE:
                        sink(LogEvent("warning", f"Entrée Takeout illisible : {exc}",
                                      r["inner_path"]))
                    if counts == [0, GIVE_UP_AFTER]:
                        given_up.add(aid)
                        where = gp.scalar("SELECT path FROM gp_archive WHERE archive_id=?",
                                          (aid,), "")
                        sink(LogEvent("error", f"Source Takeout {where} : aucun des "
                                               f"{GIVE_UP_AFTER} premiers fichiers n'est "
                                               f"lisible, le reste de cette source est "
                                               f"ignoré."))
                    progress.advance(1, int(r["size"]))
                    continue
                counts[0] += 1
                seen[key] = digest
            batch.append((digest, int(r["export_id"])))
            if len(batch) >= 500:
                flush()
            n += 1
            progress.advance(1, int(r["size"]), current=r["inner_path"])
    finally:
        flush()
        if unreadable > MAX_LOGGED_UNREADABLE:
            sink(LogEvent("error", f"{unreadable} fichier(s) Takeout illisible(s) : l'export a "
                                   f"été déplacé, supprimé ou se trouve sur un lecteur en "
                                   f"ligne. Vérifiez les sources, ou retirez-les pour passer "
                                   f"en mode direct."))
    return n


def run_level1(gp: GPStore, cfg: GPhotosConfig, sources: SourceCache, token: ControlToken,
               sink: EventSink, res: MatchResult) -> None:
    sink(PhaseEvent(Phase.HASH, "Comparaison exacte (taille puis SHA-256)"))
    common = (f"SELECT DISTINCT e.size FROM gp_export_file e WHERE {_current_present('e')} "
              f"INTERSECT SELECT DISTINCT l.size FROM gp_local_file l WHERE {_counted_local('l')}")
    sizes = [int(r[0]) for r in gp.all(common)]
    if not sizes:
        return
    gp.conn.execute("CREATE TEMP TABLE IF NOT EXISTS gp_tmp_sizes (size INTEGER PRIMARY KEY)")
    with gp.tx() as c:
        c.execute("DELETE FROM gp_tmp_sizes")
        c.executemany("INSERT OR IGNORE INTO gp_tmp_sizes(size) VALUES(?)", [(s,) for s in sizes])
    local_ids = [int(r[0]) for r in gp.all(
        f"SELECT l.file_id FROM gp_local_file l JOIN gp_tmp_sizes t ON t.size=l.size "
        f"WHERE l.sha256='' AND {_counted_local('l')}")]
    n, lost = hash_local_files(gp, cfg, local_ids, token, sink)
    res.local_hashed += n
    res.lost_roots += lost
    export_ids = [int(r[0]) for r in gp.all(
        f"SELECT e.export_id FROM gp_export_file e JOIN gp_tmp_sizes t ON t.size=e.size "
        f"WHERE e.sha256='' AND {_current_present('e')}")]
    res.export_hashed += hash_export_files(gp, sources, export_ids, token, sink)
    with gp.tx() as c:
        c.execute(
            f"INSERT OR IGNORE INTO gp_match(export_id,file_id,level,score,detail) "
            f"SELECT e.export_id, l.file_id, 1, 1.0, 'sha256' FROM gp_export_file e "
            f"JOIN gp_local_file l ON l.sha256=e.sha256 AND +l.size=+e.size "
            f"WHERE e.sha256<>'' AND {_current_present('e')} AND {_counted_local('l')}")


# ---------------------------------------------------------------------- levels 2-4
def _unmatched_exports(gp: GPStore) -> list[Any]:
    return gp.all(
        f"SELECT e.*, s.taken_ts AS json_taken, s.title AS json_title FROM gp_export_file e "
        f"LEFT JOIN gp_sidecar s ON s.json_id=e.json_id WHERE {_current_present('e')} AND "
        f"NOT EXISTS (SELECT 1 FROM gp_match m WHERE m.export_id=e.export_id AND m.level=1)")


def _read_export_meta(gp: GPStore, sources: SourceCache, reader: MetaReader | None,
                      rows: list[Any], token: ControlToken, sink: EventSink) -> None:
    todo = [r for r in rows if not r["meta_done"]]
    if not todo:
        return
    sink(PhaseEvent(Phase.METADATA, "Lecture des métadonnées des médias exportés"))
    progress = Progress(sink, Phase.METADATA, total=len(todo))
    for r in todo:
        token.checkpoint()
        meta = MediaMeta()
        hashes: imaging.ImageHashes | None = None
        try:
            src = sources.get(int(r["archive_id"]))
            if is_video_ext(r["ext"]):
                if reader is not None and reader.has_exiftool:
                    with staging.materialize(src, r["inner_path"]) as p:
                        for _path, m in reader.read([p], token):
                            meta = m
            else:
                with src.open(r["inner_path"]) as f:
                    meta = from_pillow(f)
                if imaging.decodable(r["ext"]):
                    with src.open(r["inner_path"]) as f:
                        hashes = imaging.hash_image(f, with_pixels=True)
        except (OSError, TakeoutError, imaging.DecodeError, staging.StagingError) as exc:
            meta.error = str(exc)
        with gp.tx() as c:
            c.execute(
                "UPDATE gp_export_file SET width=?, height=?, duration=?, codec=?, fps=?, "
                "exif_date=?, model=?, pixel_hash=?, phash=?, dhash=?, ahash=?, meta_done=1 "
                "WHERE export_id=?",
                (hashes.width if hashes else meta.width, hashes.height if hashes else meta.height,
                 meta.duration, meta.codec, meta.fps, meta.exif_date, meta.model,
                 hashes.pixel_hash if hashes else "", hashes.phash if hashes else None,
                 hashes.dhash if hashes else None, hashes.ahash if hashes else None,
                 r["export_id"]))
        progress.advance(current=r["inner_path"])


def read_local_meta(gp: GPStore, reader: MetaReader, token: ControlToken, sink: EventSink,
                    file_ids: list[int] | None = None) -> int:
    where = f"l.meta_done=0 AND {_counted_local('l')}"
    rows = gp.all(f"SELECT l.file_id, l.path FROM gp_local_file l WHERE {where}")
    if file_ids is not None:
        wanted = set(file_ids)
        rows = [r for r in rows if r["file_id"] in wanted]
    if not rows:
        return 0
    sink(PhaseEvent(Phase.METADATA, "Lecture des métadonnées locales"))
    progress = Progress(sink, Phase.METADATA, total=len(rows))
    by_path = {paths.key(r["path"]): r["file_id"] for r in rows}
    batch: list[tuple[Any, ...]] = []

    def flush() -> None:
        with gp.tx() as c:
            c.executemany(
                "UPDATE gp_local_file SET width=?, height=?, duration=?, codec=?, fps=?, "
                "exif_date=?, model=?, gps_lat=?, gps_lon=?, meta_done=1 WHERE file_id=?",
                batch)
        batch.clear()

    for path, m in reader.read([r["path"] for r in rows], token):
        fid = by_path.get(paths.key(path))
        if fid is None:
            continue
        batch.append((m.width, m.height, m.duration, m.codec, m.fps, m.exif_date, m.model,
                      m.lat, m.lon, fid))
        if len(batch) >= 500:
            flush()
        progress.advance(current=path)
    if batch:
        flush()
    return len(rows)


def _local_image_hashes(gp: GPStore, file_ids: Iterable[int], token: ControlToken,
                        sink: EventSink) -> None:
    ids = list(file_ids)
    if not ids:
        return
    rows = []
    for i in range(0, len(ids), 500):
        chunk = ids[i : i + 500]
        q = ",".join("?" * len(chunk))
        rows += gp.all(f"SELECT file_id, path, ext FROM gp_local_file WHERE phash IS NULL "
                       f"AND file_id IN ({q})", chunk)
    rows = [r for r in rows if imaging.decodable(r["ext"])]
    if not rows:
        return
    progress = Progress(sink, Phase.HASH, total=len(rows))
    for r in rows:
        token.checkpoint()
        try:
            h = imaging.hash_image(paths.fs(r["path"]), with_pixels=True)
            vals: tuple[Any, ...] = (h.pixel_hash, h.phash, h.dhash, h.ahash, h.width, h.height)
            sql = ("UPDATE gp_local_file SET pixel_hash=?, phash=?, dhash=?, ahash=?, "
                   "width=?, height=? WHERE file_id=?")
        except (OSError, imaging.DecodeError):
            vals = ("",)
            sql = "UPDATE gp_local_file SET pixel_hash=?, phash=0 WHERE file_id=?"
        with gp.tx() as c:
            c.execute(sql, (*vals, r["file_id"]))
        progress.advance(current=r["path"])


def _export_date(r: Any) -> datetime | None:
    if r["exif_date"]:
        try:
            return datetime.fromisoformat(r["exif_date"])
        except ValueError:
            pass
    if r["json_taken"]:
        try:
            return datetime.fromtimestamp(int(r["json_taken"]))
        except (OverflowError, OSError, ValueError):
            return None
    return None


def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    rad = math.radians
    dlat, dlon = rad(lat2 - lat1), rad(lon2 - lon1)
    a = math.sin(dlat / 2) ** 2 + math.cos(rad(lat1)) * math.cos(rad(lat2)) * math.sin(
        dlon / 2) ** 2
    return 6371000.0 * 2 * math.asin(min(1.0, math.sqrt(a)))


def metadata_score(exp: Any, loc: Any, export_dt: datetime | None,
                   export_gps: tuple[float | None, float | None]) -> tuple[float, list[str]]:
    """Weighted similarity (0..1) and the list of agreeing criteria."""
    score, why = 0.0, []
    if export_dt is not None and loc["exif_date"]:
        try:
            ld = datetime.fromisoformat(loc["exif_date"])
            if abs((ld - export_dt).total_seconds()) <= 2:
                score += 0.35
                why.append("date")
        except ValueError:
            pass
    en = paths.split_name(exp["json_title"] or exp["name"])[0].casefold()
    ln = paths.split_name(loc["name"])[0].casefold()
    if en and en == ln:
        score += 0.2
        why.append("nom")
    if exp["size"] and abs(int(exp["size"]) - int(loc["size"])) <= 0.01 * int(exp["size"]):
        score += 0.1
        why.append("taille")
    if exp["width"] and exp["width"] == loc["width"] and exp["height"] == loc["height"]:
        score += 0.1
        why.append("dimensions")
    if exp["model"] and exp["model"].casefold() == (loc["model"] or "").casefold():
        score += 0.1
        why.append("appareil")
    lat, lon = export_gps
    if lat is not None and lon is not None and loc["gps_lat"] is not None and \
            _haversine_m(lat, lon, loc["gps_lat"], loc["gps_lon"]) <= 50:
        score += 0.1
        why.append("GPS")
    if exp["duration"] and loc["duration"] and abs(exp["duration"] - loc["duration"]) <= 0.5:
        score += 0.05
        why.append("durée")
    return round(score, 3), why


def video_frames(path: str, duration: float, ffmpeg: str) -> list[int] | None:
    """pHash of 5 frames sampled at 10, 30, 50, 70 and 90 % of the duration."""
    if duration <= 0:
        return None
    out = []
    for frac in (0.1, 0.3, 0.5, 0.7, 0.9):
        try:
            proc = subprocess.run(
                [ffmpeg, "-v", "error", "-ss", f"{duration * frac:.3f}", "-i", path,
                 "-frames:v", "1", "-vf", "scale=32:32,format=gray", "-f", "rawvideo", "-"],
                capture_output=True, timeout=60, check=False)
        except (OSError, subprocess.SubprocessError):
            return None
        if proc.returncode != 0 or len(proc.stdout) < 1024:
            return None
        from PIL import Image

        img = Image.frombytes("L", (32, 32), proc.stdout[:1024])
        out.append(imaging.perceptual(img)[0])
    return out


def run_advanced(gp: GPStore, cfg: GPhotosConfig, sources: SourceCache,
                 reader_factory: MetaReaderFactory | None, token: ControlToken,
                 sink: EventSink, res: MatchResult, ffmpeg: str | None = None) -> None:
    rows = _unmatched_exports(gp)
    if not rows:
        return
    reader = reader_factory() if reader_factory else None
    try:
        _read_export_meta(gp, sources, reader, rows, token, sink)
        if reader is not None:
            read_local_meta(gp, reader, token, sink)
    finally:
        if reader is not None:
            reader.close()
    rows = _unmatched_exports(gp)
    sink(PhaseEvent(Phase.PLAN, "Recherche des correspondances visuelles et des candidats"))
    # local candidates for images: date window or same name
    window = timedelta(days=2)
    wanted: set[int] = set()
    for r in rows:
        if not imaging.decodable(r["ext"]):
            continue
        dt = _export_date(r)
        stem = paths.split_name(r["json_title"] or r["name"])[0]
        if dt is not None:
            lo = (dt - window).strftime("%Y-%m-%d %H:%M:%S")
            hi = (dt + window).strftime("%Y-%m-%d %H:%M:%S")
            for x in gp.all(f"SELECT l.file_id FROM gp_local_file l WHERE {_counted_local('l')} "
                            f"AND ((l.exif_date BETWEEN ? AND ?) OR (l.exif_date='' AND "
                            f"l.fs_date BETWEEN ? AND ?))", (lo, hi, lo, hi)):
                wanted.add(int(x[0]))
        for x in gp.all(f"SELECT l.file_id FROM gp_local_file l WHERE {_counted_local('l')} "
                        f"AND l.name LIKE ?", (stem.replace("%", "") + ".%",)):
            wanted.add(int(x[0]))
    _local_image_hashes(gp, wanted, token, sink)
    index = imaging.PerceptualIndex()
    local_rows: dict[int, Any] = {}
    for x in gp.all(f"SELECT * FROM gp_local_file l WHERE {_counted_local('l')} AND "
                    f"l.phash IS NOT NULL AND l.pixel_hash<>''"):
        index.add(int(x["file_id"]), int(x["phash"]), int(x["dhash"]), int(x["ahash"]))
        local_rows[int(x["file_id"])] = x
    progress = Progress(sink, Phase.PLAN, total=len(rows))
    inserts: list[tuple[int, int, int, float, str]] = []
    for r in rows:
        token.checkpoint()
        progress.advance(current=r["name"])
        best_level = MatchLevel.NONE
        if r["phash"] is not None and r["pixel_hash"]:
            for fid, dp, dd, da in index.query(int(r["phash"]), int(r["dhash"]),
                                               int(r["ahash"]), cfg.phash_threshold,
                                               cfg.dhash_threshold, cfg.ahash_threshold):
                loc = local_rows[fid]
                if loc["pixel_hash"] == r["pixel_hash"]:
                    inserts.append((r["export_id"], fid, int(MatchLevel.PIXELS), 1.0,
                                    "pixels identiques"))
                    best_level = MatchLevel.PIXELS
                else:
                    score = round(1 - (dp + dd + da) / 192, 3)
                    inserts.append((r["export_id"], fid, int(MatchLevel.PERCEPTUAL), score,
                                    f"pHash {dp}, dHash {dd}, aHash {da}"))
                    best_level = min(best_level, MatchLevel.PERCEPTUAL)
        if best_level <= MatchLevel.PERCEPTUAL:
            continue
        # level 4: metadata correlation (images without visual match, videos)
        dt = _export_date(r)
        cands: dict[int, Any] = {}
        if dt is not None:
            lo = (dt - timedelta(seconds=2)).strftime("%Y-%m-%d %H:%M:%S")
            hi = (dt + timedelta(seconds=2)).strftime("%Y-%m-%d %H:%M:%S")
            for x in gp.all(f"SELECT * FROM gp_local_file l WHERE {_counted_local('l')} AND "
                            f"l.exif_date BETWEEN ? AND ?", (lo, hi)):
                cands[int(x["file_id"])] = x
        stem = paths.split_name(r["json_title"] or r["name"])[0]
        for x in gp.all(f"SELECT * FROM gp_local_file l WHERE {_counted_local('l')} AND "
                        f"l.name LIKE ?", (stem.replace("%", "") + ".%",)):
            cands[int(x["file_id"])] = x
        sc = gp.one("SELECT lat, lon FROM gp_sidecar WHERE json_id=?", (r["json_id"],)) \
            if r["json_id"] else None
        gps = (sc["lat"], sc["lon"]) if sc is not None else (None, None)
        for fid, loc in cands.items():
            if is_video_ext(r["ext"]) != is_video_ext(loc["ext"]):
                continue
            score, why = metadata_score(r, loc, dt, gps)
            if is_video_ext(r["ext"]):
                detail = _video_detail(r, loc)
                if ffmpeg and "durée" in why and loc["duration"]:
                    frames = _video_similarity(gp, sources, r, loc, ffmpeg, cfg)
                    if frames is not None and frames:
                        inserts.append((r["export_id"], fid, int(MatchLevel.PERCEPTUAL), score,
                                        "images échantillonnées proches ; encodage différent"))
                        continue
                if score >= 0.35:
                    inserts.append((r["export_id"], fid, int(MatchLevel.METADATA), score,
                                    ", ".join(why) + detail))
            elif score >= 0.5:
                inserts.append((r["export_id"], fid, int(MatchLevel.METADATA), score,
                                ", ".join(why)))
    with gp.tx() as c:
        c.executemany("INSERT OR REPLACE INTO gp_match(export_id,file_id,level,score,detail) "
                      "VALUES(?,?,?,?,?)", inserts)


def _video_detail(exp: Any, loc: Any) -> str:
    diffs = []
    if exp["duration"] and loc["duration"] and abs(exp["duration"] - loc["duration"]) > 0.5:
        diffs.append("durée")
    if exp["width"] and (exp["width"], exp["height"]) != (loc["width"], loc["height"]):
        diffs.append("résolution")
    if exp["codec"] and loc["codec"] and exp["codec"] != loc["codec"]:
        diffs.append("codec")
    if exp["fps"] and loc["fps"] and abs(exp["fps"] - loc["fps"]) > 0.01:
        diffs.append("cadence")
    return f"; encodage différent : {', '.join(diffs)}" if diffs else "; encodage différent"


def _video_similarity(gp: GPStore, sources: SourceCache, exp: Any, loc: Any, ffmpeg: str,
                      cfg: GPhotosConfig) -> bool | None:
    try:
        src = sources.get(int(exp["archive_id"]))
        with staging.materialize(src, exp["inner_path"]) as p:
            a = video_frames(p, float(exp["duration"] or loc["duration"]), ffmpeg)
        b = video_frames(paths.fs(loc["path"]), float(loc["duration"]), ffmpeg)
    except (OSError, TakeoutError, staging.StagingError):
        return None
    if not a or not b or len(a) != len(b):
        return None
    dists = sorted(imaging.hamming(x, y) for x, y in zip(a, b, strict=True))
    # re-encoding blurs small frames: the median of the 5 distances must stay close
    return dists[len(dists) // 2] <= cfg.phash_threshold + 4


def flag_divergent_dates(gp: GPStore) -> int:
    """Items whose EXIF date and photoTakenTime differ by more than 48 hours."""
    n = 0
    for r in gp.all("SELECT e.item_id, e.exif_date, s.taken_ts FROM gp_export_file e JOIN "
                    "gp_sidecar s ON s.json_id=e.json_id WHERE e.exif_date<>'' AND "
                    "s.taken_ts IS NOT NULL AND e.role='original'"):
        try:
            exif = datetime.fromisoformat(r["exif_date"])
            taken = datetime.fromtimestamp(int(r["taken_ts"]))
        except (ValueError, OverflowError, OSError):
            continue
        if abs((exif - taken).total_seconds()) > 48 * 3600:
            flags = str(gp.scalar("SELECT flags FROM gp_cloud_item WHERE item_id=?",
                                  (r["item_id"],), ""))
            if "meta_divergent" not in flags:
                with gp.tx() as c:
                    c.execute("UPDATE gp_cloud_item SET flags=? WHERE item_id=?",
                              (",".join(x for x in (flags, "meta_divergent") if x),
                               r["item_id"]))
                n += 1
    return n


def run_matching(gp: GPStore, cfg: GPhotosConfig, token: ControlToken | None = None,
                 sink: EventSink = null_sink, advanced: bool = True,
                 reader_factory: MetaReaderFactory | None = None,
                 ffmpeg: str | None = None) -> MatchResult:
    token = token or ControlToken()
    res = MatchResult()
    with gp.tx() as c:
        c.execute("DELETE FROM gp_match")
    sources = SourceCache(gp)
    try:
        run_level1(gp, cfg, sources, token, sink, res)
        if advanced:
            if ffmpeg is None:
                ffmpeg = shutil.which("ffmpeg")
            run_advanced(gp, cfg, sources, reader_factory, token, sink, res, ffmpeg)
            flag_divergent_dates(gp)
            # local copies of near-identical photos get their own SHA-256, which the
            # cleanup re-checks right before the trash (only used if similar_cleanup is on)
            todo = [int(r[0]) for r in gp.all(
                "SELECT DISTINCT l.file_id FROM gp_match m JOIN gp_local_file l ON "
                "l.file_id=m.file_id WHERE m.level IN (2,3) AND l.sha256=''")]
            if todo and cfg.similar_cleanup:
                hash_local_files(gp, cfg, todo, token, sink)
    finally:
        sources.close()
    for lvl, n in gp.all("SELECT level, COUNT(DISTINCT export_id) FROM gp_match GROUP BY level"):
        res.level_counts[int(lvl)] = int(n)
    return res


def digest_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
