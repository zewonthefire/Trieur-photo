"""Engine events and the control token used for pause, resume and cancellation.

The engine never talks to the GUI directly: it calls an ``EventSink`` callback with
the dataclasses below. The GUI relays them as Qt signals from its worker thread.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum


class Phase(StrEnum):
    SCAN = "scan"
    METADATA = "metadata"
    DATES = "dates"
    HASH = "hash"
    PLAN = "plan"
    EXECUTE = "execute"
    UNDO = "undo"
    REPORT = "report"
    DONE = "done"


@dataclass(frozen=True, slots=True)
class ProgressEvent:
    phase: Phase
    done: int
    total: int
    bytes_done: int = 0
    bytes_total: int = 0
    current: str = ""
    files_per_s: float = 0.0
    bytes_per_s: float = 0.0
    eta_s: float | None = None


@dataclass(frozen=True, slots=True)
class PhaseEvent:
    phase: Phase
    message: str = ""


@dataclass(frozen=True, slots=True)
class LogEvent:
    level: str
    message: str
    path: str = ""


@dataclass(frozen=True, slots=True)
class ItemEvent:
    """Outcome of one file during an execution."""

    item_id: int
    path: str
    status: str
    message: str = ""


Event = ProgressEvent | PhaseEvent | LogEvent | ItemEvent
EventSink = Callable[[Event], None]


def null_sink(_event: Event) -> None:
    """Default sink that drops every event."""


class Cancelled(Exception):
    """Raised by :meth:`ControlToken.checkpoint` once cancellation is requested."""


@dataclass
class ControlToken:
    """Cooperative pause / cancel flag shared between the GUI and an engine call."""

    _cancel: threading.Event = field(default_factory=threading.Event)
    _running: threading.Event = field(default_factory=threading.Event)

    def __post_init__(self) -> None:
        self._running.set()

    def pause(self) -> None:
        self._running.clear()

    def resume(self) -> None:
        self._running.set()

    def cancel(self) -> None:
        self._cancel.set()
        self._running.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    @property
    def paused(self) -> bool:
        return not self._running.is_set()

    def wait_while_paused(self) -> None:
        """Block while paused (returns at once on cancellation, without raising).

        For worker threads and long copies: they stop where they are, and the caller's
        next :meth:`checkpoint` handles a cancellation.
        """
        while not self._running.wait(0.2):
            if self._cancel.is_set():
                return

    def checkpoint(self) -> None:
        """Block while paused; raise :class:`Cancelled` if cancellation was requested."""
        while not self._running.wait(0.2):
            if self._cancel.is_set():
                break
        if self._cancel.is_set():
            raise Cancelled


class RateMeter:
    """Sliding-window throughput (files/s, bytes/s) and remaining-time estimate."""

    def __init__(self, window_s: float = 30.0, clock: Callable[[], float] = time.monotonic):
        self._window = window_s
        self._clock = clock
        self._samples: deque[tuple[float, int, int]] = deque()

    def add(self, done: int, bytes_done: int) -> None:
        now = self._clock()
        self._samples.append((now, done, bytes_done))
        while len(self._samples) > 2 and now - self._samples[0][0] > self._window:
            self._samples.popleft()

    def rates(self) -> tuple[float, float]:
        if len(self._samples) < 2:
            return 0.0, 0.0
        t0, d0, b0 = self._samples[0]
        t1, d1, b1 = self._samples[-1]
        dt = t1 - t0
        if dt <= 0:
            return 0.0, 0.0
        return (d1 - d0) / dt, (b1 - b0) / dt

    def eta(self, done: int, total: int, bytes_done: int = 0, bytes_total: int = 0) -> float | None:
        fps, bps = self.rates()
        if bytes_total > 0 and bps > 0:
            return max(0.0, (bytes_total - bytes_done) / bps)
        if total > 0 and fps > 0:
            return max(0.0, (total - done) / fps)
        return None


class Progress:
    """Helper that throttles progress events to ``max_hz`` per second."""

    def __init__(self, sink: EventSink, phase: Phase, total: int = 0, bytes_total: int = 0,
                 max_hz: float = 10.0, clock: Callable[[], float] = time.monotonic):
        self.sink = sink
        self.phase = phase
        self.total = total
        self.bytes_total = bytes_total
        self.done = 0
        self.bytes_done = 0
        self._meter = RateMeter(clock=clock)
        self._clock = clock
        self._min_dt = 1.0 / max_hz
        self._last = -1e9

    def advance(self, n: int = 1, nbytes: int = 0, current: str = "", force: bool = False) -> None:
        self.done += n
        self.bytes_done += nbytes
        now = self._clock()
        if force or now - self._last >= self._min_dt or self.done >= self.total > 0:
            self._last = now
            self._meter.add(self.done, self.bytes_done)
            fps, bps = self._meter.rates()
            self.sink(ProgressEvent(
                phase=self.phase, done=self.done, total=self.total,
                bytes_done=self.bytes_done, bytes_total=self.bytes_total, current=current,
                files_per_s=fps, bytes_per_s=bps,
                eta_s=self._meter.eta(self.done, self.total, self.bytes_done, self.bytes_total),
            ))
