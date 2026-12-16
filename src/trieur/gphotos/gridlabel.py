"""Reading the accessible label of a Google Photos grid tile.

A tile is announced to screen readers with its kind and its date, for example
``Photo - Paysage - 12 mars 2023 14:05:12`` or ``Video - Portrait - Mar 12, 2023,
2:05:12 PM``. The exact wording is not documented and changes with the interface
language, so the parser is tolerant: it looks for a month name, a day, a year and an
optional time, in French or English, and gives up (``None``) rather than guess.

The date is the wall-clock time shown by Google Photos, the same clock as the
``DateTimeOriginal`` of the file, so it is compared with the local EXIF date as is.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime

_MONTHS: dict[str, int] = {}
for _num, _names in enumerate((
        ("janvier", "janv", "january", "jan"),
        ("fevrier", "fevr", "fev", "february", "feb"),
        ("mars", "march", "mar"),
        ("avril", "avr", "april", "apr"),
        ("mai", "may"),
        ("juin", "june", "jun"),
        ("juillet", "juil", "july", "jul"),
        ("aout", "august", "aug"),
        ("septembre", "sept", "september", "sep"),
        ("octobre", "oct", "october"),
        ("novembre", "nov", "november"),
        ("decembre", "dec", "december"),
), start=1):
    for _n in _names:
        _MONTHS[_n] = _num

_WORD = re.compile(r"[a-z]+|\d+")
_TIME = re.compile(
    r"(?<!\d)(\d{1,2})\s*(?::|h)\s*(\d{2})(?:\s*(?::|min)\s*(\d{2}))?(?!\d)"
    r"(?:\s*([ap])\.?\s*m\b\.?)?")
_VIDEO = ("video", "film")
_PHOTO = ("photo", "image")


@dataclass(frozen=True)
class LabelInfo:
    when: datetime | None
    has_time: bool = False
    has_seconds: bool = False
    video: bool | None = None  # None when the label does not say


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return text.casefold().replace(" ", " ").replace("\xa0", " ")


def parse_label(label: str) -> LabelInfo:
    text = _plain(label)
    kind: bool | None = None
    if any(w in text for w in _VIDEO):
        kind = True
    elif any(w in text for w in _PHOTO):
        kind = False
    tokens = [(m.group(0), m.start(), m.end()) for m in _WORD.finditer(text)]
    for i, (tok, _start, end) in enumerate(tokens):
        month = _MONTHS.get(tok)
        if month is None:
            continue
        day: int | None = None
        year: int | None = None
        # "12 mars 2023" / "12 Mar 2023"
        if i > 0 and tokens[i - 1][0].isdigit() and len(tokens[i - 1][0]) <= 2:
            day = int(tokens[i - 1][0])
            if i + 1 < len(tokens) and len(tokens[i + 1][0]) == 4 and tokens[i + 1][0].isdigit():
                year = int(tokens[i + 1][0])
                end = tokens[i + 1][2]
        # "Mar 12, 2023"
        if year is None and i + 2 < len(tokens) and tokens[i + 1][0].isdigit() and \
                len(tokens[i + 1][0]) <= 2 and len(tokens[i + 2][0]) == 4 and \
                tokens[i + 2][0].isdigit():
            day = int(tokens[i + 1][0])
            year = int(tokens[i + 2][0])
            end = tokens[i + 2][2]
        if day is None or year is None:
            continue
        hour = minute = second = 0
        has_time = has_seconds = False
        m = _TIME.search(text, end)
        if m and not text[end:m.start()].strip(" ,.-à:atle"):
            hour, minute = int(m.group(1)), int(m.group(2))
            has_time = True
            if m.group(3):
                second = int(m.group(3))
                has_seconds = True
            if m.group(4):
                if hour == 12:
                    hour = 0
                if m.group(4) == "p":
                    hour += 12
        try:
            when = datetime(year, month, day, hour, minute, second)
        except ValueError:
            return LabelInfo(None, video=kind)
        return LabelInfo(when, has_time, has_seconds, kind)
    return LabelInfo(None, video=kind)


def parse_exif_date(text: str) -> datetime | None:
    """``2023:03:12 14:05:12`` (ExifTool / Pillow form) or ISO; None when unreadable."""
    t = (text or "").strip()
    if not t:
        return None
    m = re.match(r"(\d{4})[:\-](\d{2})[:\-](\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?", t)
    if not m:
        return None
    try:
        y, mo, d, h, mi, sec = (int(g) if g else 0 for g in m.groups())
        return datetime(y, mo, d, h, mi, sec)
    except ValueError:
        return None
