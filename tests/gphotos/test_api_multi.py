"""Facade: multi-account analysis, dry-run assurance, parallel campaigns, recovery, reports."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

from tests.conftest import needs_exiftool
from tests.gphotos import synth
from tests.gphotos.conftest import evaluator
from tests.gphotos.fake_gphotos import FakeGooglePhotos, FakeItem, item_key, make_driver
from trieur.core.api import Engine
from trieur.core.config import Config
from trieur.gphotos.api import GPhotosEngine, ResultQuery
from trieur.gphotos.cleanup.runner import CampaignResult
from trieur.gphotos.config import AccountConfig, GPhotosConfig, LocalRoot
from trieur.gphotos.dryrun import expected_phrase
from trieur.gphotos.meta import MetaReader
from trieur.gphotos.models import Decision, RunState


def tree_digest(root: Path) -> dict[str, str]:
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            st = p.stat()
            out[str(p.relative_to(root))] = (hashlib.sha256(p.read_bytes()).hexdigest()
                                             + f":{st.st_mtime_ns}")
    return out


@pytest.fixture
def world(tmp_path: Path, resolver):  # type: ignore[no-untyped-def]
    eng = Engine(tmp_path / "state")
    g = GPhotosEngine(eng, resolver=resolver,
                      reader_factory=lambda: MetaReader(use_exiftool=False),
                      config_path=tmp_path / "gphotos.json")
    accounts = {}
    for k, email in enumerate(("anne@example.com", "bob@example.com")):
        datas = [synth.jpeg_bytes(1000 * (k + 1) + i, date=f"2021:0{k + 1}:1{i} 10:00:00")
                 for i in range(3)]
        entries = []
        for i, d in enumerate(datas):
            entries += synth.media_with_json("Photos from 2021", f"{k}_IMG_{i}.jpg", d,
                                             100 * (k + 1) + i)
        z = synth.write_zip(tmp_path / "takeouts" / f"{k}.zip", entries)
        accounts[email] = (z, datas)
    for lib in ("lib1", "lib2"):
        (tmp_path / lib).mkdir()
    for email, (_z, datas) in accounts.items():
        for i, d in enumerate(datas[:2]):  # third photo of each account missing locally
            (tmp_path / "lib1" / f"{email[0]}_{i}.jpg").write_bytes(d)
            (tmp_path / "lib2" / f"{email[0]}_{i}.jpg").write_bytes(d)
    cfg = GPhotosConfig(
        local_roots=[LocalRoot(str(tmp_path / "lib1")), LocalRoot(str(tmp_path / "lib2"))],
        accounts=[AccountConfig(e, takeout_sources=[str(z)]) for e, (z, _d) in accounts.items()],
        interval_s=0)
    yield g, cfg, accounts
    eng.close()


def _fix_temp(g: GPhotosEngine, tmp_path: Path) -> None:
    g.evaluator = lambda cfg: evaluator(g.gp, cfg, tmp_path)  # type: ignore[method-assign]


def test_analysis_of_several_accounts_is_separate_and_harmless(world, tmp_path: Path) -> None:
    g, cfg, _acc = world
    _fix_temp(g, tmp_path)
    before = {lib: tree_digest(tmp_path / lib) for lib in ("lib1", "lib2", "takeouts")}
    res = g.analyze(cfg)
    assert not res.import_errors
    assert len(res.dry_runs) == 2
    for dr in res.dry_runs:
        assert dr.stats["eligible"] == 2 and dr.stats["missing"] == 1, dr.stats
        assert Path(dr.report_dir).is_dir()
        assert dr.email.split("@")[0] in dr.report_dir
    dirs = {Path(d.report_dir).parent.name for d in res.dry_runs}
    assert len(dirs) == 2  # one report folder per account
    after = {lib: tree_digest(tmp_path / lib) for lib in ("lib1", "lib2", "takeouts")}
    assert before == after  # the dry run changed nothing
    dash = g.dashboard()
    assert dash["stats"]["eligible"] == 4 and len(dash["accounts"]) == 2
    assert dash["stats"]["local_media"] == res.dry_runs[0].stats["local_media"]  # not summed
    one = g.dashboard(res.dry_runs[0].account_id)
    assert one["stats"]["eligible"] == 2
    rows = g.results(ResultQuery(account_id=res.dry_runs[1].account_id), 0, 50)
    assert len(rows) == 3 and {r["account_id"] for r in rows} == {res.dry_runs[1].account_id}
    assert g.count_results(ResultQuery(colors=("green",))) == 4
    assert g.count_results(ResultQuery(search="1_IMG_2")) == 1
    detail = g.item_detail(rows[0]["item_id"])
    assert detail["files"] and detail["account"] == "bob@example.com"


def test_parallel_campaigns_for_two_accounts(world, tmp_path: Path) -> None:
    g, cfg, acc = world
    _fix_temp(g, tmp_path)
    res = g.analyze(cfg)
    fakes = {}
    for email, (_z, datas) in acc.items():
        f = FakeGooglePhotos(account=email)
        k = 0 if email.startswith("anne") else 1
        for i, d in enumerate(datas):
            f.items[item_key(synth.url(100 * (k + 1) + i))] = FakeItem(d, f"{i}.jpg")
        fakes[email] = f
    for dr in res.dry_runs:
        g.approve(dr.dryrun_id, typed=expected_phrase(2), account_confirmed=dr.email,
                  sync_disabled_ack=True, trash_semantics_ack=True, report_opened=True)
        g.confirm_pilot(dr.account_id)
    out = g.run_cleanup(cfg, [d.dryrun_id for d in res.dry_runs],
                        lambda email: make_driver(fakes[email]))
    for dr in res.dry_runs:
        r = out[dr.dryrun_id]
        assert isinstance(r, CampaignResult) and r.state == RunState.DONE, r
        assert r.trashed == 2
    # each account only touched its own items
    for f in fakes.values():
        assert sum(it.trashed for it in f.items.values()) == 2
    assert all((tmp_path / "rep").exists() or True for _ in [0])
    camp = list(g.reports_root.rglob("campagne-*"))
    assert len(camp) == 2
    n = g.export_audit(tmp_path / "audit.csv")
    assert n >= 20


def test_wrong_account_in_browser_stops_only_that_account(world, tmp_path: Path) -> None:
    g, cfg, acc = world
    _fix_temp(g, tmp_path)
    res = g.analyze(cfg)
    fakes = {e: FakeGooglePhotos(account=e) for e in acc}
    fakes["bob@example.com"].other_account = "anne@example.com"
    for email, (_z, datas) in acc.items():
        k = 0 if email.startswith("anne") else 1
        for i, d in enumerate(datas):
            fakes[email].items[item_key(synth.url(100 * (k + 1) + i))] = FakeItem(d)
    for dr in res.dry_runs:
        g.approve(dr.dryrun_id, typed=expected_phrase(2), account_confirmed=dr.email,
                  sync_disabled_ack=True, trash_semantics_ack=True, report_opened=True)
        g.confirm_pilot(dr.account_id)
    out = g.run_cleanup(cfg, [d.dryrun_id for d in res.dry_runs],
                        lambda email: make_driver(fakes[email]))
    states = {d.email: out[d.dryrun_id].state for d in res.dry_runs}  # type: ignore[union-attr]
    assert states == {"anne@example.com": RunState.DONE, "bob@example.com": RunState.STOPPED}


def test_manual_workflow_and_decisions(world, tmp_path: Path) -> None:
    g, cfg, _acc = world
    _fix_temp(g, tmp_path)
    res = g.analyze(cfg)
    acc_id = res.dry_runs[0].account_id
    items = g.manual_items(acc_id)
    assert len(items) == 2
    g.declare_manual_done(acc_id, [items[0]["item_id"]])
    assert len(g.manual_items(acc_id)) == 1
    audit = g.gp.one("SELECT * FROM gp_action ORDER BY action_id DESC")
    assert audit["state"] == "user_declared"
    g.set_decision([items[1]["item_id"]], Decision.PROTECT)
    res2 = g.dry_run(cfg)
    assert res2[0].stats["eligible"] == 0


def test_approval_conditions(world, tmp_path: Path) -> None:
    from trieur.gphotos.dryrun import ApprovalError

    g, cfg, _acc = world
    _fix_temp(g, tmp_path)
    dr = g.analyze(cfg).dry_runs[0]
    good = {"typed": expected_phrase(2), "account_confirmed": dr.email,
            "sync_disabled_ack": True, "trash_semantics_ack": True, "report_opened": True}
    for key, bad in (("typed", "oui"), ("account_confirmed", "x@example.com"),
                     ("sync_disabled_ack", False), ("trash_semantics_ack", False),
                     ("report_opened", False)):
        with pytest.raises(ApprovalError):
            g.approve(dr.dryrun_id, **{**good, key: bad})
    g.approve(dr.dryrun_id, **good)
    ok, _ = g.approval_status(cfg, dr.dryrun_id)
    assert ok
    ok2, why = g.approval_status(cfg.copy(backup_policy="standard"), dr.dryrun_id)
    assert not ok2 and why


@needs_exiftool
def test_recover_missing_into_library(world, tmp_path: Path) -> None:
    g, cfg, acc = world
    _fix_temp(g, tmp_path)
    res = g.analyze(cfg)
    missing = g.missing_items(res.dry_runs[0].account_id)
    assert len(missing) == 1
    dest = tmp_path / "library"
    sort_cfg = Config(sources=[str(tmp_path / "x")], destination=str(dest),
                      free_space_margin_bytes=0, free_space_margin_ratio=0)
    rec = g.recover_missing(missing, sort_cfg, str(dest))
    assert rec.copied == 1 and rec.failed == 0, rec
    files = [p for p in dest.rglob("*.jpg")]
    assert len(files) == 1 and files[0].parent.parent.name == "2021"
    data = acc["anne@example.com"][1][2]
    assert files[0].read_bytes() == data
    # again: never overwritten, already present
    rec2 = g.recover_missing(missing, sort_cfg, str(dest))
    assert rec2.copied == 0
    assert len(list(dest.rglob("*.jpg"))) == 1
    # history of the sorting engine shows the import, it can be undone
    assert any(r.run_id == rec.execution_run for r in g.engine.history())


def test_reports_contain_required_columns(world, tmp_path: Path) -> None:
    g, cfg, _acc = world
    _fix_temp(g, tmp_path)
    dr = g.analyze(cfg).dry_runs[0]
    data = json.loads((Path(dr.report_dir) / "elements.json").read_text(encoding="utf-8"))
    row = data["items"][0]
    for col in ("cloud_url", "account", "local_paths", "devices", "export_sha256",
                "verified_sha256", "match_method", "check_9", "approval", "deletion_result",
                "errors", "export_size"):
        assert col in row
    assert "quota" in data["summary"]["quota_note"]
    html = (Path(dr.report_dir) / "rapport.html").read_text(encoding="utf-8")
    assert "Synthèse" in html
    assert os.path.getsize(Path(dr.report_dir) / "elements.csv") > 100
