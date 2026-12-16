"""Declarative builder of synthetic photo / video collections with expected truth.

``build_dataset(root, specs)`` creates every file under ``root/src`` (and optional
pre-existing files under ``root/dst``) and returns the specs, whose ``expected``
field is the truth the engine must find. Everything is deterministic.
"""

from __future__ import annotations

import hashlib
import os
import random
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from tests.datasets.meta_writer import write_tags

FIXED_MTIME = datetime(2015, 6, 1, 12, 0, 0).timestamp()
VIDEO_TZ = "Europe/Paris"


@dataclass(frozen=True)
class Expected:
    date: str | None  # "YYYY-MM-DD HH:MM:SS" (local wall clock) or None
    sources: tuple[str, ...]  # acceptable DateSource values
    dest: str | None  # destination relative to the destination root (YEAR_MONTH), or None
    action: str = "transfer"
    dup_status: str = "unique"
    renamed: bool = False
    warnings: tuple[str, ...] = ()


@dataclass
class FileSpec:
    rel: str
    maker: str  # jpeg png tiff webp gif heic avif raw bytes text video empty
    expected: Expected | None = None
    tags: dict[str, str] = field(default_factory=dict)
    seed: int = 0
    size: int = 0  # for "bytes"
    mtime: float = FIXED_MTIME
    copy_of: str | None = None
    video_time: str | None = None  # ffmpeg creation_time (UTC, ISO)
    in_destination: bool = False  # file created under dst/ before the run
    kind: str = "photo"


def _color(seed: int) -> tuple[int, int, int]:
    rnd = random.Random(seed)
    return rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)


def _image(path: Path, fmt: str, seed: int) -> None:
    from PIL import Image

    img = Image.new("RGB", (16, 16), _color(seed))
    # a few deterministic pixels so that different seeds always differ
    for i in range(16):
        img.putpixel((i, (seed * 7 + i) % 16), _color(seed + i + 1))
    if fmt == "heic":
        import pillow_heif

        pillow_heif.register_heif_opener()
        img.save(path, format="HEIF", quality=80)
    elif fmt == "avif":
        img.save(path, format="AVIF", quality=80)
    elif fmt == "gif":
        img.convert("P").save(path, format="GIF")
    elif fmt in ("tiff", "raw"):
        img.save(path, format="TIFF")
    else:
        img.save(path, format={"jpeg": "JPEG", "png": "PNG", "webp": "WEBP"}[fmt])


def _video(path: Path, creation: str | None) -> None:
    ff = shutil.which("ffmpeg")
    if ff is None:
        raise RuntimeError("ffmpeg is required to build video fixtures")
    args = [ff, "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=blue:s=16x16:d=0.2"]
    if creation:
        args += ["-metadata", f"creation_time={creation}"]
    if path.suffix.lower() in (".mts", ".m2ts"):
        args += ["-f", "mpegts"]
    args.append(str(path))
    subprocess.run(args, check=True, capture_output=True, timeout=60)


def build_file(root: Path, spec: FileSpec, built: dict[str, Path]) -> Path:
    base = root / ("dst" if spec.in_destination else "src")
    path = base / spec.rel
    path.parent.mkdir(parents=True, exist_ok=True)
    if spec.copy_of:
        shutil.copyfile(built[spec.copy_of], path)
    elif spec.maker == "video":
        _video(path, spec.video_time)
    elif spec.maker == "bytes":
        rnd = random.Random(spec.seed)
        path.write_bytes(bytes(rnd.randrange(256) for _ in range(spec.size or 1000)))
    elif spec.maker == "text":
        path.write_text("this is not an image\n", encoding="utf-8")
    elif spec.maker == "empty":
        path.write_bytes(b"")
    elif spec.maker == "xmp":
        path.write_text('<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
                        '<x:xmpmeta xmlns:x="adobe:ns:meta/"></x:xmpmeta>\n'
                        '<?xpacket end="w"?>', encoding="utf-8")
    else:
        _image(path, spec.maker, spec.seed)
    if spec.tags and not spec.copy_of:
        write_tags(path, spec.tags)
    os.utime(path, (spec.mtime, spec.mtime))
    built[spec.rel] = path
    return path


def build_dataset(root: Path, specs: list[FileSpec]) -> list[FileSpec]:
    built: dict[str, Path] = {}
    for spec in specs:
        if spec.copy_of is None:
            build_file(root, spec, built)
    for spec in specs:
        if spec.copy_of is not None:
            build_file(root, spec, built)
    return specs


def snapshot_tree(path: Path) -> dict[str, tuple[int, int, str]]:
    """{relative path: (size, mtime_ns, sha256)} for every file under *path*."""
    out: dict[str, tuple[int, int, str]] = {}
    if not path.exists():
        return out
    for p in sorted(path.rglob("*")):
        if p.is_file():
            st = p.stat()
            out[p.relative_to(path).as_posix()] = (
                st.st_size, st.st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
    return out


def scale(root: Path, n: int, per_dir: int = 500) -> int:
    """Fast large tree of tiny files named with dates (no ExifTool, no images)."""
    src = root / "src"
    for i in range(n):
        d = src / f"d{i // per_dir:05d}"
        if i % per_dir == 0:
            d.mkdir(parents=True, exist_ok=True)
        day = 1 + i % 28
        month = 1 + (i // 28) % 12
        name = d / f"IMG_{2000 + i % 20}{month:02d}{day:02d}_{i % 24:02d}0000_{i}.jpg"
        name.write_bytes(i.to_bytes(4, "little") + b"\xff" * (i % 7))
    return n


E, X, C, V = "exif_datetimeoriginal", "xmp_iptc", "exif_createdate", "video_metadata"
F, S, N = "filename", "filesystem_mtime", "none"
UNKNOWN = "Unknown Date/"


def standard_spec() -> list[FileSpec]:
    """About sixty files covering every date source, format and duplicate case."""
    s: list[FileSpec] = []

    def add(rel: str, maker: str, exp: Expected | None, **kw: object) -> None:
        s.append(FileSpec(rel, maker, exp, seed=len(s) + 1, **kw))  # type: ignore[arg-type]

    # ---- each date source
    add("camera/IMG_0001.jpg", "jpeg",
        Expected("2024-08-24 14:32:56", (E,), "2024/08/IMG_0001.jpg", dup_status="unique"),
        tags={"DateTimeOriginal": "2024:08:24 14:32:56", "Make": "Canon", "Model": "EOS"})
    add("camera/IMG_0001.xmp", "xmp", None, kind="sidecar")
    add("camera/IMG_0002.jpg", "jpeg",
        Expected("2023-12-31 23:59:59", (C,), "2023/12/IMG_0002.jpg", dup_status="original"),
        tags={"CreateDate": "2023:12:31 23:59:59"})
    add("camera/IMG_0003.jpg", "jpeg",
        Expected("2022-05-01 10:00:00", (X,), "2022/05/IMG_0003.jpg"),
        tags={"XMP-exif:DateTimeOriginal": "2022:05:01 10:00:00"})
    add("camera/IMG_0004.jpg", "jpeg",
        Expected("2021-03-04 05:06:07", (X,), "2021/03/IMG_0004.jpg"),
        tags={"IPTC:DateCreated": "2021:03:04", "IPTC:TimeCreated": "05:06:07"})
    add("camera/IMG_0005.jpg", "jpeg",
        Expected("2020-02-29 12:00:00", (C,), "2020/02/IMG_0005.jpg"),
        tags={"DateTimeOriginal": "0000:00:00 00:00:00", "CreateDate": "2020:02:29 12:00:00"})
    add("camera/bad_1980.jpg", "jpeg",
        Expected("2015-06-01 12:00:00", (S,), UNKNOWN + "bad_1980.jpg"),
        tags={"DateTimeOriginal": "1980:01:01 00:00:00"})
    add("camera/future.jpg", "jpeg",
        Expected("2015-06-01 12:00:00", (S,), UNKNOWN + "future.jpg"),
        tags={"DateTimeOriginal": "2099:01:01 00:00:00"})
    add("camera/offset.jpg", "jpeg",
        Expected("2019-03-31 02:30:00", (E,), "2019/03/offset.jpg"),
        tags={"DateTimeOriginal": "2019:03:31 02:30:00", "OffsetTimeOriginal": "+05:30"})

    # ---- file name patterns
    add("phone/IMG_20240824_143256.jpg", "bytes",
        Expected("2024-08-24 14:32:56", (F,), "2024/08/IMG_20240824_143256.jpg"), size=900)
    add("phone/2024-08-24.jpg", "bytes",
        Expected("2024-08-24 12:00:00", (F,), "2024/08/2024-08-24.jpg"), size=901)
    add("phone/20240825.jpg", "bytes",
        Expected("2024-08-25 12:00:00", (F,), "2024/08/20240825.jpg"), size=902)
    add("whatsapp/IMG-20240826-WA0001.jpg", "bytes",
        Expected("2024-08-26 12:00:00", (F,), "2024/08/IMG-20240826-WA0001.jpg"), size=903)
    add("phone/VID_20240824_143256.mp4", "video",
        Expected("2019-07-14 12:00:00", (V,), "2019/07/VID_20240824_143256.mp4"),
        video_time="2019-07-14T10:00:00Z", kind="video")
    add("phone/0612345678.jpg", "bytes",
        Expected("2015-06-01 12:00:00", (S,), UNKNOWN + "0612345678.jpg"), size=904)

    # ---- formats
    add("formats/pic.png", "png", Expected("2018-01-02 03:04:05", (X,), "2018/01/pic.png"),
        tags={"PNG:CreationTime": "2018:01:02 03:04:05"})
    add("formats/pic.tif", "tiff", Expected("2017-01-01 10:00:00", (E,), "2017/01/pic.tif"),
        tags={"DateTimeOriginal": "2017:01:01 10:00:00"})
    add("formats/pic.webp", "webp", Expected("2016-02-02 10:00:00", (E,), "2016/02/pic.webp"),
        tags={"DateTimeOriginal": "2016:02:02 10:00:00"})
    add("formats/pic.gif", "gif", Expected("2016-03-03 10:00:00", (X,), "2016/03/pic.gif"),
        tags={"XMP-exif:DateTimeOriginal": "2016:03:03 10:00:00"})
    add("formats/pic.heic", "heic", Expected("2016-04-04 10:00:00", (E,), "2016/04/pic.heic"),
        tags={"DateTimeOriginal": "2016:04:04 10:00:00"})
    add("formats/pic.avif", "avif", Expected("2016-05-05 10:00:00", (E,), "2016/05/pic.avif"),
        tags={"DateTimeOriginal": "2016:05:05 10:00:00"})
    for i, ext in enumerate(("dng", "cr2", "nef", "arw", "orf", "rw2")):
        add(f"raw/R{i}.{ext}", "raw",
            Expected(f"2014-0{i + 1}-10 10:00:00", (E,), f"2014/0{i + 1}/R{i}.{ext}"),
            tags={"DateTimeOriginal": f"2014:0{i + 1}:10 10:00:00"})
    for ext in ("cr3", "raf"):
        add(f"raw/IMG_20130710_101010.{ext}", "bytes",
            Expected("2013-07-10 10:10:10", (F,), f"2013/07/IMG_20130710_101010.{ext}"),
            size=1200 + len(ext))
    add("video/clip.mov", "video", Expected("2019-07-14 12:00:00", (V,), "2019/07/clip.mov"),
        video_time="2019-07-14T10:00:00Z", kind="video")
    add("video/clip.mkv", "video", Expected("2019-07-14 12:00:00", (V,), "2019/07/clip.mkv"),
        video_time="2019-07-14T10:00:00Z", kind="video")
    add("video/clip.wmv", "video", Expected("2019-07-14 12:00:00", (V,), "2019/07/clip.wmv"),
        video_time="2019-07-14T10:00:00Z", kind="video")
    for ext in ("avi", "mts", "m2ts"):
        add(f"video/VID_20190714_120000.{ext}", "video",
            Expected("2019-07-14 12:00:00", (V, F), f"2019/07/VID_20190714_120000.{ext}"),
            video_time="2019-07-14T10:00:00Z", kind="video")
    add("video/late.mp4", "video", Expected("2019-07-15 01:30:00", (V,), "2019/07/late.mp4"),
        video_time="2019-07-14T23:30:00Z", kind="video")

    # ---- duplicates and conflicts
    add("dups/a/same.jpg", "jpeg",
        Expected("2024-01-01 10:00:00", (E,), "2024/01/same.jpg", dup_status="original"),
        tags={"DateTimeOriginal": "2024:01:01 10:00:00"})
    add("dups/b/same.jpg", "jpeg",
        Expected("2024-01-01 10:00:00", (E,), None, action="skip_duplicate",
                 dup_status="identical"), copy_of="dups/a/same.jpg")
    add("dups/b/IMG_0001.jpg", "jpeg",
        Expected("2024-08-24 14:32:56", (E,), "2024/08/IMG_0001_001.jpg", renamed=True),
        tags={"DateTimeOriginal": "2024:08:24 14:32:56", "Make": "Canon", "Model": "EOS"})
    add("dups/c/renamed_copy.jpg", "jpeg",
        Expected("2023-12-31 23:59:59", (C,), None, action="skip_duplicate",
                 dup_status="identical"), copy_of="camera/IMG_0002.jpg")
    add("same_size/IMG_20120101_000001.jpg", "bytes",
        Expected("2012-01-01 00:00:01", (F,), "2012/01/IMG_20120101_000001.jpg"), size=777)
    add("same_size/IMG_20120101_000002.jpg", "bytes",
        Expected("2012-01-01 00:00:02", (F,), "2012/01/IMG_20120101_000002.jpg"), size=777)
    add("conflicts/x/IMG.JPG", "jpeg", Expected("2011-11-11 11:11:11", (E,), "2011/11/IMG.JPG"),
        tags={"DateTimeOriginal": "2011:11:11 11:11:11"})
    add("conflicts/y/img.jpg", "jpeg",
        Expected("2011-11-11 11:11:12", (E,), "2011/11/img_001.jpg", renamed=True),
        tags={"DateTimeOriginal": "2011:11:11 11:11:12"})

    # ---- sidecars and pairs
    add("pair/DSC_0100.dng", "raw",
        Expected("2010-10-10 10:10:10", (E,), "2010/10/DSC_0100_001.dng", renamed=True),
        tags={"DateTimeOriginal": "2010:10:10 10:10:10"})
    add("pair/DSC_0100.jpg", "jpeg",
        Expected("2010-10-10 10:10:10", (E,), "2010/10/DSC_0100_001.jpg", renamed=True),
        tags={"DateTimeOriginal": "2010:10:10 10:10:10"})
    add("pair/DSC_0100.xmp", "xmp", None, kind="sidecar")
    add("2010/10/DSC_0100.jpg", "bytes", None, size=55, in_destination=True)
    add("side/IMG_9000.jpg", "bytes",
        Expected("2009-05-05 05:05:05", (X,), "2009/05/IMG_9000.jpg"), size=905)
    add("side/IMG_9000.xmp", "xmp", None, kind="sidecar",
        tags={"XMP-exif:DateTimeOriginal": "2009:05:05 05:05:05"})
    add("misc/orphan.xmp", "xmp", None, kind="sidecar")

    # ---- bad and empty files
    add("misc/noinfo.png", "png", Expected("2015-06-01 12:00:00", (S,), UNKNOWN + "noinfo.png"))
    add("misc/empty.jpg", "empty", Expected("2015-06-01 12:00:00", (S,), UNKNOWN + "empty.jpg"))
    add("misc/fake.jpg", "text", Expected("2015-06-01 12:00:00", (S,), UNKNOWN + "fake.jpg"))
    add("misc/Ünïcødé 写真 фото 📷.jpg", "jpeg",
        Expected("2008-08-08 08:08:08", (E,), "2008/08/Ünïcødé 写真 фото 📷.jpg"),
        tags={"DateTimeOriginal": "2008:08:08 08:08:08"})

    # ---- excluded
    add("excluded/should_not_appear.jpg", "bytes", None, size=10)
    add("misc/thumbcache/thumb.jpg", "bytes", None, size=11)
    add("misc/notes.txt", "text", None)
    return s


STANDARD_EXCLUDED_DIR = "excluded"
STANDARD_PATTERNS = ("*cache*",)


def expected_media(specs: list[FileSpec]) -> dict[str, FileSpec]:
    """Specs of source media files that the scan must find, keyed by relative path."""
    return {s.rel: s for s in specs if s.expected is not None and not s.in_destination}
