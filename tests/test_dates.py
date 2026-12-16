"""Capture-date priority, validation, time zones and warnings (pure functions)."""

from __future__ import annotations

from datetime import datetime
from itertools import combinations
from zoneinfo import ZoneInfo

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from trieur.core import dates
from trieur.core.dates import DateSettings, decide, parse_meta_date
from trieur.core.models import DateSource, Reliability

NOW = datetime(2026, 1, 1)
PARIS = DateSettings(min_year=1990, video_tz=ZoneInfo("Europe/Paris"), now=NOW)
MTIME = datetime(2015, 6, 1, 12, 0, 0).timestamp()

# One candidate per priority level, all on different days.
LEVELS: list[tuple[DateSource, dict[str, str], str, datetime]] = [
    (DateSource.EXIF_ORIGINAL, {"ExifIFD:DateTimeOriginal": "2024:01:01 10:00:00"}, "x.jpg",
     datetime(2024, 1, 1, 10)),
    (DateSource.EXIF_CREATE, {"ExifIFD:CreateDate": "2023:01:01 10:00:00"}, "x.jpg",
     datetime(2023, 1, 1, 10)),
    (DateSource.XMP_IPTC, {"XMP-photoshop:DateCreated": "2022:01:01 10:00:00+02:00"}, "x.jpg",
     datetime(2022, 1, 1, 10)),
    (DateSource.VIDEO, {"Keys:CreationDate": "2021:01:01 10:00:00+01:00"}, "x.mov",
     datetime(2021, 1, 1, 10)),
    (DateSource.FILENAME, {}, "IMG_20200101_100000.jpg", datetime(2020, 1, 1, 10)),
    (DateSource.FILESYSTEM, {}, "x.jpg", datetime(2015, 6, 1, 12)),
]


@pytest.mark.parametrize("source, tags, name, expected", LEVELS)
def test_each_level_alone(source: DateSource, tags: dict[str, str], name: str,
                          expected: datetime) -> None:
    d = decide(tags, name, MTIME, PARIS)
    assert d.source == source
    assert d.date == expected
    assert d.reliability == dates.RELIABILITY[source]


@pytest.mark.parametrize("hi, lo", list(combinations(range(len(LEVELS)), 2)))
def test_levels_in_competition(hi: int, lo: int) -> None:
    s_hi, t_hi, n_hi, d_hi = LEVELS[hi]
    s_lo, t_lo, n_lo, _ = LEVELS[lo]
    tags = {**t_lo, **t_hi}
    name = n_hi if s_hi == DateSource.FILENAME else n_lo if s_lo == DateSource.FILENAME else "x"
    d = decide(tags, name + ("" if "." in name else ".jpg"), MTIME, PARIS)
    assert d.source == s_hi
    assert d.date == d_hi
    assert any(r.reason == dates.REASON_LOWER_PRIORITY for r in d.rejected)


@pytest.mark.parametrize("value, reason", [
    ("0000:00:00 00:00:00", dates.REASON_EMPTY),
    ("", dates.REASON_EMPTY),
    ("    ", dates.REASON_EMPTY),
    ("2024:13:01 10:00:00", dates.REASON_IMPOSSIBLE),
    ("2023:02:30 10:00:00", dates.REASON_IMPOSSIBLE),
    ("2024:01:01 25:00:00", dates.REASON_IMPOSSIBLE),
    ("1904:01:01 00:00:00", dates.REASON_SENTINEL),
    ("1970:01:01 00:00:00", dates.REASON_SENTINEL),
    ("1980:01:01 00:00:00", dates.REASON_SENTINEL),
    ("1985:05:05 10:00:00", dates.REASON_TOO_OLD),
    ("2099:01:01 10:00:00", dates.REASON_FUTURE),
    ("garbage", dates.REASON_UNPARSABLE),
    ("2024:08", dates.REASON_IMPRECISE),
])
def test_rejections_fall_through(value: str, reason: str) -> None:
    tags = {"ExifIFD:DateTimeOriginal": value, "ExifIFD:CreateDate": "2020:02:02 02:02:02"}
    d = decide(tags, "x.jpg", MTIME, PARIS)
    assert d.source == DateSource.EXIF_CREATE
    assert d.date == datetime(2020, 2, 2, 2, 2, 2)
    rej = [r for r in d.rejected if r.field == "ExifIFD:DateTimeOriginal"]
    assert rej and rej[0].reason == reason


def test_future_limit_is_now_plus_24h() -> None:
    ok = decide({"ExifIFD:DateTimeOriginal": "2026:01:01 20:00:00"}, "x.jpg", None, PARIS)
    assert ok.source == DateSource.EXIF_ORIGINAL
    ko = decide({"ExifIFD:DateTimeOriginal": "2026:01:02 01:00:00"}, "x.jpg", None, PARIS)
    assert ko.source == DateSource.NONE


def test_no_date_at_all() -> None:
    d = decide({}, "x.jpg", None, PARIS)
    assert d.date is None and d.source == DateSource.NONE and d.reliability == Reliability.NONE


def test_video_utc_near_midnight_changes_day() -> None:
    d = decide({"QuickTime:CreateDate": "2019:07:14 23:30:00"}, "v.mp4", None, PARIS)
    assert d.date == datetime(2019, 7, 15, 1, 30)
    assert dates.WARN_FROM_UTC in d.warnings


def test_video_utc_winter_and_summer_time() -> None:
    w = decide({"QuickTime:CreateDate": "2020:01:15 12:00:00"}, "v.mp4", None, PARIS)
    s = decide({"QuickTime:CreateDate": "2020:07:15 12:00:00"}, "v.mp4", None, PARIS)
    assert w.date == datetime(2020, 1, 15, 13)
    assert s.date == datetime(2020, 7, 15, 14)
    # DST switch night (2020-03-29 01:00 UTC → 03:00 CEST)
    d = decide({"QuickTime:CreateDate": "2020:03:29 01:30:00"}, "v.mp4", None, PARIS)
    assert d.date == datetime(2020, 3, 29, 3, 30)


def test_keys_creationdate_keeps_local_time() -> None:
    d = decide({"Keys:CreationDate": "2019:07:14 23:30:00-04:00",
                "QuickTime:CreateDate": "2019:07:15 03:30:00"}, "v.mov", None, PARIS)
    assert d.date == datetime(2019, 7, 14, 23, 30)
    assert d.offset == "-04:00"
    assert dates.WARN_FROM_UTC not in d.warnings


def test_exif_with_offset_is_not_converted() -> None:
    d = decide({"ExifIFD:DateTimeOriginal": "2019:03:31 02:30:00",
                "ExifIFD:OffsetTimeOriginal": "+05:30",
                "ExifIFD:SubSecTimeOriginal": "25"}, "x.jpg", None, PARIS)
    assert d.date == datetime(2019, 3, 31, 2, 30, 0, 250000)
    assert d.offset == "+05:30"


@pytest.mark.parametrize("group", ["Matroska", "Info"])  # ExifTool 12 / ExifTool 13
def test_matroska_z_is_converted(group: str) -> None:
    d = decide({f"{group}:DateTimeOriginal": "2019:07:14 10:00:00Z"}, "v.mkv", None, PARIS)
    assert d.date == datetime(2019, 7, 14, 12)
    assert d.source == DateSource.VIDEO


def test_iptc_date_and_time() -> None:
    d = decide({"IPTC:DateCreated": "2021:03:04", "IPTC:TimeCreated": "05:06:07+01:00"},
               "x.jpg", None, PARIS)
    assert d.date == datetime(2021, 3, 4, 5, 6, 7) and d.source == DateSource.XMP_IPTC


def test_sidecar_is_level_three() -> None:
    d = decide({}, "x.jpg", MTIME, PARIS,
               sidecar_tags={"XMP-exif:DateTimeOriginal": "2009:05:05 05:05:05"})
    assert d.source == DateSource.XMP_IPTC and d.field.startswith("sidecar:")
    exif_wins = decide({"ExifIFD:DateTimeOriginal": "2010:01:01 00:00:01"}, "x.jpg", MTIME,
                       PARIS, sidecar_tags={"XMP-exif:DateTimeOriginal": "2009:05:05 05:05:05"})
    assert exif_wins.source == DateSource.EXIF_ORIGINAL


def test_inconsistent_and_suspicious_warnings() -> None:
    d = decide({"ExifIFD:DateTimeOriginal": "2010:01:01 00:00:00"}, "IMG_20200101_120000.jpg",
               None, PARIS)
    assert dates.WARN_INCONSISTENT in d.warnings
    assert dates.WARN_SUSPICIOUS_CLOCK in d.warnings
    ok = decide({"ExifIFD:DateTimeOriginal": "2020:01:01 13:00:00"}, "IMG_20200101_120000.jpg",
                None, PARIS)
    assert dates.WARN_INCONSISTENT not in ok.warnings


def test_filename_without_time_is_noon_and_flagged() -> None:
    d = decide({}, "2024-08-24.jpg", None, PARIS)
    assert d.date == datetime(2024, 8, 24, 12) and not d.time_known
    assert dates.WARN_TIME_UNKNOWN in d.warnings


def test_filename_out_of_range_rejected() -> None:
    d = decide({}, "IMG_19850101_000000.jpg", MTIME, PARIS)
    assert d.source == DateSource.FILESYSTEM
    assert any(r.field.startswith("filename") for r in d.rejected)


def test_bad_mtime_ignored() -> None:
    d = decide({}, "x.jpg", 0.0, PARIS)
    assert d.source == DateSource.NONE
    d = decide({}, "x.jpg", 1e20, PARIS)
    assert d.source == DateSource.NONE


def test_parse_meta_date_forms() -> None:
    assert parse_meta_date("2024:08:24 14:32:56.123+02:00").offset is not None
    assert parse_meta_date("2024-08-24T14:32:56Z").is_utc_marker
    assert not parse_meta_date("2024:08:24").time_known
    assert parse_meta_date("2024:08:24 14:32").local == datetime(2024, 8, 24, 14, 32)


def test_settings_from() -> None:
    s = dates.settings_from(1995, "Europe/Paris")
    assert s.min_year == 1995 and s.video_tz is not None
    assert dates.settings_from(1990, "").video_tz is None


_tag_keys = st.sampled_from([
    "ExifIFD:DateTimeOriginal", "ExifIFD:CreateDate", "XMP-xmp:CreateDate", "IPTC:DateCreated",
    "QuickTime:CreateDate", "Keys:CreationDate", "Matroska:DateTimeOriginal", "PNG:CreationTime",
    "ExifIFD:SubSecTimeOriginal", "ExifIFD:OffsetTimeOriginal", "IPTC:TimeCreated",
])
_values = st.one_of(st.text(max_size=40), st.integers(), st.floats(allow_nan=True),
                    st.none(), st.lists(st.text(max_size=10), max_size=2),
                    st.from_regex(r"\d{4}[:\-]\d{1,2}[:\-]\d{1,2}( \d{1,2}:\d{1,2}:\d{1,2})?"
                                  r"([+\-]\d{2}:\d{2}|Z)?", fullmatch=True))


@settings(max_examples=400, deadline=None)
@given(st.dictionaries(_tag_keys, _values, max_size=6), st.text(max_size=60),
       st.one_of(st.none(), st.floats(allow_nan=True, allow_infinity=True)))
def test_never_raises_and_stays_in_range(tags: dict, name: str, mtime: float | None) -> None:  # type: ignore[type-arg]
    d = decide(tags, name, mtime, PARIS)
    if d.date is not None:
        assert d.date.year >= 1990
        assert d.date <= datetime(2026, 1, 2, 23, 59, 59)
