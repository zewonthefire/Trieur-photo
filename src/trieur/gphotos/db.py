"""Tables ``gp_*`` added to the application's SQLite database.

The module keeps its own schema version in ``gp_schema`` so that the sorting engine's
migrations (``PRAGMA user_version``) are left untouched: opening a 1.1.0 database adds
tables, never changes an existing one. ``gp_action`` is append-only: triggers refuse
any UPDATE or DELETE, so every state change of the audit trail is a new row.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from typing import Any

from trieur.core.store import Store, now_iso

GP_SCHEMA_VERSION = 2

_GP_MIGRATIONS: dict[int, str] = {
    1: """
    CREATE TABLE IF NOT EXISTS gp_account (
        account_id INTEGER PRIMARY KEY,
        email TEXT NOT NULL,
        email_key TEXT NOT NULL UNIQUE,
        label TEXT NOT NULL DEFAULT '',
        created TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS gp_device (
        device_id TEXT PRIMARY KEY,
        kind TEXT NOT NULL,
        model TEXT NOT NULL DEFAULT '',
        bus TEXT NOT NULL DEFAULT '',
        verified INTEGER NOT NULL DEFAULT 0,
        attested INTEGER NOT NULL DEFAULT 0,
        detail TEXT NOT NULL DEFAULT '',
        updated TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS gp_library_root (
        root_id INTEGER PRIMARY KEY,
        path TEXT NOT NULL,
        path_key TEXT NOT NULL UNIQUE,
        role TEXT NOT NULL,
        device_id TEXT NOT NULL DEFAULT '',
        volume_serial TEXT NOT NULL DEFAULT '',
        validated TEXT NOT NULL DEFAULT '',
        state TEXT NOT NULL DEFAULT 'ok',
        last_scan TEXT NOT NULL DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS gp_local_file (
        file_id INTEGER PRIMARY KEY,
        root_id INTEGER NOT NULL,
        path TEXT NOT NULL,
        path_key TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL,
        ext TEXT NOT NULL,
        mime TEXT NOT NULL DEFAULT '',
        size INTEGER NOT NULL,
        ctime_ns INTEGER NOT NULL DEFAULT 0,
        mtime_ns INTEGER NOT NULL,
        sha256 TEXT NOT NULL DEFAULT '',
        sha256_at TEXT NOT NULL DEFAULT '',
        pixel_hash TEXT NOT NULL DEFAULT '',
        phash INTEGER,
        dhash INTEGER,
        ahash INTEGER,
        width INTEGER NOT NULL DEFAULT 0,
        height INTEGER NOT NULL DEFAULT 0,
        duration REAL NOT NULL DEFAULT 0,
        codec TEXT NOT NULL DEFAULT '',
        fps REAL NOT NULL DEFAULT 0,
        exif_date TEXT NOT NULL DEFAULT '',
        fs_date TEXT NOT NULL DEFAULT '',
        gps_lat REAL,
        gps_lon REAL,
        model TEXT NOT NULL DEFAULT '',
        device_id TEXT NOT NULL DEFAULT '',
        offline INTEGER NOT NULL DEFAULT 0,
        meta_done INTEGER NOT NULL DEFAULT 0,
        last_verified TEXT NOT NULL DEFAULT '',
        state TEXT NOT NULL DEFAULT 'ok',
        seen_scan TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX IF NOT EXISTS ix_gp_local_size ON gp_local_file(size);
    CREATE INDEX IF NOT EXISTS ix_gp_local_sha ON gp_local_file(sha256);
    CREATE INDEX IF NOT EXISTS ix_gp_local_date ON gp_local_file(exif_date);
    CREATE INDEX IF NOT EXISTS ix_gp_local_root ON gp_local_file(root_id);
    CREATE INDEX IF NOT EXISTS ix_gp_local_dims ON gp_local_file(width, height);
    CREATE TABLE IF NOT EXISTS gp_takeout_import (
        import_id INTEGER PRIMARY KEY,
        account_id INTEGER NOT NULL REFERENCES gp_account(account_id),
        started TEXT NOT NULL,
        finished TEXT NOT NULL DEFAULT '',
        state TEXT NOT NULL DEFAULT 'running',
        counters_json TEXT NOT NULL DEFAULT '{}'
    );
    CREATE TABLE IF NOT EXISTS gp_archive (
        archive_id INTEGER PRIMARY KEY,
        import_id INTEGER NOT NULL REFERENCES gp_takeout_import(import_id),
        account_id INTEGER NOT NULL,
        path TEXT NOT NULL,
        kind TEXT NOT NULL,
        size INTEGER NOT NULL DEFAULT 0,
        fingerprint TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS ix_gp_archive_fp ON gp_archive(account_id, fingerprint);
    CREATE TABLE IF NOT EXISTS gp_sidecar (
        json_id INTEGER PRIMARY KEY,
        import_id INTEGER NOT NULL,
        archive_id INTEGER NOT NULL,
        inner_path TEXT NOT NULL,
        folder TEXT NOT NULL,
        name TEXT NOT NULL,
        raw TEXT NOT NULL,
        parse_state TEXT NOT NULL,
        title TEXT NOT NULL DEFAULT '',
        taken_ts INTEGER,
        created_ts INTEGER,
        description TEXT NOT NULL DEFAULT '',
        lat REAL,
        lon REAL,
        url TEXT NOT NULL DEFAULT '',
        origin TEXT NOT NULL DEFAULT '',
        archived_path TEXT NOT NULL DEFAULT '',
        is_album_meta INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX IF NOT EXISTS ix_gp_sidecar_folder ON gp_sidecar(import_id, folder);
    CREATE TABLE IF NOT EXISTS gp_cloud_item (
        item_id INTEGER PRIMARY KEY,
        account_id INTEGER NOT NULL REFERENCES gp_account(account_id),
        ckey TEXT NOT NULL,
        url TEXT NOT NULL DEFAULT '',
        title TEXT NOT NULL DEFAULT '',
        taken_ts INTEGER,
        first_import INTEGER NOT NULL,
        last_import INTEGER NOT NULL,
        state TEXT NOT NULL DEFAULT 'present',
        cloud_verified_at TEXT NOT NULL DEFAULT '',
        decision TEXT NOT NULL DEFAULT '',
        decision_at TEXT NOT NULL DEFAULT '',
        flags TEXT NOT NULL DEFAULT '',
        UNIQUE(account_id, ckey)
    );
    CREATE INDEX IF NOT EXISTS ix_gp_item_url ON gp_cloud_item(url);
    CREATE TABLE IF NOT EXISTS gp_export_file (
        export_id INTEGER PRIMARY KEY,
        import_id INTEGER NOT NULL,
        archive_id INTEGER NOT NULL,
        inner_path TEXT NOT NULL,
        folder TEXT NOT NULL,
        name TEXT NOT NULL,
        ext TEXT NOT NULL,
        size INTEGER NOT NULL,
        crc INTEGER NOT NULL DEFAULT 0,
        sha256 TEXT NOT NULL DEFAULT '',
        width INTEGER NOT NULL DEFAULT 0,
        height INTEGER NOT NULL DEFAULT 0,
        duration REAL NOT NULL DEFAULT 0,
        codec TEXT NOT NULL DEFAULT '',
        fps REAL NOT NULL DEFAULT 0,
        exif_date TEXT NOT NULL DEFAULT '',
        model TEXT NOT NULL DEFAULT '',
        pixel_hash TEXT NOT NULL DEFAULT '',
        phash INTEGER,
        dhash INTEGER,
        ahash INTEGER,
        meta_done INTEGER NOT NULL DEFAULT 0,
        role TEXT NOT NULL DEFAULT 'original',
        json_id INTEGER,
        assoc_state TEXT NOT NULL DEFAULT 'no_json',
        item_id INTEGER,
        in_album INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX IF NOT EXISTS ix_gp_export_size ON gp_export_file(size);
    CREATE INDEX IF NOT EXISTS ix_gp_export_sha ON gp_export_file(sha256);
    CREATE INDEX IF NOT EXISTS ix_gp_export_item ON gp_export_file(item_id);
    CREATE INDEX IF NOT EXISTS ix_gp_export_import ON gp_export_file(import_id, folder);
    CREATE TABLE IF NOT EXISTS gp_album_entry (
        item_id INTEGER NOT NULL,
        album TEXT NOT NULL,
        PRIMARY KEY (item_id, album)
    );
    CREATE TABLE IF NOT EXISTS gp_match (
        export_id INTEGER NOT NULL,
        file_id INTEGER NOT NULL,
        level INTEGER NOT NULL,
        score REAL NOT NULL DEFAULT 0,
        detail TEXT NOT NULL DEFAULT '',
        PRIMARY KEY (export_id, file_id, level)
    );
    CREATE INDEX IF NOT EXISTS ix_gp_match_file ON gp_match(file_id);
    CREATE TABLE IF NOT EXISTS gp_dryrun (
        dryrun_id INTEGER PRIMARY KEY,
        account_id INTEGER NOT NULL,
        created TEXT NOT NULL,
        fingerprint TEXT NOT NULL,
        settings_json TEXT NOT NULL,
        stats_json TEXT NOT NULL DEFAULT '{}',
        report_dir TEXT NOT NULL DEFAULT '',
        approved_at TEXT NOT NULL DEFAULT '',
        approval_json TEXT NOT NULL DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS gp_eligibility (
        dryrun_id INTEGER NOT NULL,
        item_id INTEGER NOT NULL,
        level INTEGER NOT NULL,
        results_json TEXT NOT NULL,
        eligible INTEGER NOT NULL,
        color TEXT NOT NULL,
        export_bytes INTEGER NOT NULL DEFAULT 0,
        digest TEXT NOT NULL DEFAULT '',
        PRIMARY KEY (dryrun_id, item_id)
    );
    CREATE TABLE IF NOT EXISTS gp_cleanup_run (
        run_id INTEGER PRIMARY KEY,
        dryrun_id INTEGER NOT NULL,
        account_id INTEGER NOT NULL,
        created TEXT NOT NULL,
        settings_json TEXT NOT NULL,
        state TEXT NOT NULL,
        pilot INTEGER NOT NULL DEFAULT 0,
        manual INTEGER NOT NULL DEFAULT 0,
        message TEXT NOT NULL DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS gp_action (
        action_id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id INTEGER NOT NULL,
        item_id INTEGER NOT NULL,
        step INTEGER NOT NULL,
        state TEXT NOT NULL,
        ts TEXT NOT NULL,
        local_sha TEXT NOT NULL DEFAULT '',
        export_sha TEXT NOT NULL DEFAULT '',
        cloud_sha TEXT NOT NULL DEFAULT '',
        error TEXT NOT NULL DEFAULT '',
        evidence_json TEXT NOT NULL DEFAULT '{}'
    );
    CREATE INDEX IF NOT EXISTS ix_gp_action_item ON gp_action(run_id, item_id);
    CREATE TRIGGER IF NOT EXISTS gp_action_no_update BEFORE UPDATE ON gp_action
    BEGIN SELECT RAISE(ABORT, 'gp_action is append-only'); END;
    CREATE TRIGGER IF NOT EXISTS gp_action_no_delete BEFORE DELETE ON gp_action
    BEGIN SELECT RAISE(ABORT, 'gp_action is append-only'); END;
    CREATE TABLE IF NOT EXISTS gp_attestation (
        attest_id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts TEXT NOT NULL,
        kind TEXT NOT NULL,
        subject TEXT NOT NULL,
        detail TEXT NOT NULL DEFAULT ''
    );
    CREATE TRIGGER IF NOT EXISTS gp_attestation_no_update BEFORE UPDATE ON gp_attestation
    BEGIN SELECT RAISE(ABORT, 'gp_attestation is append-only'); END;
    CREATE TRIGGER IF NOT EXISTS gp_attestation_no_delete BEFORE DELETE ON gp_attestation
    BEGIN SELECT RAISE(ABORT, 'gp_attestation is append-only'); END;
    """,
    2: """
    ALTER TABLE gp_cloud_item ADD COLUMN grid_label TEXT NOT NULL DEFAULT '';
    """,
}


class GPStore:
    """Access to the ``gp_*`` tables through the engine's thread-safe :class:`Store`."""

    def __init__(self, store: Store):
        self.store = store
        self.migrate()

    @property
    def conn(self) -> sqlite3.Connection:
        return self.store.conn

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self.store.tx() as c:
            yield c

    def migrate(self) -> None:
        c = self.conn
        c.execute("CREATE TABLE IF NOT EXISTS gp_schema (version INTEGER NOT NULL)")
        row = c.execute("SELECT version FROM gp_schema").fetchone()
        current = int(row[0]) if row else 0
        if row is None:
            c.execute("INSERT INTO gp_schema(version) VALUES (0)")
            c.commit()
        for version in sorted(_GP_MIGRATIONS):
            if version > current:
                c.executescript(_GP_MIGRATIONS[version])
                c.execute("UPDATE gp_schema SET version=?", (version,))
                c.commit()

    def schema_version(self) -> int:
        return int(self.conn.execute("SELECT version FROM gp_schema").fetchone()[0])

    # ------------------------------------------------------------------ helpers
    def one(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Row | None:
        row: sqlite3.Row | None = self.conn.execute(sql, params).fetchone()
        return row

    def all(self, sql: str, params: Sequence[Any] = ()) -> list[sqlite3.Row]:
        return list(self.conn.execute(sql, params).fetchall())

    def scalar(self, sql: str, params: Sequence[Any] = (), default: Any = 0) -> Any:
        row = self.conn.execute(sql, params).fetchone()
        return default if row is None or row[0] is None else row[0]

    def iter_pages(self, sql: str, params: Sequence[Any] = (), key: str = "rowid",
                   size: int = 2000) -> Iterator[sqlite3.Row]:
        """Keyset pagination over ``sql`` (must select ``key`` and accept ``AND key>?``)."""
        last = -1
        while True:
            rows = self.all(f"{sql} AND {key}>? ORDER BY {key} LIMIT {size}", [*params, last])
            if not rows:
                return
            yield from rows
            last = rows[-1][key.rsplit(".", maxsplit=1)[-1]]

    def executemany(self, sql: str, rows: Iterable[Sequence[Any]], batch: int = 1000) -> int:
        n = 0
        buf: list[Sequence[Any]] = []
        for r in rows:
            buf.append(r)
            if len(buf) >= batch:
                with self.tx() as c:
                    c.executemany(sql, buf)
                n += len(buf)
                buf = []
        if buf:
            with self.tx() as c:
                c.executemany(sql, buf)
            n += len(buf)
        return n

    # ------------------------------------------------------------------ accounts
    def ensure_account(self, email: str, label: str = "") -> int:
        key = email.strip().casefold()
        row = self.one("SELECT account_id FROM gp_account WHERE email_key=?", (key,))
        if row is not None:
            return int(row[0])
        with self.tx() as c:  # several accounts' threads may create the same one at once
            c.execute("INSERT OR IGNORE INTO gp_account(email,email_key,label,created) "
                      "VALUES(?,?,?,?)", (email.strip(), key, label, now_iso()))
            return int(c.execute("SELECT account_id FROM gp_account WHERE email_key=?",
                                 (key,)).fetchone()[0])

    def account_email(self, account_id: int) -> str:
        return str(self.scalar("SELECT email FROM gp_account WHERE account_id=?",
                               (account_id,), ""))

    def accounts(self) -> list[sqlite3.Row]:
        return self.all("SELECT * FROM gp_account ORDER BY email_key")

    # ------------------------------------------------------------------ audit
    def audit(self, run_id: int, item_id: int, step: int, state: str, *, local_sha: str = "",
              export_sha: str = "", cloud_sha: str = "", error: str = "",
              evidence: str = "{}") -> int:
        with self.tx() as c:
            cur = c.execute(
                "INSERT INTO gp_action(run_id,item_id,step,state,ts,local_sha,export_sha,"
                "cloud_sha,error,evidence_json) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (run_id, item_id, step, state, now_iso(), local_sha, export_sha, cloud_sha,
                 error, evidence))
            return int(cur.lastrowid or 0)

    def attest(self, kind: str, subject: str, detail: str = "") -> None:
        with self.tx() as c:
            c.execute("INSERT INTO gp_attestation(ts,kind,subject,detail) VALUES(?,?,?,?)",
                      (now_iso(), kind, subject, detail))
