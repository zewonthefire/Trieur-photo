"""Control token and throughput meter."""

from __future__ import annotations

import threading
import time

import pytest

from trieur.core.events import Cancelled, ControlToken, Phase, Progress, ProgressEvent, RateMeter


def test_token_pause_resume_cancel() -> None:
    t = ControlToken()
    t.checkpoint()
    t.pause()
    assert t.paused
    released = threading.Event()

    def worker() -> None:
        t.checkpoint()
        released.set()

    th = threading.Thread(target=worker)
    th.start()
    time.sleep(0.3)
    assert not released.is_set()
    t.resume()
    th.join(2)
    assert released.is_set()
    t.cancel()
    with pytest.raises(Cancelled):
        t.checkpoint()


def test_rate_meter_and_eta() -> None:
    now = [0.0]
    m = RateMeter(window_s=30, clock=lambda: now[0])
    m.add(0, 0)
    now[0] = 10
    m.add(100, 1000)
    assert m.rates() == (10.0, 100.0)
    assert m.eta(100, 200) == 10.0
    assert m.eta(100, 200, 1000, 3000) == 20.0


def test_progress_throttled() -> None:
    events: list[ProgressEvent] = []
    now = [0.0]
    p = Progress(events.append, Phase.SCAN, total=1000, clock=lambda: now[0])  # type: ignore[arg-type]
    for _ in range(999):
        p.advance()
    assert len(events) == 1
    now[0] = 1.0
    p.advance()
    assert len(events) == 2 and events[-1].done == 1000
