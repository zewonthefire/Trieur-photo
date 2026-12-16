"""Capture-date resolution. Pure functions: tags in, :class:`DateDecision` out.

Priority (first valid candidate wins):

1. EXIF DateTimeOriginal            (high)
2. EXIF CreateDate                  (high)
3. XMP / IPTC / PNG, then sidecar   (good)
4. Video container metadata         (good)
5. Date in the file name            (medium)
6. File-system modification time    (low)

Every rejected candidate is kept with the reason, for the preview and the reports.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from typing import Any

from trieur.core.filename_dates import parse_filename
from trieur.core.models import DateDecision, DateSource, RejectedCandidate, Reliability

WARN_INCONSISTENT = "Incohérent"
WARN_SUSPICIOUS_CLOCK = "Horloge suspecte"
WARN_FROM_UTC = "Converti depuis UTC"
WARN_TIME_UNKNOWN = "Heure inconnue"

REASON_EMPTY = "valeur vide ou nulle"
REASON_UNPARSABLE = "valeur non analysable"
REASON_IMPOSSIBLE = "date de calendrier impossible"
REASON_SENTINEL = "valeur sentinelle (date zéro)"
REASON_TOO_OLD = "antérieure à l'année minimale"
REASON_FUTURE = "dans le futur"
REASON_IMPRECISE = "date incomplète"
REASON_LOWER_PRIORITY = "valide, non retenue (priorité inférieure)"

SENTINEL_DAYS = frozenset({(1904, 1, 1), (1970, 1, 1), (1980, 1, 1)})
INCONSISTENCY_LIMIT = timedelta(hours=48)

RELIABILITY = {
    DateSource.EXIF_ORIGINAL: Reliability.HIGH,
    DateSource.EXIF_CREATE: Reliability.HIGH,
    DateSource.XMP_IPTC: Reliability.GOOD,
    DateSource.VIDEO: Reliability.GOOD,
    DateSource.FILENAME: Reliability.MEDIUM,
    DateSource.FILESYSTEM: Reliability.LOW,
    DateSource.MANUAL: Reliability.HIGH,
    DateSource.NONE: Reliability.NONE,
}

# Interpretation of a tag value's time zone.
TZ_LOCAL = "local"  # wall-clock time of the camera; an explicit offset is kept as is
TZ_UTC = "utc"  # UTC by specification (QuickTime / MP4) unless an offset is present

_EXIF_GROUPS = ("ExifIFD", "IFD0", "SubIFD", "EXIF")
_QT_GROUPS = ("QuickTime", "Track", "Media", "Video", "Audio")

# (source, group prefixes, tag, tz rule) in priority order inside each level.
_RULES: tuple[tuple[DateSource, tuple[str, ...], str, str], ...] = (
    (DateSource.EXIF_ORIGINAL, _EXIF_GROUPS, "DateTimeOriginal", TZ_LOCAL),
    (DateSource.EXIF_CREATE, _EXIF_GROUPS, "CreateDate", TZ_LOCAL),
    (DateSource.XMP_IPTC, ("XMP-exif",), "DateTimeOriginal", TZ_LOCAL),
    (DateSource.XMP_IPTC, ("XMP-photoshop",), "DateCreated", TZ_LOCAL),
    (DateSource.XMP_IPTC, ("XMP-xmp",), "CreateDate", TZ_LOCAL),
    (DateSource.XMP_IPTC, ("XMP-iptcCore", "XMP-iptcExt"), "DateCreated", TZ_LOCAL),
    (DateSource.XMP_IPTC, ("IPTC",), "DateCreated", TZ_LOCAL),
    (DateSource.XMP_IPTC, ("PNG",), "CreationTime", TZ_LOCAL),
    (DateSource.VIDEO, ("Keys",), "CreationDate", TZ_LOCAL),
    (DateSource.VIDEO, ("UserData", "ItemList"), "DateTimeOriginal", TZ_LOCAL),
    (DateSource.VIDEO, _QT_GROUPS, "CreateDate", TZ_UTC),
    (DateSource.VIDEO, _QT_GROUPS, "MediaCreateDate", TZ_UTC),
    (DateSource.VIDEO, _QT_GROUPS, "TrackCreateDate", TZ_UTC),
    # ExifTool 12 reports the Matroska segment date in group "Matroska", 13+ in "Info".
    (DateSource.VIDEO, ("Matroska", "Info"), "DateTimeOriginal", TZ_UTC),
    (DateSource.VIDEO, ("H264", "M2TS"), "DateTimeOriginal", TZ_LOCAL),
    (DateSource.VIDEO, ("RIFF",), "DateTimeOriginal", TZ_LOCAL),
    (DateSource.VIDEO, ("RIFF",), "DateCreated", TZ_LOCAL),
    (DateSource.VIDEO, ("ASF",), "CreationDate", TZ_UTC),
)

_DATE_RE = re.compile(
    r"^\s*(?P<y>\d{4})[:\-/.](?P<m>\d{1,2})(?:[:\-/.](?P<d>\d{1,2}))?"
    r"(?:[ T]+(?P<H>\d{1,2}):(?P<M>\d{1,2})(?::(?P<S>\d{1,2}))?(?P<frac>[.,]\d+)?)?"
    r"\s*(?P<tz>Z|[+\-]\d{2}:?\d{2}|[+\-]\d{2})?\s*(?:DST)?\s*$",
    re.IGNORECASE | re.ASCII,
)
_TIME_RE = re.compile(
    r"^\s*(?P<H>\d{1,2}):(?P<M>\d{1,2})(?::(?P<S>\d{1,2}))?(?P<frac>[.,]\d+)?"
    r"\s*(?P<tz>Z|[+\-]\d{2}:?\d{2})?\s*$", re.ASCII | re.IGNORECASE)


class CandidateError(ValueError):
    """A metadata value that cannot be used as a date; ``args[0]`` is the reason."""


@dataclass(frozen=True, slots=True)
class ParsedDate:
    local: datetime  # naive wall-clock value as written in the tag
    offset: timedelta | None  # explicit offset, timedelta(0) for "Z"
    is_utc_marker: bool
    time_known: bool


@dataclass(frozen=True)
class DateSettings:
    min_year: int = 1990
    video_tz: tzinfo | None = None  # None = system local time zone
    now: datetime | None = None  # injectable clock for tests


def _offset(text: str) -> timedelta:
    if text.upper() == "Z":
        return timedelta(0)
    sign = -1 if text[0] == "-" else 1
    digits = text[1:].replace(":", "")
    hours = int(digits[:2])
    minutes = int(digits[2:4]) if len(digits) >= 4 else 0
    if hours > 14 or minutes > 59:
        raise CandidateError(REASON_UNPARSABLE)
    return sign * timedelta(hours=hours, minutes=minutes)


def parse_meta_date(value: Any, time_value: Any = None) -> ParsedDate:
    """Parse an ExifTool date string. Raise :class:`CandidateError` with a reason."""
    if value is None:
        raise CandidateError(REASON_EMPTY)
    text = str(value).strip()
    if not text or set(text) <= set("0: -.T/+Z"):
        raise CandidateError(REASON_EMPTY)
    m = _DATE_RE.match(text)
    if not m:
        raise CandidateError(REASON_UNPARSABLE)
    gd = m.groupdict()
    if gd["d"] is None:
        raise CandidateError(REASON_IMPRECISE)
    y, mo, d = int(gd["y"]), int(gd["m"]), int(gd["d"])
    if y == 0 or mo == 0 or d == 0:
        raise CandidateError(REASON_EMPTY)
    tz_text = gd["tz"]
    time_known = gd["H"] is not None
    hh = int(gd["H"] or 0)
    mm = int(gd["M"] or 0)
    ss = int(gd["S"] or 0)
    if not time_known and time_value is not None and str(time_value).strip():
        tm = _TIME_RE.match(str(time_value))
        if tm:
            hh, mm, ss = int(tm["H"]), int(tm["M"]), int(tm["S"] or 0)
            tz_text = tm["tz"] or tz_text
            time_known = True
    if not time_known:
        hh, mm, ss = 12, 0, 0
    try:
        local = datetime(y, mo, d, hh, mm, ss)
    except ValueError as exc:
        raise CandidateError(REASON_IMPOSSIBLE) from exc
    offset = _offset(tz_text) if tz_text else None
    return ParsedDate(local, offset, bool(tz_text) and tz_text.upper() == "Z", time_known)


def _validate(dt: datetime, settings: DateSettings) -> None:
    if (dt.year, dt.month, dt.day) in SENTINEL_DAYS:
        raise CandidateError(REASON_SENTINEL)
    if dt.year < settings.min_year:
        raise CandidateError(REASON_TOO_OLD)
    now = settings.now or datetime.now()
    if dt > now + timedelta(hours=24):
        raise CandidateError(REASON_FUTURE)


def utc_to_local(dt_utc: datetime, tz: tzinfo | None) -> datetime:
    """Convert a naive UTC value to naive wall-clock time in *tz* (None = system zone)."""
    aware = dt_utc.replace(tzinfo=UTC)
    try:
        converted = aware.astimezone(tz) if tz is not None else aware.astimezone()
    except (OverflowError, OSError, ValueError):
        return dt_utc
    return converted.replace(tzinfo=None)


def _format_offset(off: timedelta | None) -> str:
    if off is None:
        return ""
    return datetime(2000, 1, 1, tzinfo=timezone(off)).strftime("%z")[:3] + ":" + (
        datetime(2000, 1, 1, tzinfo=timezone(off)).strftime("%z")[3:])


def _split_key(key: str) -> tuple[str, str]:
    if ":" in key:
        g, t = key.split(":", 1)
        return g, t
    return "", key


def _matching(tags: Mapping[str, Any], groups: tuple[str, ...], tag: str) -> list[str]:
    out = []
    for k in tags:
        g, t = _split_key(k)
        if t == tag and (not g or any(g.startswith(p) for p in groups)):
            out.append(k)
    out.sort(key=lambda k: (not k.startswith(groups[0]), k))
    return out


def _companion(tags: Mapping[str, Any], key: str, tag: str) -> Any:
    g, _ = _split_key(key)
    for cand in (f"{g}:{tag}", f"ExifIFD:{tag}", tag):
        if cand in tags:
            return tags[cand]
    return None


@dataclass(frozen=True, slots=True)
class _Candidate:
    source: DateSource
    field: str
    raw: str
    date: datetime
    offset: str
    time_known: bool
    converted: bool


def _metadata_candidates(tags: Mapping[str, Any], settings: DateSettings, prefix: str,
                         rejected: list[RejectedCandidate],
                         sources: frozenset[DateSource] | None = None) -> list[_Candidate]:
    out: list[_Candidate] = []
    for source, groups, tag, tz_rule in _RULES:
        if sources is not None and source not in sources:
            continue
        for key in _matching(tags, groups, tag):
            raw = tags[key]
            label = prefix + key
            if isinstance(raw, list):
                raw = raw[0] if raw else ""
            raw_text = str(raw)
            try:
                time_value = None
                if key.startswith("IPTC") and tag == "DateCreated":
                    time_value = tags.get("IPTC:TimeCreated")
                parsed = parse_meta_date(raw_text, time_value)
                _validate(parsed.local, settings)
                date = parsed.local
                converted = False
                offset = parsed.offset
                if tz_rule == TZ_UTC and (offset is None or parsed.is_utc_marker):
                    date = utc_to_local(parsed.local, settings.video_tz)
                    converted = True
                    offset = None
                if source == DateSource.EXIF_ORIGINAL:
                    sub = _companion(tags, key, "SubSecTimeOriginal")
                    off_text = _companion(tags, key, "OffsetTimeOriginal")
                    if off_text and offset is None:
                        try:
                            offset = _offset(str(off_text).strip())
                        except (CandidateError, ValueError, IndexError):
                            offset = None
                    if sub is not None:
                        digits = re.sub(r"\D", "", str(sub))[:6]
                        if digits:
                            date = date.replace(microsecond=int(digits.ljust(6, "0")))
                out.append(_Candidate(source, label, raw_text, date, _format_offset(offset),
                                      parsed.time_known, converted))
            except CandidateError as exc:
                rejected.append(RejectedCandidate(label, raw_text, str(exc.args[0])))
            except (ValueError, OverflowError, IndexError, TypeError):
                rejected.append(RejectedCandidate(label, raw_text, REASON_UNPARSABLE))
    return out


def decide(tags: Mapping[str, Any] | None, filename: str, mtime: float | None,
           settings: DateSettings | None = None,
           sidecar_tags: Mapping[str, Any] | None = None) -> DateDecision:
    """Resolve the capture date of one file. Never raises for malformed input."""
    settings = settings or DateSettings()
    tags = tags or {}
    rejected: list[RejectedCandidate] = []
    candidates = _metadata_candidates(tags, settings, "", rejected)
    if sidecar_tags:
        candidates += _metadata_candidates(
            sidecar_tags, settings, "sidecar:", rejected, frozenset({DateSource.XMP_IPTC}))
    # Stable ordering by level, keeping in-level rule order.
    order = {s: i for i, s in enumerate(RELIABILITY)}
    level = {DateSource.EXIF_ORIGINAL: 1, DateSource.EXIF_CREATE: 2, DateSource.XMP_IPTC: 3,
             DateSource.VIDEO: 4}
    candidates.sort(key=lambda c: level.get(c.source, order[c.source]))

    stem = filename.rsplit(".", 1)[0] if "." in filename else filename
    fname_candidate: _Candidate | None = None
    fd = parse_filename(stem)
    if fd is not None:
        try:
            _validate(fd.date, settings)
            fname_candidate = _Candidate(DateSource.FILENAME, f"filename:{fd.pattern}",
                                         fd.matched, fd.date, "", fd.time_known, False)
        except CandidateError as exc:
            rejected.append(RejectedCandidate(f"filename:{fd.pattern}", fd.matched,
                                              str(exc.args[0])))

    mtime_candidate: _Candidate | None = None
    if mtime is not None:
        try:
            dt = datetime.fromtimestamp(mtime)
            _validate(dt, settings)
            mtime_candidate = _Candidate(DateSource.FILESYSTEM, "filesystem:mtime",
                                         dt.isoformat(sep=" ", timespec="seconds"), dt, "",
                                         True, False)
        except CandidateError as exc:
            rejected.append(RejectedCandidate("filesystem:mtime", str(mtime), str(exc.args[0])))
        except (OverflowError, OSError, ValueError):
            rejected.append(RejectedCandidate("filesystem:mtime", str(mtime), REASON_UNPARSABLE))

    chosen: _Candidate | None = None
    if candidates:
        chosen = candidates[0]
    elif fname_candidate is not None:
        chosen = fname_candidate
    elif mtime_candidate is not None:
        chosen = mtime_candidate

    if chosen is None:
        return DateDecision(None, DateSource.NONE, Reliability.NONE, rejected=tuple(rejected))

    for other in [*candidates, fname_candidate, mtime_candidate]:
        if other is not None and other is not chosen:
            rejected.append(RejectedCandidate(other.field, other.raw, REASON_LOWER_PRIORITY))
    warnings: list[str] = []
    if chosen.converted:
        warnings.append(WARN_FROM_UTC)
    if not chosen.time_known:
        warnings.append(WARN_TIME_UNKNOWN)
    if (chosen.source not in (DateSource.FILENAME, DateSource.FILESYSTEM)
            and fname_candidate is not None
            and abs(chosen.date - fname_candidate.date) > INCONSISTENCY_LIMIT):
        warnings.append(WARN_INCONSISTENT)
    d = chosen.date
    if d.month == 1 and d.day == 1 and d.hour == 0 and d.minute == 0 and d.second == 0:
        warnings.append(WARN_SUSPICIOUS_CLOCK)
    return DateDecision(
        date=chosen.date, source=chosen.source, reliability=RELIABILITY[chosen.source],
        field=chosen.field, raw_value=chosen.raw, offset=chosen.offset,
        time_known=chosen.time_known, rejected=tuple(rejected), warnings=tuple(warnings))


def settings_from(min_year: int, tz_name: str, now: datetime | None = None) -> DateSettings:
    tz: tzinfo | None = None
    if tz_name:
        from zoneinfo import ZoneInfo

        tz = ZoneInfo(tz_name)
    return DateSettings(min_year=min_year, video_tz=tz, now=now)
