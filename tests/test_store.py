"""SQLite store: creation, migration, WAL, cache semantics, paged queries."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from trieur.core.models import Mode, RunState
from trieur.core.store import SCHEMA_VERSION, ItemQuery, Store


def test_create_and_reopen(tmp_path: Path) -> None:
    s = Store(tmp_path / "db" / "state.db")
    assert s.schema_version() == SCHEMA_VERSION
    assert s.journal_mode() == "wal"
    run = s.create_run(Mode.DRY_RUN, "{}", "fp")
    s.close()
    s2 = Store(tmp_path / "db" / "state.db")
    info = s2.get_run(run)
    assert info is not None and info.state == RunState.RUNNING
    s2.close()


def test_migrates_old_schema(tmp_path: Path) -> None:
    db = tmp_path / "old.db"
    c = sqlite3.connect(db)
    from trieur.core import store as st

    c.executescript(st._MIGRATIONS[1])
    c.execute("PRAGMA user_version=1")
    c.commit()
    c.close()
    s = Store(db)
    assert s.schema_version() == SCHEMA_VERSION
    assert s.conn.execute("SELECT COUNT(*) FROM dest_index").fetchone()[0] == 0
    s.close()


def test_cache_invalidation(tmp_path: Path) -> None:
    s = Store(tmp_path / "s.db")
    s.cache_put_tags([("k", 10, 1000, "12.0", {"a": 1})])
    s.cache_put_hash("k", 10, 1000, full="abc")
    e = s.cache_get("k", 10, 1000)
    assert e is not None and e.tags == {"a": 1} and e.sha256 == "abc"
    assert s.cache_get("k", 11, 1000) is None
    assert s.cache_get("k", 10, 5000) is None
    assert s.cache_get("k", 10, 1500, tolerance_ns=2000) is not None
    s.cache_put_tags([("k", 10, 2000, "12.0", {"a": 2})])  # file changed: hashes reset
    e = s.cache_get("k", 10, 2000)
    assert e is not None and e.sha256 == ""
    assert s.cache_purge_missing(lambda k: False) == 1
    s.close()


def test_query_paging_sort_search(tmp_path: Path) -> None:
    s = Store(tmp_path / "s.db")
    run = s.create_run(Mode.DRY_RUN, "{}", "fp")
    rows = []
    for i in range(1200):
        rows.append({"run_id": run, "item_id": i + 1, "path": f"/x/{i:05d}_%_a.jpg",
                     "path_key": f"/x/{i:05d}", "dir_key": "/x", "name": f"{i:05d}_%_a.jpg",
                     "stem_key": str(i), "ext": ".jpg", "kind": "photo", "size": i,
                     "mtime_ns": 0, "dest_key": f"/d/{i % 3}/f{i}", "dest_path": f"/d/{i % 3}/f"})
    s.insert_items(rows)
    assert s.count_items(run) == 1200
    page = s.query_items(run, ItemQuery(sort="size", descending=True), 0, 10)
    assert [p.size for p in page] == list(range(1199, 1189, -1))
    assert s.count_items(run, ItemQuery(search="0001")) == 11
    assert s.count_items(run, ItemQuery(search="%")) == 1200  # escaped literal
    assert s.count_items(run, ItemQuery(dest_prefix="/d/1")) == 400
    assert s.count_items(run, ItemQuery(sort="nope; DROP TABLE runs")) == 1200
    assert s.query_items(run, ItemQuery(sort="nope; DROP"), 0, 1)[0].item_id == 1
    s.close()
