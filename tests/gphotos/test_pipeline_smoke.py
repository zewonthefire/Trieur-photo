from __future__ import annotations

from pathlib import Path

from tests.gphotos import synth
from tests.gphotos.conftest import evaluator, make_cfg
from trieur.gphotos.devices import FakeResolver
from trieur.gphotos.dryrun import run_dry_run
from trieur.gphotos.importer import import_takeout
from trieur.gphotos.indexer import index_libraries
from trieur.gphotos.matching import run_matching


def test_smoke(gp, tmp_path: Path, resolver: FakeResolver) -> None:
    a = synth.jpeg_bytes(1)
    b = synth.jpeg_bytes(2)
    c = synth.jpeg_bytes(3)
    z = synth.write_zip(tmp_path / "t" / "takeout-001.zip", [
        *synth.media_with_json("Photos from 2021", "A.jpg", a, 1),
        *synth.media_with_json("Photos from 2021", "B.jpg", b, 2),
        *synth.media_with_json("Photos from 2021", "C.jpg", c, 3),
    ])
    cfg = make_cfg(tmp_path, [str(z)])
    for lib in ("lib1", "lib2"):
        (tmp_path / lib / "A_copy.jpg").write_bytes(a)
    (tmp_path / "lib1" / "B.jpg").write_bytes(b)
    r = import_takeout(gp, "test@example.com", [str(z)], cfg.edited_suffixes)
    assert r.counters["items"] == 3
    ir = index_libraries(gp, cfg, resolver)
    assert ir.new == 3
    mr = run_matching(gp, cfg, advanced=False)
    assert mr.level_counts == {1: 2}
    res = run_dry_run(gp, cfg, [1], evaluator(gp, cfg, tmp_path), report_root=tmp_path / "rep")
    s = res[0].stats
    assert s["exact"] == 2 and s["missing"] == 1 and s["eligible"] == 1, s
    assert (Path(res[0].report_dir) / "elements.csv").exists()

