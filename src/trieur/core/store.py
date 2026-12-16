"""SQLite state store: metadata cache, runs, plan items, journal.

The database lives in the application data directory and is the single source of
truth shared by the preview, the execution, the reports and the GUI.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from trieur.core.models import (
    Action,
    DateSource,
    DuplicateStatus,
    ItemStatus,
    JournalState,
    MediaKind,
    Mode,
    PlanItem,
    Reliability,
    RunInfo,
    RunState,
)

SCHEMA_VERSION = 2

_MIGRATIONS: dict[int, str] = {
    1: """
    CREATE TABLE IF NOT EXISTS file_cache (
        path_key TEXT PRIMARY KEY,
        size INTEGER NOT NULL,
        mtime_ns INTEGER NOT NULL,
        tool_version TEXT NOT NULL DEFAULT '',
        tags_json TEXT,
        partial_hash TEXT,
        sha256 TEXT,
        updated TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS runs (
        run_id TEXT PRIMARY KEY,
        mode TEXT NOT NULL,
        state TEXT NOT NULL,
        started TEXT NOT NULL,
        finished TEXT NOT NULL DEFAULT '',
        fingerprint TEXT NOT NULL DEFAULT '',
        config_json TEXT NOT NULL DEFAULT '{}',
        parent_run TEXT NOT NULL DEFAULT '',
        totals_json TEXT NOT NULL DEFAULT '{}',
        report_dir TEXT NOT NULL DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS plan_items (
        run_id TEXT NOT NULL,
        item_id INTEGER NOT NULL,
        path TEXT NOT NULL,
        path_key TEXT NOT NULL,
        dir_key TEXT NOT NULL,
        name TEXT NOT NULL,
        stem_key TEXT NOT NULL,
        ext TEXT NOT NULL,
        kind TEXT NOT NULL,
        size INTEGER NOT NULL,
        mtime_ns INTEGER NOT NULL,
        offline INTEGER NOT NULL DEFAULT 0,
        master_id INTEGER,
        date TEXT,
        date_source TEXT NOT NULL DEFAULT 'none',
        reliability INTEGER NOT NULL DEFAULT 0,
        date_field TEXT NOT NULL DEFAULT '',
        raw_value TEXT NOT NULL DEFAULT '',
        date_offset TEXT NOT NULL DEFAULT '',
        time_known INTEGER NOT NULL DEFAULT 1,
        rejected_json TEXT NOT NULL DEFAULT '[]',
        auto_date TEXT,
        auto_source TEXT NOT NULL DEFAULT 'none',
        auto_reliability INTEGER NOT NULL DEFAULT 0,
        auto_field TEXT NOT NULL DEFAULT '',
        make TEXT NOT NULL DEFAULT '',
        model TEXT NOT NULL DEFAULT '',
        width INTEGER NOT NULL DEFAULT 0,
        height INTEGER NOT NULL DEFAULT 0,
        file_type TEXT NOT NULL DEFAULT '',
        partial_hash TEXT NOT NULL DEFAULT '',
        sha256 TEXT NOT NULL DEFAULT '',
        dup_status TEXT NOT NULL DEFAULT 'unique',
        dup_group TEXT NOT NULL DEFAULT '',
        variant INTEGER NOT NULL DEFAULT 0,
        renamed INTEGER NOT NULL DEFAULT 0,
        dest_folder TEXT NOT NULL DEFAULT '',
        folder_key TEXT NOT NULL DEFAULT '',
        group_key TEXT NOT NULL DEFAULT '',
        dest_path TEXT NOT NULL DEFAULT '',
        dest_key TEXT NOT NULL DEFAULT '',
        action TEXT NOT NULL DEFAULT 'transfer',
        status TEXT NOT NULL DEFAULT 'planned',
        error TEXT NOT NULL DEFAULT '',
        warnings TEXT NOT NULL DEFAULT '',
        manual_excluded INTEGER NOT NULL DEFAULT 0,
        manual_date INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (run_id, item_id)
    );
    CREATE INDEX IF NOT EXISTS ix_plan_path ON plan_items(run_id, path_key);
    CREATE INDEX IF NOT EXISTS ix_plan_size ON plan_items(run_id, size);
    CREATE INDEX IF NOT EXISTS ix_plan_dest ON plan_items(run_id, dest_key);
    CREATE INDEX IF NOT EXISTS ix_plan_date ON plan_items(run_id, date);
    CREATE INDEX IF NOT EXISTS ix_plan_action ON plan_items(run_id, action);
    CREATE INDEX IF NOT EXISTS ix_plan_master ON plan_items(run_id, master_id);
    CREATE TABLE IF NOT EXISTS journal (
        run_id TEXT NOT NULL,
        item_id INTEGER NOT NULL,
        state TEXT NOT NULL,
        src TEXT NOT NULL,
        dst TEXT NOT NULL,
        temp TEXT NOT NULL DEFAULT '',
        src_hash TEXT NOT NULL DEFAULT '',
        dst_hash TEXT NOT NULL DEFAULT '',
        size INTEGER NOT NULL DEFAULT 0,
        mtime_ns INTEGER NOT NULL DEFAULT 0,
        error TEXT NOT NULL DEFAULT '',
        updated TEXT NOT NULL,
        PRIMARY KEY (run_id, item_id)
    );
    CREATE TABLE IF NOT EXISTS run_dirs (
        run_id TEXT NOT NULL,
        path TEXT NOT NULL,
        PRIMARY KEY (run_id, path)
    );
    """,
    2: """
    CREATE TABLE IF NOT EXISTS dest_index (
        run_id TEXT NOT NULL,
        path TEXT NOT NULL,
        path_key TEXT NOT NULL,
        parent_key TEXT NOT NULL,
        name_key TEXT NOT NULL,
        size INTEGER NOT NULL,
        mtime_ns INTEGER NOT NULL,
        partial_hash TEXT NOT NULL DEFAULT '',
        sha256 TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX IF NOT EXISTS ix_dest_size ON dest_index(run_id, size);
    CREATE INDEX IF NOT EXISTS ix_dest_key ON dest_index(run_id, path_key);
    CREATE INDEX IF NOT EXISTS ix_dest_parent ON dest_index(run_id, parent_key);
    CREATE INDEX IF NOT EXISTS ix_plan_folder ON plan_items(run_id, folder_key, group_key);
    """,
}

PLAN_COLUMNS = (
    "item_id", "path", "name", "ext", "kind", "size", "mtime_ns", "date", "date_source",
    "reliability", "date_field", "dest_path", "dup_status", "dup_group", "renamed", "variant",
    "action", "status", "master_id", "sha256", "error", "warnings", "manual_excluded",
    "manual_date",
)

# Columns the GUI and reports may sort or filter on (whitelist against SQL injection).
SORTABLE = frozenset({
    "name", "path", "kind", "size", "date", "date_source", "reliability", "dest_path",
    "dup_status", "action", "status", "item_id", "ext",
})


def now_iso() -> str:
    return datetime.now(UTC).astimezone().isoformat(timespec="seconds")


def new_run_id(mode: Mode) -> str:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return f"{stamp}-{mode.value}-{uuid.uuid4().hex[:6]}"


def parse_date(text: str | None) -> datetime | None:
    if not text:
        return None
    return datetime.fromisoformat(text)


def format_date(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=None, microsecond=0).isoformat(sep=" ")


@dataclass(frozen=True)
class CacheEntry:
    tags: dict[str, Any] | None
    tool_version: str
    partial_hash: str
    sha256: str


@dataclass(frozen=True)
class ItemQuery:
    """Filter, search and sort for paged plan reads."""

    search: str = ""
    kinds: tuple[str, ...] = ()
    date_sources: tuple[str, ...] = ()
    reliabilities: tuple[int, ...] = ()
    dup_statuses: tuple[str, ...] = ()
    actions: tuple[str, ...] = ()
    statuses: tuple[str, ...] = ()
    only_errors: bool = False
    only_warnings: bool = False
    only_renamed: bool = False
    dest_prefix: str = ""
    sort: str = "item_id"
    descending: bool = False


class Store:
    """Thread-safe wrapper around one SQLite connection per thread."""

    def __init__(self, db_path: Path | str):
        self.path = Path(db_path)
        if str(db_path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._lock = threading.RLock()
        self._all: list[sqlite3.Connection] = []
        self.migrate()

    # ------------------------------------------------------------------ connection
    @property
    def conn(self) -> sqlite3.Connection:
        c: sqlite3.Connection | None = getattr(self._local, "conn", None)
        if c is None:
            c = sqlite3.connect(str(self.path), timeout=60, check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=FULL")
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA temp_store=MEMORY")
            self._local.conn = c
            with self._lock:
                self._all.append(c)
        return c

    def close(self) -> None:
        with self._lock:
            for c in self._all:
                with suppress(sqlite3.Error):
                    c.close()
            self._all.clear()
        self._local = threading.local()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        c = self.conn
        with self._lock:
            c.execute("BEGIN IMMEDIATE")
            try:
                yield c
            except BaseException:
                c.execute("ROLLBACK")
                raise
            c.execute("COMMIT")

    def journal_mode(self) -> str:
        return str(self.conn.execute("PRAGMA journal_mode").fetchone()[0])

    def schema_version(self) -> int:
        return int(self.conn.execute("PRAGMA user_version").fetchone()[0])

    def migrate(self) -> None:
        c = self.conn
        current = self.schema_version()
        for version in sorted(_MIGRATIONS):
            if version > current:
                c.executescript(_MIGRATIONS[version])
                c.execute(f"PRAGMA user_version={version}")
                c.commit()

    # ------------------------------------------------------------------ cache
    def cache_get(self, path_key: str, size: int, mtime_ns: int, tolerance_ns: int = 0,
                  ) -> CacheEntry | None:
        row = self.conn.execute(
            "SELECT size, mtime_ns, tool_version, tags_json, partial_hash, sha256 "
            "FROM file_cache WHERE path_key=?", (path_key,)).fetchone()
        if row is None or row["size"] != size:
            return None
        if abs(row["mtime_ns"] - mtime_ns) > tolerance_ns:
            return None
        tags = json.loads(row["tags_json"]) if row["tags_json"] else None
        return CacheEntry(tags, row["tool_version"], row["partial_hash"] or "",
                          row["sha256"] or "")

    def cache_get_many(self, keys: Sequence[str]) -> dict[str, sqlite3.Row]:
        out: dict[str, sqlite3.Row] = {}
        for i in range(0, len(keys), 500):
            chunk = keys[i : i + 500]
            q = ",".join("?" * len(chunk))
            for row in self.conn.execute(
                f"SELECT * FROM file_cache WHERE path_key IN ({q})", chunk):
                out[row["path_key"]] = row
        return out

    def cache_put_tags(self, rows: Iterable[tuple[str, int, int, str, dict[str, Any]]]) -> None:
        """Insert or refresh metadata; resets hashes when size or mtime changed."""
        ts = now_iso()
        with self.tx() as c:
            for path_key, size, mtime_ns, version, tags in rows:
                c.execute(
                    "INSERT INTO file_cache(path_key,size,mtime_ns,tool_version,tags_json,"
                    "updated) VALUES(?,?,?,?,?,?) ON CONFLICT(path_key) DO UPDATE SET "
                    "partial_hash=CASE WHEN size=excluded.size AND mtime_ns=excluded.mtime_ns "
                    "THEN partial_hash ELSE NULL END, "
                    "sha256=CASE WHEN size=excluded.size AND mtime_ns=excluded.mtime_ns "
                    "THEN sha256 ELSE NULL END, "
                    "size=excluded.size, mtime_ns=excluded.mtime_ns, "
                    "tool_version=excluded.tool_version, tags_json=excluded.tags_json, "
                    "updated=excluded.updated",
                    (path_key, size, mtime_ns, version, json.dumps(tags, ensure_ascii=False), ts))

    def cache_put_hash(self, path_key: str, size: int, mtime_ns: int, *, partial: str = "",
                       full: str = "") -> None:
        ts = now_iso()
        with self.tx() as c:
            c.execute(
                "INSERT INTO file_cache(path_key,size,mtime_ns,partial_hash,sha256,updated) "
                "VALUES(?,?,?,?,?,?) ON CONFLICT(path_key) DO UPDATE SET "
                "partial_hash=CASE WHEN ?<>'' THEN ? ELSE partial_hash END, "
                "sha256=CASE WHEN ?<>'' THEN ? ELSE sha256 END, updated=? "
                "WHERE size=excluded.size AND mtime_ns=excluded.mtime_ns",
                (path_key, size, mtime_ns, partial or None, full or None, ts,
                 partial, partial, full, full, ts))

    def cache_purge_missing(self, exists: Any) -> int:
        """Delete cache rows whose file no longer exists (``exists(path_key) -> bool``)."""
        dead = [r[0] for r in self.conn.execute("SELECT path_key FROM file_cache")
                if not exists(r[0])]
        with self.tx() as c:
            c.executemany("DELETE FROM file_cache WHERE path_key=?", [(k,) for k in dead])
        return len(dead)

    def cache_count(self) -> int:
        return int(self.conn.execute("SELECT COUNT(*) FROM file_cache").fetchone()[0])

    # ------------------------------------------------------------------ runs
    def create_run(self, mode: Mode, config_json: str, fingerprint: str, parent: str = "",
                   report_dir: str = "") -> str:
        run_id = new_run_id(mode)
        with self.tx() as c:
            c.execute(
                "INSERT INTO runs(run_id,mode,state,started,fingerprint,config_json,parent_run,"
                "report_dir) VALUES(?,?,?,?,?,?,?,?)",
                (run_id, mode.value, RunState.RUNNING.value, now_iso(), fingerprint,
                 config_json, parent, report_dir))
        return run_id

    def set_run_state(self, run_id: str, state: RunState, totals: dict[str, Any] | None = None,
                      ) -> None:
        finished = "" if state == RunState.RUNNING else now_iso()
        with self.tx() as c:
            if totals is None:
                c.execute("UPDATE runs SET state=?, finished=? WHERE run_id=?",
                          (state.value, finished, run_id))
            else:
                c.execute("UPDATE runs SET state=?, finished=?, totals_json=? WHERE run_id=?",
                          (state.value, finished, json.dumps(totals), run_id))

    def set_run_report_dir(self, run_id: str, report_dir: str) -> None:
        with self.tx() as c:
            c.execute("UPDATE runs SET report_dir=? WHERE run_id=?", (report_dir, run_id))

    def get_run(self, run_id: str) -> RunInfo | None:
        row = self.conn.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
        return _run(row) if row else None

    def list_runs(self, limit: int = 500) -> list[RunInfo]:
        rows = self.conn.execute(
            "SELECT * FROM runs ORDER BY started DESC, run_id DESC LIMIT ?", (limit,))
        return [_run(r) for r in rows]

    def runs_in_state(self, state: RunState) -> list[RunInfo]:
        rows = self.conn.execute("SELECT * FROM runs WHERE state=? ORDER BY started",
                                 (state.value,))
        return [_run(r) for r in rows]

    # ------------------------------------------------------------------ plan items
    def insert_items(self, rows: Iterable[dict[str, Any]]) -> None:
        batch: list[dict[str, Any]] = []
        for r in rows:
            batch.append(r)
            if len(batch) >= 1000:
                self._insert_batch(batch)
                batch = []
        if batch:
            self._insert_batch(batch)

    def _insert_batch(self, batch: list[dict[str, Any]]) -> None:
        cols = list(batch[0].keys())
        sql = (f"INSERT INTO plan_items({','.join(cols)}) "
               f"VALUES({','.join(':' + c for c in cols)})")
        with self.tx() as c:
            c.executemany(sql, batch)

    def update_items(self, run_id: str, updates: Iterable[tuple[int, dict[str, Any]]]) -> None:
        pending: list[tuple[int, dict[str, Any]]] = []
        for u in updates:
            pending.append(u)
            if len(pending) >= 1000:
                self._update_batch(run_id, pending)
                pending = []
        if pending:
            self._update_batch(run_id, pending)

    def _update_batch(self, run_id: str, batch: list[tuple[int, dict[str, Any]]]) -> None:
        with self.tx() as c:
            for item_id, values in batch:
                sets = ",".join(f"{k}=?" for k in values)
                c.execute(f"UPDATE plan_items SET {sets} WHERE run_id=? AND item_id=?",
                          (*values.values(), run_id, item_id))

    def item_rows(self, run_id: str, where: str = "", params: Sequence[Any] = (),
                  order: str = "item_id") -> Iterator[sqlite3.Row]:
        sql = f"SELECT * FROM plan_items WHERE run_id=? {('AND ' + where) if where else ''} "
        sql += f"ORDER BY {order}"
        cur = self.conn.cursor()
        cur.execute(sql, (run_id, *params))
        while True:
            rows = cur.fetchmany(2000)
            if not rows:
                break
            yield from rows

    def get_item(self, run_id: str, item_id: int) -> sqlite3.Row | None:
        row: sqlite3.Row | None = self.conn.execute(
            "SELECT * FROM plan_items WHERE run_id=? AND item_id=?", (run_id, item_id)).fetchone()
        return row

    def count_items(self, run_id: str, q: ItemQuery | None = None) -> int:
        where, params = _where(q or ItemQuery())
        row = self.conn.execute(f"SELECT COUNT(*) FROM plan_items WHERE run_id=? {where}",
                                (run_id, *params)).fetchone()
        return int(row[0])

    def query_items(self, run_id: str, q: ItemQuery, offset: int, limit: int) -> list[PlanItem]:
        where, params = _where(q)
        sort = q.sort if q.sort in SORTABLE else "item_id"
        direction = "DESC" if q.descending else "ASC"
        collate = " COLLATE NOCASE" if sort in ("name", "path", "dest_path") else ""
        rows = self.conn.execute(
            f"SELECT * FROM plan_items WHERE run_id=? {where} "
            f"ORDER BY {sort}{collate} {direction}, item_id {direction} LIMIT ? OFFSET ?",
            (run_id, *params, limit, offset))
        return [row_to_item(r) for r in rows]

    def copy_plan(self, src_run: str, dst_run: str) -> None:
        cols = [r[1] for r in self.conn.execute("PRAGMA table_info(plan_items)")]
        rest = [c for c in cols if c != "run_id"]
        with self.tx() as c:
            c.execute(f"INSERT INTO plan_items(run_id,{','.join(rest)}) "
                      f"SELECT ?,{','.join(rest)} FROM plan_items WHERE run_id=?",
                      (dst_run, src_run))

    # ------------------------------------------------------------------ journal
    def journal_set(self, run_id: str, item_id: int, state: JournalState, *, src: str = "",
                    dst: str = "", temp: str | None = None, src_hash: str | None = None,
                    dst_hash: str | None = None, size: int | None = None,
                    mtime_ns: int | None = None, error: str | None = None) -> None:
        """Write a journal state durably (synchronous=FULL) before the matching action."""
        ts = now_iso()
        with self.tx() as c:
            exists = c.execute("SELECT 1 FROM journal WHERE run_id=? AND item_id=?",
                               (run_id, item_id)).fetchone()
            if exists is None:
                c.execute(
                    "INSERT INTO journal(run_id,item_id,state,src,dst,temp,src_hash,dst_hash,"
                    "size,mtime_ns,error,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (run_id, item_id, state.value, src, dst, temp or "", src_hash or "",
                     dst_hash or "", size or 0, mtime_ns or 0, error or "", ts))
                return
            sets = ["state=?", "updated=?"]
            vals: list[Any] = [state.value, ts]
            for col, val in (("src", src or None), ("dst", dst or None), ("temp", temp),
                             ("src_hash", src_hash), ("dst_hash", dst_hash), ("size", size),
                             ("mtime_ns", mtime_ns), ("error", error)):
                if val is not None:
                    sets.append(f"{col}=?")
                    vals.append(val)
            c.execute(f"UPDATE journal SET {','.join(sets)} WHERE run_id=? AND item_id=?",
                      (*vals, run_id, item_id))

    def journal_get(self, run_id: str, item_id: int) -> sqlite3.Row | None:
        row: sqlite3.Row | None = self.conn.execute(
            "SELECT * FROM journal WHERE run_id=? AND item_id=?", (run_id, item_id)).fetchone()
        return row

    def journal_rows(self, run_id: str) -> list[sqlite3.Row]:
        return list(self.conn.execute(
            "SELECT * FROM journal WHERE run_id=? ORDER BY item_id", (run_id,)))

    def journal_counts(self, run_id: str) -> dict[str, int]:
        return {r[0]: r[1] for r in self.conn.execute(
            "SELECT state, COUNT(*) FROM journal WHERE run_id=? GROUP BY state", (run_id,))}

    def add_run_dir(self, run_id: str, path: str) -> None:
        with self.tx() as c:
            c.execute("INSERT OR IGNORE INTO run_dirs(run_id,path) VALUES(?,?)", (run_id, path))

    def run_dirs(self, run_id: str) -> list[str]:
        return [r[0] for r in self.conn.execute(
            "SELECT path FROM run_dirs WHERE run_id=? ORDER BY length(path) DESC, path DESC",
            (run_id,))]

    # ------------------------------------------------------------------ destination index
    def clear_dest_index(self, run_id: str) -> None:
        with self.tx() as c:
            c.execute("DELETE FROM dest_index WHERE run_id=?", (run_id,))

    def add_dest_files(self, run_id: str,
                       rows: Iterable[tuple[str, str, str, str, int, int]]) -> None:
        """rows: (path, path_key, parent_key, name_key, size, mtime_ns)."""
        batch = list(rows)
        if not batch:
            return
        with self.tx() as c:
            c.executemany(
                "INSERT INTO dest_index(run_id,path,path_key,parent_key,name_key,size,mtime_ns) "
                "VALUES(?,?,?,?,?,?,?)", [(run_id, *r) for r in batch])

    def dest_names(self, run_id: str, parent_key: str) -> set[str]:
        return {r[0] for r in self.conn.execute(
            "SELECT name_key FROM dest_index WHERE run_id=? AND parent_key=?",
            (run_id, parent_key))}

    @contextmanager
    def reader(self) -> Iterator[sqlite3.Connection]:
        """Separate connection giving a stable snapshot while the plan is updated."""
        c = sqlite3.connect(str(self.path), timeout=60)
        c.row_factory = sqlite3.Row
        try:
            c.execute("BEGIN")
            yield c
        finally:
            c.close()


def _run(row: sqlite3.Row) -> RunInfo:
    return RunInfo(
        run_id=row["run_id"], mode=Mode(row["mode"]), state=RunState(row["state"]),
        started=row["started"], finished=row["finished"], fingerprint=row["fingerprint"],
        config_json=row["config_json"], parent_run=row["parent_run"],
        totals_json=row["totals_json"], report_dir=row["report_dir"])


def row_to_item(r: sqlite3.Row) -> PlanItem:
    return PlanItem(
        item_id=r["item_id"], path=r["path"], name=r["name"], ext=r["ext"],
        kind=MediaKind(r["kind"]), size=r["size"], mtime_ns=r["mtime_ns"],
        date=parse_date(r["date"]), date_source=DateSource(r["date_source"]),
        reliability=Reliability(r["reliability"]), date_field=r["date_field"],
        dest_path=r["dest_path"], dup_status=DuplicateStatus(r["dup_status"]),
        dup_group=r["dup_group"], renamed=bool(r["renamed"]), variant=bool(r["variant"]),
        action=Action(r["action"]), status=ItemStatus(r["status"]), master_id=r["master_id"],
        sha256=r["sha256"], error=r["error"], warnings=r["warnings"],
        manual_excluded=bool(r["manual_excluded"]), manual_date=bool(r["manual_date"]))


def _in(col: str, values: Sequence[Any], params: list[Any]) -> str:
    params.extend(values)
    return f"{col} IN ({','.join('?' * len(values))})"


def _where(q: ItemQuery) -> tuple[str, list[Any]]:
    parts: list[str] = []
    params: list[Any] = []
    if q.search:
        parts.append("(name LIKE ? ESCAPE '\\' OR path LIKE ? ESCAPE '\\' "
                     "OR dest_path LIKE ? ESCAPE '\\')")
        pattern = "%" + q.search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern += "%"
        params.extend([pattern, pattern, pattern])
    if q.kinds:
        parts.append(_in("kind", q.kinds, params))
    if q.date_sources:
        parts.append(_in("date_source", q.date_sources, params))
    if q.reliabilities:
        parts.append(_in("reliability", q.reliabilities, params))
    if q.dup_statuses:
        parts.append(_in("dup_status", q.dup_statuses, params))
    if q.actions:
        parts.append(_in("action", q.actions, params))
    if q.statuses:
        parts.append(_in("status", q.statuses, params))
    if q.only_errors:
        parts.append("error<>''")
    if q.only_warnings:
        parts.append("warnings<>''")
    if q.only_renamed:
        parts.append("renamed=1")
    if q.dest_prefix:
        p = q.dest_prefix.rstrip("/\\")
        parts.append("(dest_key=? OR dest_key LIKE ? ESCAPE '\\')")
        k = p.casefold().replace("\\", "/")
        params.append(k)
        params.append(k.replace("%", "\\%").replace("_", "\\_") + "/%")
    if not parts:
        return "", params
    return "AND " + " AND ".join(parts), params
