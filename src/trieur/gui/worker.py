"""Run engine operations in a QThread and relay engine events as Qt signals."""

from __future__ import annotations

import time
import traceback
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QThread, Signal, Slot

from trieur.core.events import (
    Cancelled,
    ControlToken,
    Event,
    ItemEvent,
    LogEvent,
    PhaseEvent,
    ProgressEvent,
)

TaskFn = Callable[[ControlToken, Callable[[Event], None]], Any]


class Task(QObject):
    """Wraps ``fn(token, sink)``; signals are delivered to the GUI thread (queued)."""

    progress = Signal(object)
    phase = Signal(object)
    log = Signal(object)
    item = Signal(object)
    counters = Signal(dict)
    succeeded = Signal(object)
    failed = Signal(str)
    cancelled = Signal()
    done = Signal()

    def __init__(self, fn: TaskFn, name: str = ""):
        super().__init__()
        self.fn = fn
        self.name = name
        self.token = ControlToken()
        self._counts: dict[str, int] = {}
        self._last_counts = 0.0
        self.thread_ident: int | None = None

    def sink(self, e: Event) -> None:
        if isinstance(e, ProgressEvent):
            self.progress.emit(e)
        elif isinstance(e, PhaseEvent):
            self.phase.emit(e)
        elif isinstance(e, LogEvent):
            self.log.emit(e)
        elif isinstance(e, ItemEvent):
            self._counts[e.status] = self._counts.get(e.status, 0) + 1
            if e.status != "done":
                self.item.emit(e)
            now = time.monotonic()
            if now - self._last_counts > 0.1:
                self._last_counts = now
                self.counters.emit(dict(self._counts))

    @Slot()
    def run(self) -> None:
        import threading

        self.thread_ident = threading.get_ident()
        try:
            result = self.fn(self.token, self.sink)
            self.counters.emit(dict(self._counts))
            self.succeeded.emit(result)
        except Cancelled:
            self.cancelled.emit()
        except Exception as exc:  # noqa: BLE001 - shown to the user, never swallowed
            detail = "".join(traceback.format_exception_only(type(exc), exc)).strip()
            self.failed.emit(detail)
            traceback.print_exc()
        finally:
            self.done.emit()


class TaskRunner(QObject):
    """Owns the thread of the current task (one engine operation at a time)."""

    busy_changed = Signal(bool)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self.task: Task | None = None
        self._thread: QThread | None = None

    @property
    def busy(self) -> bool:
        return self.task is not None

    def start(self, task: Task) -> Task:
        if self.task is not None:
            raise RuntimeError("Une opération est déjà en cours")
        thread = QThread()
        thread.setObjectName(task.name or "engine")
        task.moveToThread(thread)
        thread.started.connect(task.run)
        task.done.connect(thread.quit)
        thread.finished.connect(self._cleanup)
        self.task, self._thread = task, thread
        self.busy_changed.emit(True)
        thread.start()
        return task

    def _cleanup(self) -> None:
        if self._thread is not None:
            self._thread.wait()
        self.task = None
        self._thread = None
        self.busy_changed.emit(False)

    def pause(self) -> None:
        if self.task:
            self.task.token.pause()

    def resume(self) -> None:
        if self.task:
            self.task.token.resume()

    def cancel(self) -> None:
        if self.task:
            self.task.token.cancel()

    def wait(self, ms: int = 60000) -> bool:
        if self._thread is None:
            return True
        return bool(self._thread.wait(ms))
