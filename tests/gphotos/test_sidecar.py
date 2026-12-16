"""JSON parsing and association rules (lot G1)."""

from __future__ import annotations

from tests.gphotos import synth
from trieur.gphotos import sidecar as sc
from trieur.gphotos.config import DEFAULT_EDITED_SUFFIXES
from trieur.gphotos.models import AssocState, FileRole


def run(media: list[str], jsons: dict[str, str | None]) -> dict[str, sc.Association]:
    """jsons: name -> title (None = invalid JSON)."""
    m = [sc.MediaRef(i, n) for i, n in enumerate(media)]
    j = [sc.JsonRef(100 + i, n, t or "", t is not None) for i, (n, t) in enumerate(jsons.items())]
    res = sc.associate(m, j, DEFAULT_EDITED_SUFFIXES)
    jname = {100 + i: n for i, n in enumerate(jsons)}
    out = {}
    for a in res:
        a.detail = jname.get(a.json_key, "") if a.json_key is not None else a.detail
        out[media[a.media_key]] = a
    return out


def test_parse_fields() -> None:
    d = sc.parse(synth.sidecar("A.jpg", synth.url(1), 1600000000, description="x",
                               geoDataExif={"latitude": 48.85, "longitude": 2.35}))
    assert d.parse_state == "ok" and d.title == "A.jpg" and d.taken_ts == 1600000000
    assert d.url == synth.url(1) and d.lat == 48.85 and d.description == "x"


def test_parse_invalid_and_album() -> None:
    assert sc.parse(b"{not json").parse_state == "invalid"
    assert sc.parse(b"[]").parse_state == "invalid"
    assert sc.parse(synth.album_meta("Vacances")).is_album_meta
    assert sc.parse(b'{"title": "x.jpg"}').parse_state == "incomplete"
    assert sc.parse(b'{"title":"a","photoTakenTime":{"timestamp":"1"},"url":"http://evil"}'
                    ).url == ""


def test_supplemental_and_legacy_names() -> None:
    r = run(["A.jpg", "B.jpg", "C.jpg"],
            {"A.jpg.supplemental-metadata.json": "A.jpg", "B.jpg.json": "B.jpg",
             "C.json": "C.jpg"})
    assert all(a.state == AssocState.OK for a in r.values())


def test_truncated_suffix() -> None:
    long = "PXL_20230101_123456789.PORTRAIT.jpg"  # 35 chars
    jn = (long + ".supplemental-metadata")[:46] + ".json"
    r = run([long], {jn: long})
    assert r[long].state == AssocState.OK
    short = run(["IMG_1234.jpg"], {"IMG_1234.jpg.suppl.json": "IMG_1234.jpg"})
    assert short["IMG_1234.jpg"].state == AssocState.OK


def test_duplicate_counters() -> None:
    r = run(["IMG.jpg", "IMG(1).jpg"],
            {"IMG.jpg.supplemental-metadata.json": "IMG.jpg",
             "IMG.jpg.supplemental-metadata(1).json": "IMG.jpg"})
    assert r["IMG.jpg"].detail == "IMG.jpg.supplemental-metadata.json"
    assert r["IMG(1).jpg"].detail == "IMG.jpg.supplemental-metadata(1).json"
    legacy = run(["IMG(2).jpg"], {"IMG.jpg(2).json": "IMG.jpg"})
    assert legacy["IMG(2).jpg"].state == AssocState.OK


def test_title_must_confirm() -> None:
    r = run(["A.jpg"], {"A.jpg.supplemental-metadata.json": "OTHER.jpg"})
    assert r["A.jpg"].state == AssocState.UNCONFIRMED and r["A.jpg"].json_key is None


def test_invalid_json_flagged() -> None:
    r = run(["A.jpg"], {"A.jpg.supplemental-metadata.json": None})
    assert r["A.jpg"].state == AssocState.INVALID_JSON


def test_no_json() -> None:
    assert run(["A.jpg"], {})["A.jpg"].state == AssocState.NO_JSON


def test_edited_versions_share_json() -> None:
    r = run(["IMG.jpg", "IMG-edited.jpg", "IMG-modifié.jpg"],
            {"IMG.jpg.supplemental-metadata.json": "IMG.jpg"})
    assert r["IMG-edited.jpg"].role == FileRole.EDITED
    assert r["IMG-edited.jpg"].state == AssocState.OK
    assert r["IMG-modifié.jpg"].role == FileRole.EDITED


def test_live_photo_and_motion_photo_companions() -> None:
    r = run(["IMG_1.HEIC", "IMG_1.MOV"], {"IMG_1.HEIC.supplemental-metadata.json": "IMG_1.HEIC"})
    assert r["IMG_1.MOV"].role == FileRole.COMPANION and r["IMG_1.MOV"].state == AssocState.OK
    r2 = run(["PXL_1.MP.jpg", "PXL_1.MP"], {"PXL_1.MP.jpg.supplemental-metadata.json":
                                            "PXL_1.MP.jpg"})
    assert r2["PXL_1.MP"].role == FileRole.COMPANION


def test_one_json_for_two_originals_is_ambiguous() -> None:
    r = run(["IMG.jpg", "img.JPG"], {"IMG.jpg.json": "IMG.jpg"})
    assert all(a.state == AssocState.AMBIGUOUS for a in r.values())


def test_companion_with_two_possible_photos_is_ambiguous() -> None:
    r = run(["X.jpg", "X.heic", "X.mov"], {"X.jpg.json": "X.jpg", "X.heic.json": "X.heic"})
    assert r["X.mov"].state == AssocState.AMBIGUOUS
