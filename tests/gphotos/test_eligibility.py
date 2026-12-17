"""The nine checks: each one has a failing test (G8)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.gphotos import scenario as sc
from tests.gphotos import synth
from tests.gphotos.conftest import evaluator, make_cfg
from trieur.gphotos.devices import FakeResolver
from trieur.gphotos.eligibility import NotAutomatable, assert_automatable, load_items
from trieur.gphotos.importer import import_takeout, metadata_copy_path
from trieur.gphotos.indexer import index_libraries
from trieur.gphotos.matching import run_matching
from trieur.gphotos.models import Check, CheckResult, Color, Decision, MatchLevel


def evaluate(gp, cfg, tmp):  # type: ignore[no-untyped-def]
    ev = evaluator(gp, cfg, tmp)
    return {e.item.title: e for e in (ev.evaluate(i) for i in load_items(gp))}


def failed(e) -> set[int]:  # type: ignore[no-untyped-def]
    return {int(o.check) for o in e.eligibility.refusals()}


def setup(gp, tmp: Path, resolver, entries, copies, **kw):  # type: ignore[no-untyped-def]
    z = synth.write_zip(tmp / "t" / "z.zip", entries)
    cfg = make_cfg(tmp, [str(z)], **kw)
    for rel, data in copies:
        p = tmp / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    import_takeout(gp, sc.EMAIL, [str(z)], cfg.edited_suffixes)
    index_libraries(gp, cfg, resolver)
    run_matching(gp, cfg, advanced=False)
    return cfg


def test_all_pass_on_two_disks(gp, tmp_path: Path, resolver) -> None:
    a = synth.jpeg_bytes(1)
    cfg = setup(gp, tmp_path, resolver, synth.media_with_json("P", "A.jpg", a, 1),
                [("lib1/A.jpg", a), ("lib2/A.jpg", a)])
    e = evaluate(gp, cfg, tmp_path)["A.jpg"]
    assert e.color == Color.GREEN and not failed(e)
    pend = {int(o.check) for o in e.eligibility.outcomes if o.result == CheckResult.PENDING}
    assert pend == {3, 6}


def test_check1_no_exact_copy(gp, tmp_path: Path, resolver) -> None:
    cfg = setup(gp, tmp_path, resolver, synth.media_with_json("P", "A.jpg", synth.jpeg_bytes(1), 1),
                [("lib1/A.jpg", synth.jpeg_bytes(1, quality=50))])
    e = evaluate(gp, cfg, tmp_path)["A.jpg"]
    assert 1 in failed(e) and e.color == Color.RED


def test_check1_copy_only_in_transit_root(gp, tmp_path: Path, resolver) -> None:
    from trieur.gphotos.config import LocalRoot
    from trieur.gphotos.models import RootRole

    a = synth.jpeg_bytes(1)
    z = synth.write_zip(tmp_path / "t" / "z.zip", synth.media_with_json("P", "A.jpg", a, 1))
    cfg = make_cfg(tmp_path, [str(z)])
    cfg.local_roots = [LocalRoot(str(tmp_path / "lib1"), RootRole.TRANSIT)]
    (tmp_path / "lib1" / "A.jpg").write_bytes(a)
    import_takeout(gp, sc.EMAIL, [str(z)], cfg.edited_suffixes)
    index_libraries(gp, cfg, resolver)
    run_matching(gp, cfg, advanced=False)
    assert 1 in failed(evaluate(gp, cfg, tmp_path)["A.jpg"])


def test_check2_unreadable_or_changed(gp, tmp_path: Path, resolver) -> None:
    a = synth.jpeg_bytes(1)
    cfg = setup(gp, tmp_path, resolver, synth.media_with_json("P", "A.jpg", a, 1),
                [("lib1/A.jpg", a), ("lib2/A.jpg", a)])
    (tmp_path / "lib2" / "A.jpg").unlink()
    e = evaluate(gp, cfg, tmp_path)["A.jpg"]
    assert {2, 9} <= failed(e)


def test_check4_temporary_folder(gp, tmp_path: Path, resolver) -> None:
    a = synth.jpeg_bytes(1)
    resolver.add(str(tmp_path / "_tmp"), resolver.resolve(str(tmp_path / "lib1")))
    cfg = setup(gp, tmp_path, resolver, synth.media_with_json("P", "A.jpg", a, 1),
                [("_tmp/A.jpg", a)], roots=("_tmp",))
    assert 4 in failed(evaluate(gp, cfg, tmp_path)["A.jpg"])


def test_check4_recycle_bin(gp, tmp_path: Path, resolver) -> None:
    a = synth.jpeg_bytes(1)
    cfg = setup(gp, tmp_path, resolver, synth.media_with_json("P", "A.jpg", a, 1),
                [("lib1/$RECYCLE.BIN/A.jpg", a), ("lib2/A.jpg", a)])
    # $RECYCLE.BIN is never scanned at all
    assert gp.scalar("SELECT COUNT(*) FROM gp_local_file WHERE path LIKE '%$RECYCLE.BIN%'") == 0
    assert 9 in failed(evaluate(gp, cfg, tmp_path)["A.jpg"])


def test_check5_no_url(gp, tmp_path: Path, resolver) -> None:
    a = synth.jpeg_bytes(1)
    cfg = setup(gp, tmp_path, resolver,
                synth.media_with_json("P", "A.jpg", a, 1, with_url=False),
                [("lib1/A.jpg", a), ("lib2/A.jpg", a)])
    e = evaluate(gp, cfg, tmp_path)["A.jpg"]
    assert 5 in failed(e) and 8 in failed(e) and e.color == Color.ORANGE


def test_check7_ambiguous_and_edited_without_original(gp, tmp_path: Path, resolver) -> None:
    a, b = synth.jpeg_bytes(1), synth.jpeg_bytes(2)
    entries = [(f"{synth.PREFIX}/P/B-edited.jpg", b),
               (f"{synth.PREFIX}/P/B.jpg.supplemental-metadata.json",
                synth.sidecar("B.jpg", synth.url(2)))]
    entries += synth.media_with_json("P", "A.jpg", a, 1)
    cfg = setup(gp, tmp_path, resolver, entries,
                [("lib1/A.jpg", a), ("lib2/A.jpg", a), ("lib1/B.jpg", b), ("lib2/B.jpg", b)])
    e = evaluate(gp, cfg, tmp_path)
    assert 7 in failed(e["B.jpg"])
    assert not failed(e["A.jpg"])


def test_check7_edited_version_must_be_backed_up_too(gp, tmp_path: Path, resolver) -> None:
    a, a2 = synth.jpeg_bytes(1), synth.jpeg_bytes(1, quality=60)
    entries = [*synth.media_with_json("P", "A.jpg", a, 1), (f"{synth.PREFIX}/P/A-edited.jpg", a2)]
    cfg = setup(gp, tmp_path, resolver, entries, [("lib1/A.jpg", a), ("lib2/A.jpg", a)])
    e = evaluate(gp, cfg, tmp_path)["A.jpg"]
    assert 1 in failed(e)
    # once the edited version has its own copies, the item becomes eligible
    (tmp_path / "lib1" / "A-edited.jpg").write_bytes(a2)
    (tmp_path / "lib2" / "A-edited.jpg").write_bytes(a2)
    index_libraries(gp, cfg, resolver)
    run_matching(gp, cfg, advanced=False)
    assert not failed(evaluate(gp, cfg, tmp_path)["A.jpg"])


def test_companion_video_must_be_covered(gp, tmp_path: Path, resolver) -> None:
    heic, mov = synth.jpeg_bytes(5), b"\x00\x00\x00\x18ftypqt  fake-video"
    entries = [*synth.media_with_json("P", "IMG_1.HEIC", heic, 1),
               (f"{synth.PREFIX}/P/IMG_1.MOV", mov)]
    cfg = setup(gp, tmp_path, resolver, entries,
                [("lib1/IMG_1.HEIC", heic), ("lib2/IMG_1.HEIC", heic)])
    assert 1 in failed(evaluate(gp, cfg, tmp_path)["IMG_1.HEIC"])
    (tmp_path / "lib1" / "IMG_1.MOV").write_bytes(mov)
    (tmp_path / "lib2" / "IMG_1.MOV").write_bytes(mov)
    index_libraries(gp, cfg, resolver)
    run_matching(gp, cfg, advanced=False)
    assert not failed(evaluate(gp, cfg, tmp_path)["IMG_1.HEIC"])


def test_check8_metadata_copy_missing(gp, tmp_path: Path, resolver) -> None:
    a = synth.jpeg_bytes(1)
    cfg = setup(gp, tmp_path, resolver, synth.media_with_json("P", "A.jpg", a, 1),
                [("lib1/A.jpg", a), ("lib2/A.jpg", a)])
    ck = gp.scalar("SELECT ckey FROM gp_cloud_item")
    metadata_copy_path(1, ck).unlink()
    assert 8 in failed(evaluate(gp, cfg, tmp_path)["A.jpg"])


def test_check9_two_partitions_of_one_disk(gp, tmp_path: Path, resolver) -> None:
    a = synth.jpeg_bytes(1)
    cfg = setup(gp, tmp_path, resolver, synth.media_with_json("P", "A.jpg", a, 1),
                [("lib1/A.jpg", a), ("lib1b/A.jpg", a)], roots=("lib1", "lib1b"))
    e = evaluate(gp, cfg, tmp_path)["A.jpg"]
    assert failed(e) == {9}
    std = cfg.copy(backup_policy="standard")
    assert not failed(evaluate(gp, std, tmp_path)["A.jpg"])
    custom = cfg.copy(backup_policy="custom", custom_copies=3)
    assert 9 in failed(evaluate(gp, custom, tmp_path)["A.jpg"])


def test_check9_unverified_device(gp, tmp_path: Path) -> None:
    a = synth.jpeg_bytes(1)
    res = FakeResolver({str(tmp_path / "lib1"): synth_disk("A")})  # lib2 unknown
    cfg = setup(gp, tmp_path, res, synth.media_with_json("P", "A.jpg", a, 1),
                [("lib1/A.jpg", a), ("lib2/A.jpg", a)])
    e = evaluate(gp, cfg, tmp_path)["A.jpg"]
    outcome = next(o for o in e.eligibility.outcomes if o.check == Check.BACKUP_POLICY)
    assert outcome.result == CheckResult.UNVERIFIED


def synth_disk(s: str):  # type: ignore[no-untyped-def]
    from tests.gphotos.conftest import disk

    return disk(s)


def test_disconnected_copy_not_counted(gp, tmp_path: Path, resolver) -> None:
    a = synth.jpeg_bytes(1)
    cfg = setup(gp, tmp_path, resolver, synth.media_with_json("P", "A.jpg", a, 1),
                [("lib1/A.jpg", a), ("lib2/A.jpg", a)])
    index_libraries(gp, cfg, resolver, is_accessible=lambda p: not p.endswith("lib2"))
    run_matching(gp, cfg, advanced=False)
    assert 9 in failed(evaluate(gp, cfg, tmp_path)["A.jpg"])
    assert gp.scalar("SELECT COUNT(*) FROM gp_local_file") == 2  # index kept


def test_manual_decisions_never_make_levels_2_to_4_automatable(gp, tmp_path: Path,
                                                               resolver) -> None:
    a = synth.jpeg_bytes(1)
    cfg = setup(gp, tmp_path, resolver, synth.media_with_json("P", "A.jpg", a, 1),
                [("lib1/A.jpg", synth.jpeg_bytes(1, quality=40)),
                 ("lib2/A.jpg", synth.jpeg_bytes(1, quality=40))])
    run_matching(gp, cfg, advanced=True, reader_factory=None)
    gp.conn.execute("UPDATE gp_cloud_item SET decision=?", (str(Decision.APPROVE),))
    gp.conn.commit()
    e = evaluate(gp, cfg, tmp_path)["A.jpg"]
    assert e.item.level in (MatchLevel.PIXELS, MatchLevel.PERCEPTUAL)
    assert not e.eligibility.eligible_for_dry_run
    for lvl in (2, 3, 4, 5, MatchLevel.PIXELS, MatchLevel.PERCEPTUAL, MatchLevel.METADATA):
        with pytest.raises(NotAutomatable):
            assert_automatable(lvl)
    assert_automatable(MatchLevel.EXACT)


def test_out_of_date_range_is_grey(gp, tmp_path: Path, resolver) -> None:
    a = synth.jpeg_bytes(1)
    cfg = setup(gp, tmp_path, resolver, synth.media_with_json("P", "A.jpg", a, 1),
                [("lib1/A.jpg", a), ("lib2/A.jpg", a)], min_date="2022-01-01")
    assert evaluate(gp, cfg, tmp_path)["A.jpg"].color == Color.GREY


def test_near_identical_copy_must_be_the_same_shot_and_at_least_as_good() -> None:
    from trieur.gphotos.config import GPhotosConfig
    from trieur.gphotos.eligibility import (
        ExportFileView,
        LocalCopy,
        SimilarCopy,
        similar_reason,
    )
    from trieur.gphotos.models import AssocState, DeviceInfo, DeviceKind, FileRole

    cfg = GPhotosConfig(similar_cleanup=True)
    f = ExportFileView(1, "IMG_1.jpg", FileRole.ORIGINAL, AssocState.OK, 1000, "c" * 64,
                       MatchLevel.PERCEPTUAL, ext=".jpg", width=400, height=300,
                       exif_date="2021-01-01 10:00:00")

    def copy(**kw: object) -> SimilarCopy:
        base: dict[str, object] = dict(level=MatchLevel.PERCEPTUAL, score=0.995, ext=".jpg",
                                       width=400, height=300, exif_date=f.exif_date,
                                       name="IMG_1.JPG", size=1200)
        base.update(kw)
        lc = LocalCopy(1, "C:/x/IMG_1.JPG", int(base.pop("size")), 0, "l" * 64, "permanent",
                       "", "ok", DeviceInfo("d", DeviceKind.DISK), False)
        return SimilarCopy(lc, **base)  # type: ignore[arg-type]

    assert similar_reason(cfg, f, copy()) == ""
    assert similar_reason(cfg, f, copy(score=0.98)).startswith("ressemblance")
    assert similar_reason(cfg, f, copy(name="IMG_2.jpg")) == "nom de fichier différent"
    assert similar_reason(cfg, f, copy(exif_date="2021-01-01 10:00:01")) \
        == "date de prise de vue différente"
    assert similar_reason(cfg, f, copy(width=200, height=150)) \
        == "la version Google est plus grande"
    assert similar_reason(cfg, f, copy(size=900)) == "la version Google est moins compressée"
    assert similar_reason(cfg, f, copy(ext=".mp4")) == "pas une photo"
    # identical pixels: same picture whatever the name, date or file size
    assert similar_reason(cfg, f, copy(level=MatchLevel.PIXELS, score=1.0, name="other.jpg",
                                       exif_date="", size=10)) == ""
