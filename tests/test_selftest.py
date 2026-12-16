"""The executable's --self-test runs end to end."""

from __future__ import annotations

from tests.conftest import needs_exiftool
from trieur.selftest import run_self_test


@needs_exiftool
def test_self_test_passes() -> None:
    assert run_self_test(verbose=False) == 0
