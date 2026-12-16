"""Matching levels 1 to 4, videos, size prefilter (G3, G5)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from tests.gphotos import scenario as sc
from tests.gphotos import synth
from tests.gphotos.conftest import make_cfg
from trieur.core import hashing
from trieur.gphotos import imaging
from trieur.gphotos.importer import import_takeout
from trieur.gphotos.indexer import index_libraries
from trieur.gphotos.matching import run_matching
from trieur.gphotos.meta import MetaReader

FFMPEG = shutil.which("ffmpeg")


def best_levels(gp) -> dict[str, int]:  # type: ignore[no-untyped-def]
    return {r[0]: r[1] for r in gp.all(
        "SELECT e.name, MIN(m.level) FROM gp_export_file e LEFT JOIN gp_match m ON "
        "m.export_id=e.export_id GROUP BY e.export_id")}


def build(gp, tmp: Path, resolver, entries, copies, advanced=True,
          reader=lambda: MetaReader(use_exiftool=False)):  # type: ignore[no-untyped-def]
    z = synth.write_zip(tmp / "t" / "z.zip", entries)
    cfg = make_cfg(tmp, [str(z)])
    for rel, data in copies:
        p = tmp / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    import_takeout(gp, sc.EMAIL, [str(z)], cfg.edited_suffixes)
    index_libraries(gp, cfg, resolver)
    res = run_matching(gp, cfg, advanced=advanced, reader_factory=reader)
    return cfg, res


def test_identical_files_different_names(gp, tmp_path: Path, resolver) -> None:
    a = synth.jpeg_bytes(1)
    build(gp, tmp_path, resolver, synth.media_with_json("P", "A.jpg", a, 1),
          [("lib1/totally_other_name.jpg", a)], advanced=False)
    assert best_levels(gp) == {"A.jpg": 1}


def test_different_files_same_name(gp, tmp_path: Path, resolver) -> None:
    build(gp, tmp_path, resolver, synth.media_with_json("P", "A.jpg", synth.jpeg_bytes(1), 1),
          [("lib1/A.jpg", synth.jpeg_bytes(50, date="1999:01:01 00:00:00"))], advanced=True)
    lv = best_levels(gp)
    assert lv["A.jpg"] is None or lv["A.jpg"] >= 4


def test_size_prefilter_hashes_only_common_sizes(gp, tmp_path: Path, resolver) -> None:
    a = synth.jpeg_bytes(1)
    others = [(f"lib1/other_{i}.jpg", synth.jpeg_bytes(200 + i, size=(50 + i, 40)))
              for i in range(5)]
    hashing.COUNTER.full_paths.clear()
    _cfg, res = build(gp, tmp_path, resolver, synth.media_with_json("P", "A.jpg", a, 1),
                      [("lib1/A.jpg", a), *others], advanced=False)
    assert res.local_hashed == 1 and res.export_hashed == 1
    assert not any("other_" in p for p in hashing.COUNTER.full_paths)


def test_modified_exif_is_level2_identical_pixels(gp, tmp_path: Path, resolver) -> None:
    exported = synth.jpeg_bytes(1, model="SynthCam")
    import io

    from PIL import Image

    img = Image.open(io.BytesIO(exported))
    buf = io.BytesIO()
    exif = img.getexif()
    exif[272] = "EditedModel"
    # same pixels: re-save losslessly is impossible in JPEG, so keep the scan data and
    # only change metadata via a PNG of the decoded pixels
    img.save(buf, "PNG")
    build(gp, tmp_path, resolver, synth.media_with_json("P", "A.jpg", exported, 1),
          [("lib1/A.png", buf.getvalue())])
    assert best_levels(gp) == {"A.jpg": 2}


def test_recompressed_is_level3(gp, tmp_path: Path, resolver) -> None:
    build(gp, tmp_path, resolver,
          synth.media_with_json("P", "A.jpg", synth.jpeg_bytes(1, quality=95), 1),
          [("lib1/A_small.jpg", synth.jpeg_bytes(1, size=(64, 48), quality=60))])
    assert best_levels(gp) == {"A.jpg": 3}
    detail = gp.scalar("SELECT detail FROM gp_match WHERE level=3")
    assert "pHash" in detail


def test_metadata_candidate_level4(gp, tmp_path: Path, resolver) -> None:
    # visually different picture, same capture date and same name: candidate only
    build(gp, tmp_path, resolver,
          synth.media_with_json("P", "A.jpg", synth.jpeg_bytes(1), 1),
          [("lib1/A.jpg", synth.jpeg_bytes(77, size=(96, 72)))],
          reader=lambda: MetaReader(use_exiftool=False))
    assert best_levels(gp) == {"A.jpg": 4}


def test_corrupted_local_file_is_not_a_match(gp, tmp_path: Path, resolver) -> None:
    a = synth.jpeg_bytes(1)
    broken = a[: len(a) // 2]
    build(gp, tmp_path, resolver, synth.media_with_json("P", "A.jpg", a, 1),
          [("lib1/A.jpg", broken)], reader=lambda: MetaReader(use_exiftool=False))
    assert best_levels(gp)["A.jpg"] in (None, 4)


def test_perceptual_hashes_stable() -> None:
    import io

    h1 = imaging.hash_image(io.BytesIO(synth.jpeg_bytes(3, quality=95)))
    h2 = imaging.hash_image(io.BytesIO(synth.jpeg_bytes(3, size=(64, 48), quality=60)))
    h3 = imaging.hash_image(io.BytesIO(synth.jpeg_bytes(4)))
    assert imaging.hamming(h1.phash, h2.phash) <= 6
    assert imaging.hamming(h1.phash, h3.phash) > 10
    idx = imaging.PerceptualIndex()
    idx.add(1, h1.phash, h1.dhash, h1.ahash)
    idx.add(3, h3.phash, h3.dhash, h3.ahash)
    assert [k for k, *_ in idx.query(h2.phash, h2.dhash, h2.ahash, 6, 8, 8)] == [1]


def test_orientation_applied(gp, tmp_path: Path) -> None:
    import io

    h = imaging.hash_image(io.BytesIO(synth.jpeg_bytes(3, size=(96, 72), orientation=6)))
    assert (h.width, h.height) == (72, 96)


def _video(path: Path, seconds: float, size: str = "64x48", crf: int = 30,
           rate: int = 25) -> bytes:
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"testsrc=d={seconds}:s={size}:r={rate}", "-c:v", "libx264", "-crf",
                    str(crf), "-pix_fmt", "yuv420p", str(path)], check=True)
    return path.read_bytes()


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg not installed")
def test_videos_exact_and_reencoded(gp, tmp_path: Path, resolver) -> None:
    v1 = _video(tmp_path / "v1.mp4", 2)
    v3 = _video(tmp_path / "v3.mp4", 3)
    v3b = _video(tmp_path / "v3b.mp4", 3, crf=45)  # same content, other encoding
    entries = synth.media_with_json("P", "V1.mp4", v1, 1) + \
        synth.media_with_json("P", "V2.mp4", v3, 2)
    build(gp, tmp_path, resolver, entries,
          [("lib1/V1.mp4", v1), ("lib1/V2.mp4", v3b)], reader=MetaReader)
    lv = best_levels(gp)
    assert lv["V1.mp4"] == 1
    assert lv["V2.mp4"] in (3, 4)  # different encoding: manual review only
