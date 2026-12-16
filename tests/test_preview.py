"""Full preview on the standard dataset compared with the expected truth."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from tests.conftest import make_config
from tests.datasets import builder
from tests.datasets.builder import snapshot_tree
from trieur.core import hashing
from trieur.core.api import Engine
from trieur.core.models import DuplicatePolicy, Hierarchy, Reliability


def plan_by_rel(engine: Engine, run_id: str, root: Path) -> dict[str, dict]:  # type: ignore[type-arg]
    src = root / "src"
    out = {}
    for r in engine.store.item_rows(run_id):
        out[Path(r["path"]).relative_to(src).as_posix()] = dict(r)
    return out


def rel_dest(row: dict, root: Path) -> str | None:  # type: ignore[type-arg]
    if not row["dest_path"]:
        return None
    return Path(row["dest_path"]).relative_to(root / "dst").as_posix()


def test_standard_truth(engine: Engine, standard: Path) -> None:
    cfg = make_config(standard)
    run_id, stats = engine.preview(cfg)
    plan = plan_by_rel(engine, run_id, standard)
    specs = builder.standard_spec()
    media = builder.expected_media(specs)
    problems = []
    for rel, spec in media.items():
        row = plan.get(rel)
        exp = spec.expected
        assert exp is not None
        if row is None:
            problems.append(f"{rel}: not found")
            continue
        if row["date"] != exp.date:
            problems.append(f"{rel}: date {row['date']} != {exp.date}")
        if row["date_source"] not in exp.sources:
            problems.append(f"{rel}: source {row['date_source']} not in {exp.sources}")
        if row["action"] != exp.action:
            problems.append(f"{rel}: action {row['action']} != {exp.action}")
        if row["dup_status"] != exp.dup_status:
            problems.append(f"{rel}: dup {row['dup_status']} != {exp.dup_status}")
        if rel_dest(row, standard) != exp.dest:
            problems.append(f"{rel}: dest {rel_dest(row, standard)} != {exp.dest}")
        if bool(row["renamed"]) != exp.renamed:
            problems.append(f"{rel}: renamed {row['renamed']}")
    assert not problems, "\n".join(problems)
    # excluded folder, pattern and non-media files are never in the plan
    assert not any(k.startswith("excluded/") for k in plan)
    assert "misc/thumbcache/thumb.jpg" not in plan
    assert "misc/notes.txt" not in plan
    # sidecars follow their master, orphans stay
    assert rel_dest(plan["camera/IMG_0001.xmp"], standard) == "2024/08/IMG_0001.xmp"
    assert rel_dest(plan["pair/DSC_0100.xmp"], standard) == "2010/10/DSC_0100_001.xmp"
    assert plan["pair/DSC_0100.xmp"]["master_id"] == plan["pair/DSC_0100.dng"]["item_id"]
    assert plan["misc/orphan.xmp"]["action"] == "skip_orphan"
    # variant: same second, same camera, same size, different content
    assert plan["dups/b/IMG_0001.jpg"]["variant"] == 1
    assert plan["camera/IMG_0001.jpg"]["variant"] == 1
    # warnings
    assert "Converti depuis UTC" in plan["video/clip.mov"]["warnings"]
    assert "Incohérent" in plan["phone/VID_20240824_143256.mp4"]["warnings"]
    assert "Contenu inattendu" in plan["misc/fake.jpg"]["warnings"]
    assert plan["camera/offset.jpg"]["date_offset"] == "+05:30"
    # dashboard
    assert stats.total_files == len(plan)
    assert stats.duplicates == 2
    assert stats.name_conflicts >= 4
    assert stats.videos == 8
    assert stats.undated == sum(1 for s in media.values()
                                if s.expected and s.expected.dest
                                and s.expected.dest.startswith("Unknown Date/"))
    assert stats.errors == 0


@pytest.mark.parametrize("hierarchy, expected", [
    (Hierarchy.YEAR_MONTH, "2024/08/IMG_0001.jpg"),
    (Hierarchy.YEAR_MONTH_DAY, "2024/08/24/IMG_0001.jpg"),
    (Hierarchy.YEAR_MONTH_NAME, "2024/08 - August/IMG_0001.jpg"),
])
def test_hierarchies(engine: Engine, standard: Path, hierarchy: Hierarchy, expected: str) -> None:
    run_id, _ = engine.preview(make_config(standard, hierarchy=hierarchy))
    plan = plan_by_rel(engine, run_id, standard)
    assert rel_dest(plan["camera/IMG_0001.jpg"], standard) == expected
    assert rel_dest(plan["misc/noinfo.png"], standard) == "Unknown Date/noinfo.png"


def test_month_names_in_french(engine: Engine, standard: Path) -> None:
    cfg = make_config(standard, hierarchy=Hierarchy.YEAR_MONTH_NAME, month_language="fr")
    run_id, _ = engine.preview(cfg)
    plan = plan_by_rel(engine, run_id, standard)
    assert rel_dest(plan["camera/IMG_0001.jpg"], standard) == "2024/08 - Août/IMG_0001.jpg"


def test_dry_run_is_inert(engine: Engine, standard: Path) -> None:
    before = snapshot_tree(standard)
    engine.preview(make_config(standard))
    assert snapshot_tree(standard) == before
    assert not (standard / "dst" / "2024").exists()


def test_dry_run_creates_no_destination(engine: Engine, standard: Path) -> None:
    cfg = make_config(standard, destination=str(standard / "nowhere" / "sorted"))
    engine.preview(cfg)
    assert not (standard / "nowhere").exists()


def test_deterministic(engine: Engine, standard: Path) -> None:
    cfg = make_config(standard)
    cols = ("path", "date", "date_source", "dest_path", "dup_status", "action", "renamed")

    def plan(run: str) -> list[tuple]:  # type: ignore[type-arg]
        return sorted(tuple(r[c] for c in cols) for r in engine.store.item_rows(run))

    r1, _ = engine.preview(cfg)
    r2, _ = engine.preview(cfg)
    assert plan(r1) == plan(r2)


def test_policies(engine: Engine, standard: Path) -> None:
    keep, _ = engine.preview(make_config(standard, duplicate_policy=DuplicatePolicy.KEEP_ALL))
    plan = plan_by_rel(engine, keep, standard)
    assert plan["dups/b/same.jpg"]["action"] == "transfer"
    assert rel_dest(plan["dups/b/same.jpg"], standard) == "2024/01/same_001.jpg"
    sep, _ = engine.preview(make_config(standard,
                                        duplicate_policy=DuplicatePolicy.SEPARATE_FOLDER))
    plan = plan_by_rel(engine, sep, standard)
    assert plan["dups/b/same.jpg"]["action"] == "transfer_duplicate"
    assert rel_dest(plan["dups/b/same.jpg"], standard) == "_Duplicates/2024/01/same.jpg"


def test_unique_sizes_never_hashed(engine: Engine, standard: Path) -> None:
    hashing.COUNTER.full_paths.clear()
    run_id, _ = engine.preview(make_config(standard))
    sizes: dict[int, int] = {}
    for r in engine.store.item_rows(run_id, "kind<>'sidecar'"):
        sizes[r["size"]] = sizes.get(r["size"], 0) + 1
    dest_sizes = {r["size"] for r in engine.store.conn.execute(
        "SELECT size FROM dest_index WHERE run_id=?", (run_id,))}
    for p in hashing.COUNTER.full_paths:
        size = os.path.getsize(p)
        assert sizes.get(size, 0) + (size in dest_sizes) > 1, p


def test_min_reliability(engine: Engine, standard: Path) -> None:
    low, _ = engine.preview(make_config(standard, min_reliability=Reliability.LOW))
    plan = plan_by_rel(engine, low, standard)
    assert rel_dest(plan["misc/noinfo.png"], standard) == "2015/06/noinfo.png"
    high, _ = engine.preview(make_config(standard, min_reliability=Reliability.HIGH))
    plan = plan_by_rel(engine, high, standard)
    assert rel_dest(plan["phone/2024-08-24.jpg"], standard) == "Unknown Date/2024-08-24.jpg"


def test_manual_edits_replan(engine: Engine, standard: Path) -> None:
    from datetime import datetime

    run_id, stats = engine.preview(make_config(standard))
    plan = plan_by_rel(engine, run_id, standard)
    target = plan["misc/noinfo.png"]["item_id"]
    stats2 = engine.set_manual_date(run_id, [target], datetime(2001, 2, 3, 4, 5, 6))
    row = engine.store.get_item(run_id, target)
    assert row is not None
    assert row["date_source"] == "manual"
    assert rel_dest(dict(row), standard) == "2001/02/noinfo.png"
    assert stats2.undated == stats.undated - 1
    engine.set_manual_date(run_id, [target], None)
    row = engine.store.get_item(run_id, target)
    assert row is not None and row["date_source"] == "filesystem_mtime"
    # excluding the original of a duplicate group promotes the copy
    orig = plan["dups/a/same.jpg"]["item_id"]
    stats3 = engine.set_excluded(run_id, [orig], True)
    after = plan_by_rel(engine, run_id, standard)
    assert after["dups/a/same.jpg"]["action"] == "excluded"
    assert after["dups/b/same.jpg"]["action"] == "transfer"
    assert stats3.excluded == 1
    # excluding a master drags its sidecar
    m = plan["camera/IMG_0001.jpg"]["item_id"]
    engine.set_excluded(run_id, [m], True)
    after = plan_by_rel(engine, run_id, standard)
    assert after["camera/IMG_0001.xmp"]["action"] == "excluded"
    # with IMG_0001 excluded, the other IMG_0001 no longer needs a suffix
    assert rel_dest(after["dups/b/IMG_0001.jpg"], standard) == "2024/08/IMG_0001.jpg"


def test_destination_inside_source_is_excluded(engine: Engine, standard: Path) -> None:
    inner = standard / "src" / "_sorted"
    (inner / "2020").mkdir(parents=True)
    (inner / "2020" / "IMG_20200101_000000.jpg").write_bytes(b"x" * 10)
    run_id, _ = engine.preview(make_config(standard, destination=str(inner)))
    paths = [r["path"] for r in engine.store.item_rows(run_id)]
    assert not any("_sorted" in p for p in paths)


def test_second_preview_uses_cache(engine: Engine, standard: Path) -> None:
    from trieur.core.exiftool import ExifToolPool

    pools: list[ExifToolPool] = []

    def factory(cfg):  # type: ignore[no-untyped-def]
        p = ExifToolPool(workers=2, batch_size=50)
        pools.append(p)
        return p

    engine.pool_factory = factory
    engine.preview(make_config(standard))
    assert pools[0].calls > 0
    engine.preview(make_config(standard))
    assert pools[1].calls == 0
    # a modified file is read again
    f = standard / "src" / "camera" / "IMG_0003.jpg"
    os.utime(f, (builder.FIXED_MTIME + 3600, builder.FIXED_MTIME + 3600))
    engine.preview(make_config(standard))
    assert pools[2].calls == 1
