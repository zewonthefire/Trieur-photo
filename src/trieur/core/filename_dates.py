"""Capture dates embedded in file names (``IMG_20240824_143256.jpg`` …).

The patterns are a data table, tried in order on the file name without extension.
A run of digits only matches when it is not glued to other digits, so serial and
phone numbers are not read as dates.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class FilenamePattern:
    name: str
    regex: re.Pattern[str]
    has_time: bool


@dataclass(frozen=True, slots=True)
class FilenameDate:
    date: datetime
    pattern: str
    time_known: bool
    matched: str


_D = r"(?P<y>(?:19|20)\d{2})"

PATTERNS: tuple[FilenamePattern, ...] = (
    # IMG_20240824_143256, VID_20240824_143256, PXL_20240824_143256123, 20240824-143256
    FilenamePattern(
        "yyyymmdd_hhmmss",
        re.compile(_D + r"(?P<m>\d{2})(?P<d>\d{2})[_\-T ](?P<H>\d{2})(?P<M>\d{2})(?P<S>\d{2})"
                   r"(?:\d{1,3})?(?!\d)", re.ASCII),
        True,
    ),
    # IMG-20240824-WA0001 (WhatsApp)
    FilenamePattern(
        "img-yyyymmdd-wa",
        re.compile(_D + r"(?P<m>\d{2})(?P<d>\d{2})-WA\d+", re.ASCII | re.IGNORECASE),
        False,
    ),
    # 2024-08-24, Screenshot_2024-08-24-14-32-56, WhatsApp Image 2024-08-24 at 14.32.56
    FilenamePattern(
        "yyyy-mm-dd[ hh.mm.ss]",
        re.compile(_D + r"(?P<sep>[-_.])(?P<m>\d{2})(?P=sep)(?P<d>\d{2})"
                   r"(?:(?:[ _.\-T]|\sat\s|_at_)(?P<H>\d{2})[.\-_:h](?P<M>\d{2})[.\-_:m]"
                   r"(?P<S>\d{2})s?)?(?!\d)", re.ASCII | re.IGNORECASE),
        True,
    ),
    # 20240824
    FilenamePattern(
        "yyyymmdd",
        re.compile(_D + r"(?P<m>\d{2})(?P<d>\d{2})(?!\d)", re.ASCII),
        False,
    ),
)

_NOT_AFTER_DIGIT = re.compile(r"\d$")


def parse_filename(stem: str) -> FilenameDate | None:
    """Return the first calendar-valid date found in *stem*, or None.

    Validation of the year range is left to :mod:`trieur.core.dates`.
    """
    for pat in PATTERNS:
        for m in pat.regex.finditer(stem):
            start = m.start()
            if start > 0 and _NOT_AFTER_DIGIT.search(stem[:start]):
                continue
            gd = m.groupdict()
            try:
                y, mo, d = int(gd["y"]), int(gd["m"]), int(gd["d"])
                time_known = pat.has_time and gd.get("H") is not None
                if time_known:
                    dt = datetime(y, mo, d, int(gd["H"]), int(gd["M"]), int(gd["S"]))
                else:
                    dt = datetime(y, mo, d, 12, 0, 0)
            except ValueError:
                continue
            return FilenameDate(dt, pat.name, time_known, m.group(0))
    return None
