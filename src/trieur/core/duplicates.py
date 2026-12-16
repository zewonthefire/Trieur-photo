"""Exact-duplicate detection in three passes: size, partial hash, full SHA-256.

A file whose size is unique (among the sources and the existing destination) is
never hashed. Hashes are cached with the metadata cache key, so a second preview
of an unchanged collection does not read file contents again.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from trieur.core import paths
from trieur.core.events import ControlToken, EventSink, Phase, Progress
from trieur.core.hashing import partial_hash, sha256_file
from trieur.core.scanner import walk_destination
from trieur.core.store import Store

MTIME_TOLERANCE_NS = 2_000_000_000

_ELIGIBLE = ("kind<>'sidecar' AND action NOT IN ('error','skip_offline') "
             "AND offline=0")


def index_destination(store: Store, run_id: str, destination: str,
                      token: ControlToken) -> int:
    """Record the files already present in the destination (read-only)."""
    store.clear_dest_index(run_id)
    batch: list[tuple[str, str, str, str, int, int]] = []
    n = 0
    for path, size, mtime_ns in walk_destination(destination, token):
        batch.append((path, paths.key(path), paths.key(os.path.dirname(path)),
                      paths.name_key(os.path.basename(path)), size, mtime_ns))
        if len(batch) >= 1000:
            store.add_dest_files(run_id, batch)
            n += len(batch)
            batch = []
    store.add_dest_files(run_id, batch)
    return n + len(batch)


def _cached(store: Store, path_key: str, size: int, mtime_ns: int) -> tuple[str, str]:
    entry = store.cache_get(path_key, size, mtime_ns, MTIME_TOLERANCE_NS)
    if entry is None:
        return "", ""
    return entry.partial_hash, entry.sha256


def detect(store: Store, run_id: str, token: ControlToken, sink: EventSink,
           workers: int = 2) -> None:
    """Fill ``partial_hash`` / ``sha256`` for every file whose size is shared."""
    c = store.conn
    sizes = [r[0] for r in c.execute(
        f"""SELECT size FROM (
              SELECT size FROM plan_items WHERE run_id=? AND {_ELIGIBLE}
              UNION ALL SELECT size FROM dest_index WHERE run_id=?)
            GROUP BY size HAVING COUNT(*) > 1""", (run_id, run_id))]
    if not sizes:
        return
    c.execute("CREATE TEMP TABLE IF NOT EXISTS dup_sizes(size INTEGER PRIMARY KEY)")
    c.execute("DELETE FROM dup_sizes")
    c.executemany("INSERT INTO dup_sizes(size) VALUES(?)", [(s,) for s in sizes])
    c.commit()
    src = [(r["item_id"], r["path"], r["path_key"], r["size"], r["mtime_ns"]) for r in c.execute(
        f"SELECT item_id, path, path_key, size, mtime_ns FROM plan_items WHERE run_id=? "
        f"AND {_ELIGIBLE} AND size IN (SELECT size FROM dup_sizes)", (run_id,))]
    dst = [(r["rowid"], r["path"], r["path_key"], r["size"], r["mtime_ns"]) for r in c.execute(
        "SELECT rowid, path, path_key, size, mtime_ns FROM dest_index d WHERE run_id=? "
        "AND size IN (SELECT size FROM dup_sizes) AND NOT EXISTS (SELECT 1 FROM plan_items p "
        "WHERE p.run_id=d.run_id AND p.path_key=d.path_key)", (run_id,))]

    # ---- pass 2: partial hashes
    entries: list[tuple[str, int, str, str, int, int]] = (
        [("src", *e) for e in src] + [("dst", *e) for e in dst])
    total_bytes = sum(e[4] for e in entries)
    progress = Progress(sink, Phase.HASH, total=len(entries), bytes_total=total_bytes)
    partials: dict[tuple[str, int], str] = {}
    fulls: dict[tuple[str, int], str] = {}
    errors: dict[int, str] = {}

    def run(fn: Callable[[tuple[str, int, str, str, int, int]], None],
            items: list[tuple[str, int, str, str, int, int]]) -> None:
        with ThreadPoolExecutor(max_workers=max(1, workers),
                                thread_name_prefix="hash") as ex:
            futures = []
            for e in items:
                token.checkpoint()
                futures.append(ex.submit(fn, e))
            for fut in futures:
                fut.result()

    def do_partial(e: tuple[str, int, str, str, int, int]) -> None:
        side, ident, path, key, size, mtime_ns = e
        token.wait_while_paused()
        if token.cancelled:
            return
        cp, cf = _cached(store, key, size, mtime_ns)
        if cf:
            fulls[(side, ident)] = cf
        if cp:
            partials[(side, ident)] = cp
        else:
            try:
                ph = partial_hash(path, size)
                partials[(side, ident)] = ph
                store.cache_put_hash(key, size, mtime_ns, partial=ph)
            except OSError as exc:
                if side == "src":
                    errors[ident] = f"Lecture impossible : {exc}"
        progress.advance(1, min(size, 2 << 20), current=path)

    run(do_partial, entries)
    token.checkpoint()

    groups: dict[tuple[int, str], list[tuple[str, int, str, str, int, int]]] = {}
    for e in entries:
        ph = partials.get((e[0], e[1]))
        if ph:
            groups.setdefault((e[4], ph), []).append(e)
    need_full = [e for g in groups.values() if len(g) > 1 for e in g
                 if (e[0], e[1]) not in fulls]

    # ---- pass 3: full hashes
    progress = Progress(sink, Phase.HASH, total=len(need_full),
                        bytes_total=sum(e[4] for e in need_full))

    def do_full(e: tuple[str, int, str, str, int, int]) -> None:
        side, ident, path, key, size, mtime_ns = e
        token.wait_while_paused()
        if token.cancelled:
            return
        try:
            digest = sha256_file(path)
            fulls[(side, ident)] = digest
            store.cache_put_hash(key, size, mtime_ns, full=digest)
        except OSError as exc:
            if side == "src":
                errors[ident] = f"Lecture impossible : {exc}"
        progress.advance(1, size, current=path)

    run(do_full, need_full)
    token.checkpoint()

    # Only keep full hashes of files whose (size, partial) group has several members.
    multi = {(e[0], e[1]) for g in groups.values() if len(g) > 1 for e in g}
    src_updates = []
    for side, ident, *_ in entries:
        if side != "src":
            continue
        vals: dict[str, object] = {"partial_hash": partials.get((side, ident), "")}
        if (side, ident) in multi:
            vals["sha256"] = fulls.get((side, ident), "")
        if ident in errors:
            vals["error"] = errors[ident]
            vals["action"] = "error"
        src_updates.append((ident, vals))
    store.update_items(run_id, src_updates)
    with store.tx() as tx:
        for side, ident, *_ in entries:
            if side == "dst" and (side, ident) in multi:
                tx.execute("UPDATE dest_index SET sha256=? WHERE rowid=?",
                           (fulls.get((side, ident), ""), ident))
