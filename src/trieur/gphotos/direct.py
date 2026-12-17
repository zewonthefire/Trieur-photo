"""Direct mode: inventory of a Google Photos library through the browser, without Takeout.

The account's own browser (dedicated profile, manual sign-in) is driven with user
actions only:

1. the library grid is scrolled from top to bottom and every tile's link and
   accessible label (kind and date) is noted: read-only, nothing is opened;
2. tiles whose date matches the capture date of a local file become candidates;
3. each candidate is opened and its original downloaded into the guarded staging
   folder, hashed (SHA-256), inspected (dimensions, perceptual hashes) and deleted at
   once: nothing of the cloud stays on disk.

The result is written in the same tables as a Takeout import (one import, one virtual
archive of kind ``direct``), so matching, the nine checks, the dry run and the cleanup
work unchanged. Only a SHA-256 equality with a local file ever makes an item eligible,
and the cleanup downloads the original again right before the trash (check 6).

Items already downloaded by an earlier inventory are carried over without being
downloaded again. Items absent from a complete crawl leave every deletion list.
Archived items and the locked folder are not in the grid: direct mode never sees them.
"""

from __future__ import annotations

import bisect
import contextlib
import json
import posixpath
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import IO, Any

from trieur.core.events import (
    ControlToken,
    EventSink,
    LogEvent,
    Phase,
    PhaseEvent,
    ProgressEvent,
    null_sink,
)
from trieur.core.store import now_iso
from trieur.gphotos import imaging
from trieur.gphotos.browser.driver import CloudDriver, DriverStop, GridEntry, StopKind
from trieur.gphotos.browser.selectors import item_id_from_url
from trieur.gphotos.browser.webdriver import AlreadyInTrash
from trieur.gphotos.config import GPhotosConfig
from trieur.gphotos.db import GPStore
from trieur.gphotos.gridlabel import LabelInfo, parse_exif_date, parse_label
from trieur.gphotos.importer import metadata_copy_path
from trieur.gphotos.meta import MediaMeta, from_pillow
from trieur.gphotos.models import AssocState, CloudState, FileRole, is_video_ext

DIRECT_KIND = "direct"
# Videos store their date in UTC, files without EXIF only have a file date: wide window.
LOOSE_WINDOW = timedelta(hours=14)
MAX_CONSECUTIVE_FAILURES = 5


@dataclass
class DirectResult:
    import_id: int | None
    complete: bool = False
    counters: dict[str, int] = field(default_factory=dict)
    messages: list[str] = field(default_factory=list)


class LocalDates:
    """Capture dates of the counted local files, for the candidate pre-filter."""

    def __init__(self, gp: GPStore):
        photos: list[datetime] = []
        loose_photos: list[datetime] = []
        videos: list[datetime] = []
        for r in gp.all(
                "SELECT l.ext, l.exif_date, l.fs_date FROM gp_local_file l "
                "WHERE l.state IN ('ok','recheck') AND (SELECT r.state FROM gp_library_root r "
                "WHERE r.root_id=l.root_id)='ok' AND (SELECT r.role FROM gp_library_root r "
                "WHERE r.root_id=l.root_id)<>'excluded'"):
            exif = parse_exif_date(r["exif_date"])
            fs = parse_exif_date(r["fs_date"])
            if is_video_ext(r["ext"]):
                for d in (exif, fs):
                    if d is not None:
                        videos.append(d)
            elif exif is not None:
                photos.append(exif)
            elif fs is not None:
                loose_photos.append(fs)
        self.photos = sorted(photos)
        self.loose_photos = sorted(loose_photos)
        self.videos = sorted(videos)

    @staticmethod
    def _any(dates: list[datetime], lo: datetime, hi: datetime) -> bool:
        i = bisect.bisect_left(dates, lo)
        return i < len(dates) and dates[i] <= hi

    def is_candidate(self, info: LabelInfo, tolerance_s: int) -> bool:
        if info.when is None:
            return True  # unreadable label: only the download can tell
        tol = timedelta(seconds=max(0, tolerance_s))
        if info.has_seconds:
            lo, hi = info.when - tol, info.when + tol
        elif info.has_time:
            lo, hi = info.when - tol, info.when + timedelta(seconds=59) + tol
        else:
            lo, hi = info.when, info.when + timedelta(days=1) - timedelta(seconds=1)
        wide_lo, wide_hi = lo - LOOSE_WINDOW, hi + LOOSE_WINDOW
        if info.video is not True and (self._any(self.photos, lo, hi) or
                                       self._any(self.loose_photos, wide_lo, wide_hi)):
            return True
        return info.video is not False and self._any(self.videos, wide_lo, wide_hi)


def _wait(token: ControlToken, seconds: float) -> None:
    end = time.monotonic() + max(0.0, seconds)
    while True:
        token.checkpoint()
        left = end - time.monotonic()
        if left <= 0:
            return
        time.sleep(min(0.2, left))


def _ext(name: str) -> str:
    return posixpath.splitext(name)[1].lower()


@dataclass
class _Inspected:
    meta: MediaMeta
    hashes: imaging.ImageHashes | None


def _inspect(name: str, opener: Callable[[], IO[bytes]]) -> _Inspected:
    meta = MediaMeta()
    hashes = None
    ext = _ext(name)
    if is_video_ext(ext):
        return _Inspected(meta, None)
    try:
        with opener() as f:
            meta = from_pillow(f)
        if imaging.decodable(ext):
            with opener() as f:
                hashes = imaging.hash_image(f, with_pixels=True)
    except (OSError, imaging.DecodeError) as exc:
        meta.error = str(exc)
    return _Inspected(meta, hashes)


def taken_ts_of(info: LabelInfo) -> int | None:
    if info.when is None:
        return None
    try:
        return int(info.when.timestamp())  # wall clock read as local time, like the GUI
    except (OverflowError, OSError, ValueError):
        return None


def inventory_direct(gp: GPStore, cfg: GPhotosConfig, email: str, driver: CloudDriver,
                     token: ControlToken | None = None, sink: EventSink = null_sink,
                     more_drivers: Callable[[], CloudDriver] | None = None,
                     ) -> DirectResult:
    """Inventory one account through its browser. Raises DriverStop on a stop condition.

    *more_drivers* opens one more tab of the same browser: originals are then downloaded
    in ``cfg.direct_workers`` tabs at once (each tab still pauses between two downloads).
    """
    token = token or ControlToken()
    account_id = gp.ensure_account(email)
    sink(PhaseEvent(Phase.SCAN, f"Inventaire de Google Photos dans le navigateur : {email}"))
    shown = driver.current_account()
    if shown.strip().casefold() != email.strip().casefold():
        raise DriverStop(StopKind.ACCOUNT_CHANGED, f"{shown} au lieu de {email}")
    problems = driver.conformity_check()
    if problems:
        raise DriverStop(StopKind.UI_CHANGED, "; ".join(problems))

    def should_stop() -> bool:
        token.checkpoint()
        return False

    def progress(n: int) -> None:
        sink(ProgressEvent(Phase.SCAN, n, 0, current=f"{email} — défilement de la grille "
                                                      f"Google Photos (web) — {n} élément(s) "
                                                      f"repéré(s)"))
        if n % 500 < 20:
            sink(LogEvent("info", f"{n} élément(s) repéré(s) dans la bibliothèque de {email}"))

    known = _quick_crawl_known(gp, cfg, account_id)
    if known:
        sink(LogEvent("info", f"Parcours rapide de la grille de {email} : arrêt dès "
                              f"{cfg.direct_quick_known} éléments déjà connus à la suite"))
        listing = driver.list_library(should_stop, progress, known=frozenset(known),
                                      stop_after_known=cfg.direct_quick_known)
    else:
        listing = driver.list_library(should_stop, progress)
    entries = [e for e in listing.entries if item_id_from_url(e.url)]
    res = DirectResult(None, complete=listing.complete)
    counters = res.counters
    counters["grid_items"] = len(entries)
    counters["quick_crawl"] = int(listing.stopped_early)
    counters["full_crawl"] = int(listing.complete)
    if listing.stopped_early:
        # the rest of the grid was known: those items are taken back from the database
        seen = {e.url for e in entries}
        rest = [GridEntry(u, lab) for u, lab in known.items() if u not in seen]
        entries += rest
        counters["quick_known"] = len(rest)
        sink(LogEvent("info", f"Parcours rapide : {len(seen)} élément(s) lus dans la "
                              f"grille, {len(rest)} repris de la base pour {email}"))
    viewers = {gp.ensure_account(v) for v in cfg.viewers_of(email)}
    foreign = _foreign_urls(gp, account_id, entries, viewers)
    acc_cfg = cfg.account(email)
    owners = [gp.ensure_account(o) for o in (acc_cfg.sees_photos_of if acc_cfg else [])
              if cfg.account(o) is not None]
    if foreign and owners:
        # partner sharing declared: the owners' photos are simply not this account's
        partner = _foreign_urls(gp, account_id, entries, set()) & {
            str(r[0]) for r in gp.all(
                f"SELECT url FROM gp_cloud_item WHERE state='present' AND account_id IN "
                f"({','.join('?' * len(owners))})", owners)}
        entries = [e for e in entries if e.url not in partner]
        counters["partner_skipped"] = len(partner)
        foreign -= partner
    if foreign:
        # shared by a partner, or listed under another account by an earlier import: never
        # this account's to clean, so these items are left out instead of refusing it all
        entries = [e for e in entries if e.url not in foreign]
        counters["foreign_skipped"] = len(foreign)
        res.messages.append(
            f"{len(foreign)} élément(s) de la grille appartiennent déjà à un autre compte "
            f"configuré (partage avec un partenaire, ou export Takeout d'un compte ajouté à "
            f"l'autre) : ils sont laissés de côté pour {email}. En cas de partage avec un "
            f"partenaire, indiquez-le dans Sources (« Ce compte voit aussi les photos de »).")
    with gp.tx() as c:
        import_id = int(c.execute(
            "INSERT INTO gp_takeout_import(account_id,started) VALUES(?,?)",
            (account_id, now_iso())).lastrowid or 0)
        archive_id = int(c.execute(
            "INSERT INTO gp_archive(import_id,account_id,path,kind,size,fingerprint) "
            "VALUES(?,?,?,?,0,?)",
            (import_id, account_id, f"google-photos:{account_id}", DIRECT_KIND,
             f"direct:{import_id}:{now_iso()}")).lastrowid or 0)
    res.import_id = import_id
    try:
        _record(gp, cfg, account_id, email, import_id, archive_id, entries, driver, token,
                sink, res, more_drivers)
    except BaseException:
        with gp.tx() as c:
            c.execute("UPDATE gp_takeout_import SET finished=?, state='interrupted', "
                      "counters_json=? WHERE import_id=?",
                      (now_iso(), json.dumps(counters), import_id))
        raise
    if listing.complete:
        with gp.tx() as c:
            cur = c.execute(
                "UPDATE gp_cloud_item SET state=? WHERE account_id=? AND last_import<? "
                "AND state=?", (str(CloudState.GONE), account_id, import_id,
                                str(CloudState.PRESENT)))
            counters["items_gone"] = cur.rowcount
    elif not listing.stopped_early:
        res.messages.append("Parcours de la bibliothèque incomplet : aucun élément n'est "
                            "considéré comme disparu.")
    with gp.tx() as c:
        c.execute("UPDATE gp_takeout_import SET finished=?, state='done', counters_json=? "
                  "WHERE import_id=?", (now_iso(), json.dumps(counters), import_id))
    sink(LogEvent("info", f"Inventaire direct terminé pour {email} : "
                          f"{counters.get('downloaded', 0)} original(aux) vérifié(s)"))
    return res


def _quick_crawl_known(gp: GPStore, cfg: GPhotosConfig, account_id: int) -> dict[str, str]:
    """Links and grid labels of the account's items when a quick crawl is allowed: quick
    crawl on, and a full crawl of this account finished within ``direct_full_crawl_days``
    (it alone sees removals, and it records the labels). Empty otherwise."""
    if not cfg.direct_quick_crawl:
        return {}
    since = (datetime.now(UTC).astimezone() - timedelta(days=cfg.direct_full_crawl_days)
             ).isoformat(timespec="seconds")
    full = gp.scalar("SELECT COUNT(*) FROM gp_takeout_import i JOIN gp_archive a ON "
                     "a.import_id=i.import_id WHERE i.account_id=? AND a.kind=? AND "
                     "i.state='done' AND i.finished>=? AND "
                     "json_extract(i.counters_json, '$.full_crawl')=1",
                     (account_id, DIRECT_KIND, since))
    if not full:
        return {}
    return {str(r[0]): str(r[1]) for r in gp.all(
        "SELECT url, grid_label FROM gp_cloud_item WHERE account_id=? AND state='present' "
        "AND url<>'' AND grid_label<>''", (account_id,))}


def _foreign_urls(gp: GPStore, account_id: int, entries: list[GridEntry],
                  viewers: set[int] | None = None) -> set[str]:
    """Links of the grid already present in another account's inventory.

    Accounts that see this one's photos through partner sharing (*viewers*) do not count:
    the photos are this account's, and :func:`reconcile_partners` takes them back.
    """
    urls = sorted({e.url for e in entries})
    others = sorted(viewers or set())
    skip = f" AND account_id NOT IN ({','.join('?' * len(others))})" if others else ""
    foreign: set[str] = set()
    for i in range(0, len(urls), 500):
        chunk = urls[i : i + 500]
        q = ",".join("?" * len(chunk))
        foreign.update(r[0] for r in gp.all(
            f"SELECT url FROM gp_cloud_item WHERE account_id<>? AND state='present'{skip} AND "
            f"url IN ({q})", [account_id, *others, *chunk]))
    return foreign


def reconcile_partners(gp: GPStore, cfg: GPhotosConfig) -> int:
    """Partner sharing: a photo seen by a viewer account that its owner also has is the
    owner's. It leaves the viewer's lists (state 'gone', flag 'partner'). Returns the count.
    """
    moved = 0
    pairs = [(gp.ensure_account(viewer.email), gp.ensure_account(owner_email))
             for viewer in cfg.accounts for owner_email in viewer.sees_photos_of
             if cfg.account(owner_email) is not None]
    mutual = {(v, o) for v, o in pairs if (o, v) in pairs}
    # both see each other: a photo in both grids has no known owner, so neither cleans it
    targets = [(v, o) for v, o in pairs if (v, o) not in mutual]
    with gp.tx() as c:
        for v, o in sorted(mutual):
            if v < o:
                c.execute("CREATE TEMP TABLE IF NOT EXISTS gp_tmp_shared(url TEXT)")
                c.execute("DELETE FROM gp_tmp_shared")
                c.execute("INSERT INTO gp_tmp_shared SELECT a.url FROM gp_cloud_item a JOIN "
                          "gp_cloud_item b ON b.url=a.url WHERE a.account_id=? AND "
                          "b.account_id=? AND a.state='present' AND b.state='present' AND "
                          "a.url<>''", (v, o))
                cur = c.execute(
                    "UPDATE gp_cloud_item SET state='gone', flags=CASE WHEN flags='' THEN "
                    "'partner' ELSE flags || ',partner' END WHERE account_id IN (?,?) AND "
                    "url IN (SELECT url FROM gp_tmp_shared)", (v, o))
                moved += cur.rowcount
    for v, o in targets:
        with gp.tx() as c:
            cur = c.execute(
                "UPDATE gp_cloud_item SET state='gone', flags=CASE WHEN flags='' THEN "
                "'partner' ELSE flags || ',partner' END WHERE account_id=? AND "
                "state='present' AND url<>'' AND url IN (SELECT url FROM gp_cloud_item "
                "WHERE account_id=? AND state='present')", (v, o))
            moved += cur.rowcount
    return moved


_EXPORT_COLS = ("inner_path,folder,name,ext,size,crc,sha256,width,height,duration,codec,fps,"
                "exif_date,model,pixel_hash,phash,dhash,ahash,meta_done,role,json_id,"
                "assoc_state,item_id,in_album")


def _record(gp: GPStore, cfg: GPhotosConfig, account_id: int, email: str, import_id: int,
            archive_id: int, entries: list[GridEntry], driver: CloudDriver,
            token: ControlToken, sink: EventSink, res: DirectResult,
            more_drivers: Callable[[], CloudDriver] | None = None) -> None:
    counters = res.counters
    # exports downloaded by earlier inventories, carried over as they are
    previous: dict[int, list[Any]] = {}
    for r in gp.all(f"SELECT e.{_EXPORT_COLS.replace(',', ', e.')} FROM gp_export_file e "
                    f"JOIN gp_archive a ON a.archive_id=e.archive_id JOIN gp_cloud_item ci ON "
                    f"ci.item_id=e.item_id WHERE a.kind=? AND ci.account_id=? AND "
                    f"e.import_id=ci.last_import", (DIRECT_KIND, account_id)):
        previous.setdefault(int(r["item_id"]), []).append(r)
    infos: dict[str, LabelInfo] = {}
    item_ids: dict[str, int] = {}
    with gp.tx() as c:
        for e in entries:
            info = parse_label(e.label)
            infos[e.url] = info
            ts = taken_ts_of(info)
            row = c.execute("SELECT item_id FROM gp_cloud_item WHERE account_id=? AND ckey=?",
                            (account_id, e.url)).fetchone()
            if row is None:
                item_ids[e.url] = int(c.execute(
                    "INSERT INTO gp_cloud_item(account_id,ckey,url,title,taken_ts,first_import,"
                    "last_import,state,flags,grid_label) VALUES(?,?,?,'',?,?,?,?,'',?)",
                    (account_id, e.url, e.url, ts, import_id, import_id,
                     str(CloudState.PRESENT), e.label)).lastrowid or 0)
                counters["items_new"] = counters.get("items_new", 0) + 1
            else:
                item_ids[e.url] = int(row[0])
                c.execute("UPDATE gp_cloud_item SET last_import=?, url=?, "
                          "taken_ts=COALESCE(?, taken_ts), state=CASE WHEN state='gone' "
                          "THEN 'present' ELSE state END, grid_label=? WHERE item_id=?",
                          (import_id, e.url, ts, e.label, item_ids[e.url]))
                counters["items_known"] = counters.get("items_known", 0) + 1
        carried = 0
        for e in entries:
            for r in previous.get(item_ids[e.url], []):
                vals = [r[k] for k in _EXPORT_COLS.split(",")]
                c.execute(f"INSERT INTO gp_export_file(import_id,archive_id,{_EXPORT_COLS}) "
                          f"VALUES(?,?,{','.join('?' * len(vals))})",
                          [import_id, archive_id, *vals])
                carried += 1
        counters["carried_files"] = carried
    counters["items"] = len(item_ids)
    # candidates: same capture date as a local file, not downloaded yet
    dates = LocalDates(gp)
    todo = [e for e in entries if item_ids[e.url] not in previous and
            dates.is_candidate(infos[e.url], cfg.direct_date_tolerance_s)]
    counters["candidates"] = len(todo)
    counters["undated"] = sum(1 for i in infos.values() if i.when is None)
    if len(todo) > cfg.direct_max_downloads:
        counters["deferred"] = len(todo) - cfg.direct_max_downloads
        res.messages.append(
            f"{counters['deferred']} candidat(s) seront vérifiés à la prochaine analyse "
            f"(limite de {cfg.direct_max_downloads} téléchargements par analyse).")
        todo = todo[: cfg.direct_max_downloads]
    if not todo:
        return
    sink(PhaseEvent(Phase.HASH, f"Vérification des originaux dans Google Photos : {email}"))
    jobs: queue.SimpleQueue[GridEntry] = queue.SimpleQueue()
    for e in todo:
        jobs.put(e)
    lock = threading.Lock()
    stop = threading.Event()
    errors: list[BaseException] = []
    state = {"failures": 0, "done": 0}

    def bump(key: str, n: int = 1) -> None:
        counters[key] = counters.get(key, 0) + n

    def work(drv: CloudDriver) -> None:
        while not stop.is_set():
            try:
                e = jobs.get_nowait()
            except queue.Empty:
                return
            token.checkpoint()
            sink(ProgressEvent(Phase.HASH, state["done"], len(todo),
                               current=f"{email} — téléchargement et SHA-256 de l'original "
                                       f"(web) — {e.label or e.url}"))
            inspected: dict[str, _Inspected] = {}

            def inspect(name: str, opener: Callable[[], IO[bytes]],
                        store: dict[str, _Inspected] = inspected) -> None:
                store[name] = _inspect(name, opener)

            try:
                drv.open_item(e.url)
                files = drv.download_original(e.url, inspect)
            except AlreadyInTrash:
                with lock:
                    bump("already_trashed")
                    state["done"] += 1
                continue
            except DriverStop as exc:
                if exc.kind not in (StopKind.ITEM_UNIDENTIFIED, StopKind.DOWNLOAD_FAILED):
                    raise
                with lock:
                    state["failures"] += 1
                    state["done"] += 1
                    bump("failed")
                    failures = state["failures"]
                sink(LogEvent("warning", f"Original non vérifié : {exc}", e.url))
                if failures >= MAX_CONSECUTIVE_FAILURES:
                    raise DriverStop(exc.kind, f"{failures} échecs de suite") from exc
                continue
            if files:
                _store_download(gp, account_id, import_id, archive_id, item_ids[e.url], e,
                                infos[e.url], files, inspected)
            with lock:
                state["failures"] = 0
                state["done"] += 1
                done = state["done"]
                if files:
                    bump("downloaded")
                    bump("downloaded_files", len(files))
                    bump("downloaded_bytes", sum(f.size for f in files))
            if done % 25 == 0:
                sink(LogEvent("info", f"{done}/{len(todo)} original(aux) vérifié(s) pour "
                                      f"{email}"))
            if not jobs.empty():
                _wait(token, cfg.direct_interval_s)

    def guarded(drv: CloudDriver) -> None:
        try:
            work(drv)
        except BaseException as exc:  # noqa: BLE001 - re-raised by the caller thread
            with lock:
                errors.append(exc)
            stop.set()

    def extra_worker() -> None:
        # each extra tab is opened, used and closed in its own thread (Playwright rule)
        try:
            drv = more_drivers() if more_drivers is not None else None
        except Exception as exc:  # noqa: BLE001 - fewer tabs, same result
            sink(LogEvent("warning", f"Onglet supplémentaire indisponible : {exc}"))
            return
        if drv is None:
            return
        try:
            guarded(drv)
        finally:
            with contextlib.suppress(Exception):
                drv.close()

    workers = max(1, min(cfg.direct_workers, len(todo))) if more_drivers is not None else 1
    threads = [threading.Thread(target=extra_worker, name=f"gp-direct-tab{i}", daemon=True)
               for i in range(1, workers)]
    for t in threads:
        t.start()
    guarded(driver)
    for t in threads:
        t.join()
    if errors:
        raise errors[0]


def _store_download(gp: GPStore, account_id: int, import_id: int, archive_id: int,
                    item_id: int, entry: GridEntry, info: LabelInfo, files: list[Any],
                    inspected: dict[str, _Inspected]) -> None:
    has_still = any(not is_video_ext(_ext(f.name)) for f in files)
    rows = []
    iid = item_id_from_url(entry.url)
    for i, f in enumerate(files):
        ext = _ext(f.name)
        role = FileRole.COMPANION if (has_still and is_video_ext(ext) and i > 0) \
            else FileRole.ORIGINAL
        ins = inspected.get(f.name) or _Inspected(MediaMeta(), None)
        m, h = ins.meta, ins.hashes
        rows.append((import_id, archive_id, f"direct/{iid}/{f.name}", "direct", f.name, ext,
                     f.size, 0, f.sha256, h.width if h else m.width,
                     h.height if h else m.height, m.duration, m.codec, m.fps, m.exif_date,
                     m.model, h.pixel_hash if h else "", h.phash if h else None,
                     h.dhash if h else None, h.ahash if h else None, 1, str(role), None,
                     str(AssocState.OK), item_id, 0))
    with gp.tx() as c:
        c.executemany(f"INSERT INTO gp_export_file(import_id,archive_id,{_EXPORT_COLS}) "
                      f"VALUES({','.join('?' * 26)})", rows)
        c.execute("UPDATE gp_cloud_item SET title=? WHERE item_id=?", (files[0].name, item_id))
    # preserved metadata: what Google Photos showed, for check 8 and the audit
    target = metadata_copy_path(account_id, entry.url)
    target.parent.mkdir(parents=True, exist_ok=True)
    doc: dict[str, Any] = {"title": files[0].name, "url": entry.url, "source": "trieur-direct",
                           "gridLabel": entry.label, "files": [
                               {"name": f.name, "size": f.size, "sha256": f.sha256}
                               for f in files]}
    ts = taken_ts_of(info)
    if ts is not None:
        doc["photoTakenTime"] = {"timestamp": str(ts)}
    target.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
