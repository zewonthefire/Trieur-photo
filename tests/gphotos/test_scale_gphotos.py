"""Volume test of the Google Photos module: Takeout import, local index, level-1 matching,
eligibility and dry run on N items.

Skipped unless ``TRIEUR_GP_SCALE`` gives the number of items (e.g. 300000). Payloads are
tiny and not real images, so only the bookkeeping is measured (the advanced levels need
decoding and are measured separately on real photos).
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from tests.gphotos import synth
from tests.gphotos.conftest import evaluator, make_cfg
from trieur.gphotos.db import GPStore
from trieur.gphotos.devices import FakeResolver
from trieur.gphotos.dryrun import run_dry_run
from trieur.gphotos.importer import import_takeout
from trieur.gphotos.indexer import index_libraries
from trieur.gphotos.matching import run_matching

N = int(os.environ.get("TRIEUR_GP_SCALE", "0") or 0)

pytestmark = [pytest.mark.slow,
              pytest.mark.skipif(N <= 0, reason="set TRIEUR_GP_SCALE=<items> to run")]


def test_scale_gphotos(gp: GPStore, tmp_path: Path, resolver: FakeResolver) -> None:
    def entries():  # type: ignore[no-untyped-def]
        for i in range(N):
            data = f"photo {i}".encode()
            yield from synth.media_with_json(f"Photos from {2000 + i % 25}", f"IMG_{i}.jpg",
                                             data, i)

    z = synth.write_zip(tmp_path / "t" / "takeout-001.zip", entries())
    for lib in ("lib1", "lib2"):
        for i in range(N):
            d = tmp_path / lib / f"d{i // 1000:04d}"
            if i % 1000 == 0:
                d.mkdir(parents=True, exist_ok=True)
            if i % 10:  # one in ten missing locally
                (d / f"IMG_{i}.jpg").write_bytes(f"photo {i}".encode())
    cfg = make_cfg(tmp_path, [str(z)])
    timings = {}
    t = time.monotonic()
    import_takeout(gp, "scale@example.com", [str(z)], cfg.edited_suffixes)
    timings["import"] = time.monotonic() - t
    t = time.monotonic()
    index_libraries(gp, cfg, resolver)
    timings["index"] = time.monotonic() - t
    t = time.monotonic()
    run_matching(gp, cfg, advanced=False)
    timings["match"] = time.monotonic() - t
    t = time.monotonic()
    res = run_dry_run(gp, cfg, [gp.ensure_account("scale@example.com")],
                      evaluator(gp, cfg, tmp_path), report_root=tmp_path / "rep")
    timings["dry_run"] = time.monotonic() - t
    stats = res[0].stats
    print(f"\n{N} items: " + ", ".join(f"{k} {v:.1f} s" for k, v in timings.items()))
    assert stats["items"] == N
    assert stats["eligible"] == N - N // 10
    assert stats["missing"] == N // 10
