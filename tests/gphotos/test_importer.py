"""Takeout import: folders, ZIP, multiple archives, accounts, successive imports (G1)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.gphotos import synth
from trieur.gphotos.config import DEFAULT_EDITED_SUFFIXES
from trieur.gphotos.importer import ImportRefused, import_takeout, metadata_copy_path

E = DEFAULT_EDITED_SUFFIXES
P = synth.PREFIX


def test_zip_and_folder_give_same_inventory(gp, tmp_path: Path) -> None:
    entries = [*synth.media_with_json("Photos from 2020", "A.jpg", synth.jpeg_bytes(1), 1),
               *synth.media_with_json("Photos from 2020", "B.jpg", synth.jpeg_bytes(2), 2)]
    z = synth.write_zip(tmp_path / "a.zip", entries)
    d = synth.write_dir(tmp_path / "extracted", entries)
    r1 = import_takeout(gp, "one@example.com", [str(z)], E)
    r2 = import_takeout(gp, "one@example.com", [str(d)], E)
    assert r1.counters["items"] == 2 and r1.counters["assoc_ok"] == 2
    assert r2.counters["items_known"] == 2 and r2.counters.get("items_new", 0) == 0
    assert r2.counters["items_gone"] == 0


def test_json_in_another_archive(gp, tmp_path: Path) -> None:
    a = synth.jpeg_bytes(1)
    z1 = synth.write_zip(tmp_path / "takeout-001.zip", [(f"{P}/Album X/A.jpg", a)])
    z2 = synth.write_zip(tmp_path / "takeout-002.zip", [
        (f"{P}/Album X/A.jpg.supplemental-metadata.json", synth.sidecar("A.jpg", synth.url(1))),
        (f"{P}/Album X/metadata.json", synth.album_meta("Album X"))])
    r = import_takeout(gp, "t@example.com", [str(z1), str(z2)], E)
    assert r.counters["assoc_ok"] == 1
    item = gp.one("SELECT * FROM gp_cloud_item")
    assert item["url"] == synth.url(1)
    assert gp.all("SELECT album FROM gp_album_entry")[0][0] == "Album X"
    assert metadata_copy_path(1, item["ckey"]).exists()


def test_album_duplicates_make_one_item(gp, tmp_path: Path) -> None:
    a = synth.jpeg_bytes(1)
    entries = [*synth.media_with_json("Photos from 2021", "A.jpg", a, 1),
               *synth.media_with_json("Vacances", "A.jpg", a, 1),
               (f"{P}/Vacances/metadata.json", synth.album_meta("Vacances"))]
    r = import_takeout(gp, "t@example.com", [str(synth.write_zip(tmp_path / "z.zip", entries))],
                       E)
    assert r.counters["items"] == 1 and r.counters["media_files"] == 2


def test_localised_folders_and_takeout_folder_picked(gp, tmp_path: Path) -> None:
    entries = [("Takeout/Google Fotos/Fotos de 2019/A.jpg", synth.jpeg_bytes(1)),
               ("Takeout/Google Fotos/Fotos de 2019/A.jpg.supplemental-metadata.json",
                synth.sidecar("A.jpg", synth.url(1))),
               ("Takeout/Mail/x.mbox", b"mail")]
    root = synth.write_dir(tmp_path / "x", entries)
    r = import_takeout(gp, "t@example.com", [str(root / "Takeout")], E)
    assert r.counters["assoc_ok"] == 1
    assert gp.scalar("SELECT folder FROM gp_export_file") == "Fotos de 2019"


def test_other_products_ignored(gp, tmp_path: Path) -> None:
    entries = [*synth.media_with_json("Photos from 2021", "A.jpg", synth.jpeg_bytes(1), 1),
               ("Takeout/Drive/holiday.jpg", synth.jpeg_bytes(9))]
    r = import_takeout(gp, "t@example.com", [str(synth.write_zip(tmp_path / "z.zip", entries))],
                       E)
    assert r.counters["media_files"] == 1


def test_already_imported_is_skipped_and_reimport_keeps_identity(gp, tmp_path: Path) -> None:
    entries = [*synth.media_with_json("Photos from 2021", "A.jpg", synth.jpeg_bytes(1), 1),
               *synth.media_with_json("Photos from 2021", "B.jpg", synth.jpeg_bytes(2), 2)]
    z = synth.write_zip(tmp_path / "z1.zip", entries)
    import_takeout(gp, "t@example.com", [str(z)], E)
    assert import_takeout(gp, "t@example.com", [str(z)], E).skipped
    z2 = synth.write_zip(tmp_path / "z2.zip", entries[:2])  # B no longer in the cloud
    r = import_takeout(gp, "t@example.com", [str(z2)], E)
    assert r.counters["items_known"] == 1 and r.counters["items_gone"] == 1
    states = dict(gp.all("SELECT title, state FROM gp_cloud_item"))
    assert states == {"A.jpg": "present", "B.jpg": "gone"}


def test_accounts_are_isolated(gp, tmp_path: Path) -> None:
    e1 = synth.media_with_json("Photos from 2021", "A.jpg", synth.jpeg_bytes(1), 1)
    e2 = synth.media_with_json("Photos from 2021", "B.jpg", synth.jpeg_bytes(2), 2)
    import_takeout(gp, "one@example.com", [str(synth.write_zip(tmp_path / "1.zip", e1))], E)
    import_takeout(gp, "two@example.com", [str(synth.write_zip(tmp_path / "2.zip", e2))], E)
    assert gp.scalar("SELECT COUNT(DISTINCT account_id) FROM gp_cloud_item") == 2
    with pytest.raises(ImportRefused):
        import_takeout(gp, "two@example.com", [str(synth.write_zip(tmp_path / "3.zip", e1))], E)
    assert gp.scalar("SELECT COUNT(*) FROM gp_cloud_item") == 2


def test_invalid_and_missing_json(gp, tmp_path: Path) -> None:
    entries = [(f"{P}/Photos from 2021/A.jpg", synth.jpeg_bytes(1)),
               (f"{P}/Photos from 2021/A.jpg.supplemental-metadata.json", b"{broken"),
               (f"{P}/Photos from 2021/B.jpg", synth.jpeg_bytes(2))]
    r = import_takeout(gp, "t@example.com", [str(synth.write_zip(tmp_path / "z.zip", entries))],
                       E)
    assert r.counters["assoc_invalid_json"] == 1 and r.counters["assoc_no_json"] == 1
    assert gp.scalar("SELECT COUNT(*) FROM gp_cloud_item WHERE url<>''") == 0


def test_tgz_refused(gp, tmp_path: Path) -> None:
    p = tmp_path / "takeout.tgz"
    p.write_bytes(b"\x1f\x8b")
    with pytest.raises(ImportRefused):
        import_takeout(gp, "t@example.com", [str(p)], E)


def test_folder_names_with_special_spaces_are_still_read(tmp_path: Path) -> None:
    """French exports use non-breaking spaces ("Photos de 2016"); a copy or an extraction
    tool may turn them into plain spaces, or the reverse: the file is still found."""
    from trieur.gphotos.takeout import TakeoutSource

    data = synth.jpeg_bytes(7)
    nb = "Takeout/Google\u00a0Photos/Photos de\u00a02016/IMG 1.jpg"
    plain = "Takeout/Google Photos/Photos de 2016/IMG 1.jpg"
    d1 = synth.write_dir(tmp_path / "nbsp", [(nb, data)])
    d2 = synth.write_dir(tmp_path / "plain", [(plain, data)])
    z = synth.write_zip(tmp_path / "a.zip", [(nb, data)])
    assert TakeoutSource(str(d1)).read_bytes(plain) == data
    assert TakeoutSource(str(d2)).read_bytes(nb) == data
    assert TakeoutSource(str(z)).read_bytes(plain) == data
    with pytest.raises(OSError):
        TakeoutSource(str(d2)).read_bytes("Takeout/Google Photos/Photos de 2017/IMG 1.jpg")


def test_a_vanished_takeout_folder_is_given_up_quickly(gp, tmp_path: Path) -> None:
    import shutil

    from trieur.core.events import ControlToken, LogEvent
    from trieur.gphotos.matching import GIVE_UP_AFTER, SourceCache, hash_export_files

    entries = []
    for i in range(GIVE_UP_AFTER + 30):
        entries += synth.media_with_json("Photos from 2020", f"P{i}.jpg", synth.jpeg_bytes(i), i)
    d = synth.write_dir(tmp_path / "extracted", entries)
    import_takeout(gp, "v@example.com", [str(d)], E)
    for p in (d / P / "Photos from 2020").glob("*.jpg"):
        p.unlink()  # the export was moved away, its folder stays
    ids = [int(r[0]) for r in gp.all("SELECT export_id FROM gp_export_file")]
    logs: list[str] = []
    sources = SourceCache(gp)
    try:
        n = hash_export_files(gp, sources, ids, ControlToken(),
                              lambda e: logs.append(e.message) if isinstance(e, LogEvent)
                              else None)
    finally:
        sources.close()
    assert n == 0
    assert sum("Entrée Takeout illisible" in m for m in logs) == 20
    assert any("le reste de cette source est ignoré" in m for m in logs)
    assert any(f"{len(ids)} fichier(s) Takeout illisible(s)" in m for m in logs)
    shutil.rmtree(d)
