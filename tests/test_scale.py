"""Scale test: a large synthetic tree through preview, table queries and a copy.

Skipped unless ``TRIEUR_SCALE`` gives the number of files, e.g. ``TRIEUR_SCALE=200000``.
Metadata is not read (no ExifTool): dates come from file names, which exercises the scan,
the store, duplicate detection, the planner and the executor at volume.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from trieur.core.api import Engine, ItemQuery
from trieur.core.config import Config
from trieur.core.models import Mode

N = int(os.environ.get("TRIEUR_SCALE", "0") or 0)

pytestmark = [pytest.mark.slow,
              pytest.mark.skipif(N <= 0, reason="set TRIEUR_SCALE=<files> to run")]


def _tree(root: Path, n: int) -> int:
    """``n`` small files in 100-file folders; every 50th file duplicates its neighbour."""
    dups = 0
    for i in range(n):
        d = root / f"dir{i // 1000:04d}" / f"sub{(i // 100) % 10}"
        if i % 100 == 0:
            d.mkdir(parents=True, exist_ok=True)
        y, m, day = 2000 + i % 25, 1 + i % 12, 1 + i % 28
        name = f"IMG_{y}{m:02d}{day:02d}_{i % 24:02d}{i % 60:02d}00_{i}.jpg"
        if i % 50 == 1:
            payload = f"file {i - 1}".encode()
            dups += 1
        else:
            payload = f"file {i}".encode()
        (d / name).write_bytes(payload)
    return dups


def test_scale(tmp_path: Path) -> None:
    src, dst = tmp_path / "src", tmp_path / "dst"
    dups = _tree(src, N)
    eng = Engine(tmp_path / "state", pool_factory=lambda cfg: None)
    try:
        cfg = Config(sources=[str(src)], destination=str(dst), free_space_margin_bytes=0)
        t0 = time.monotonic()
        run, stats = eng.preview(cfg)
        t_preview = time.monotonic() - t0
        assert stats.total_files == N
        assert stats.duplicates == dups
        assert stats.filename_dated == N

        t0 = time.monotonic()
        page = eng.items(run, ItemQuery(sort="date", descending=True), N // 2, 500)
        found = eng.count_items(run, ItemQuery(search="_12"))
        t_query = time.monotonic() - t0
        assert len(page) == 500 and found > 0
        assert t_query < 5, f"table queries took {t_query:.1f}s"

        t0 = time.monotonic()
        eng.execute(run, cfg, Mode.COPY)
        t_copy = time.monotonic() - t0
        copied = sum(1 for _ in dst.rglob("*.jpg"))
        assert copied == N - dups
        print(f"\n{N} fichiers : aperçu {t_preview:.1f}s ({N / t_preview:.0f}/s), "
              f"requêtes {t_query:.2f}s, copie {t_copy:.1f}s ({(N - dups) / t_copy:.0f}/s)")
    finally:
        eng.close()
