"""A ready-made library + Takeout + approved dry run, for the cleanup tests."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from tests.gphotos import synth
from tests.gphotos.conftest import evaluator, make_cfg
from tests.gphotos.fake_gphotos import FakeGooglePhotos, FakeItem, item_key, make_driver
from trieur.gphotos.config import GPhotosConfig
from trieur.gphotos.db import GPStore
from trieur.gphotos.devices import FakeResolver
from trieur.gphotos.dryrun import approve, expected_phrase, run_dry_run
from trieur.gphotos.eligibility import Evaluator
from trieur.gphotos.importer import import_takeout
from trieur.gphotos.indexer import index_libraries
from trieur.gphotos.matching import run_matching

EMAIL = "test@example.com"


@dataclass
class Scenario:
    gp: GPStore
    cfg: GPhotosConfig
    ev: Evaluator
    fake: FakeGooglePhotos
    dryrun_id: int
    tmp: Path
    datas: list[bytes]

    def factory(self, _email: str):  # type: ignore[no-untyped-def]
        return make_driver(self.fake)


def build(gp: GPStore, tmp: Path, resolver: FakeResolver, n: int = 3, approve_it: bool = True,
          **cfg_kw: object) -> Scenario:
    datas = [synth.jpeg_bytes(100 + i) for i in range(n)]
    entries = []
    for i, d in enumerate(datas):
        entries += synth.media_with_json("Photos from 2021", f"IMG_{i}.jpg", d, i)
    z = synth.write_zip(tmp / "t" / "takeout-001.zip", entries)
    cfg = make_cfg(tmp, [str(z)], interval_s=0, **cfg_kw)
    for i, d in enumerate(datas):
        (tmp / "lib1" / f"IMG_{i}.jpg").write_bytes(d)
        (tmp / "lib2" / f"copy_{i}.jpg").write_bytes(d)
    import_takeout(gp, EMAIL, [str(z)], cfg.edited_suffixes)
    index_libraries(gp, cfg, resolver)
    run_matching(gp, cfg, advanced=False)
    ev = evaluator(gp, cfg, tmp)
    res = run_dry_run(gp, cfg, [gp.ensure_account(EMAIL)], ev, report_root=tmp / "rep")
    dr = res[0]
    assert dr.stats["eligible"] == n, dr.stats
    if approve_it:
        approve(gp, dr.dryrun_id, typed=expected_phrase(n), account_confirmed=EMAIL,
                sync_disabled_ack=True, trash_semantics_ack=True, report_opened=True)
    fake = FakeGooglePhotos(account=EMAIL)
    for i, d in enumerate(datas):
        fake.items[item_key(synth.url(i))] = FakeItem(d, f"IMG_{i}.jpg")
    return Scenario(gp, cfg, ev, fake, dr.dryrun_id, tmp, datas)
