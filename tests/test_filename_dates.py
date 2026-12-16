"""File-name date patterns from the specification and their false positives."""

from __future__ import annotations

from datetime import datetime

import pytest

from trieur.core.filename_dates import parse_filename


@pytest.mark.parametrize("stem, expected, time_known", [
    ("IMG_20240824_143256", datetime(2024, 8, 24, 14, 32, 56), True),
    ("2024-08-24", datetime(2024, 8, 24, 12, 0, 0), False),
    ("VID_20240824_143256", datetime(2024, 8, 24, 14, 32, 56), True),
    ("20240824", datetime(2024, 8, 24, 12, 0, 0), False),
    ("IMG-20240824-WA0001", datetime(2024, 8, 24, 12, 0, 0), False),
    ("PXL_20240824_143256123", datetime(2024, 8, 24, 14, 32, 56), True),
    ("Screenshot_2024-08-24-14-32-56", datetime(2024, 8, 24, 14, 32, 56), True),
    ("WhatsApp Image 2024-08-24 at 14.32.56", datetime(2024, 8, 24, 14, 32, 56), True),
    ("vacances 2019_07_14", datetime(2019, 7, 14, 12, 0, 0), False),
])
def test_spec_patterns(stem: str, expected: datetime, time_known: bool) -> None:
    r = parse_filename(stem)
    assert r is not None
    assert r.date == expected
    assert r.time_known is time_known


@pytest.mark.parametrize("stem", [
    "0612345678", "IMG_12345678", "DSC_123420240824", "SN202408241234567", "IMG_1234",
    "20241332", "2024-02-30", "photo", "1234567890123", "IMG_20240824_256199",
])
def test_false_positives(stem: str) -> None:
    r = parse_filename(stem)
    assert r is None or (stem == "IMG_20240824_256199" and not r.time_known)
