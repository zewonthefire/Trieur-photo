"""Read-only ExifTool driver: persistent ``-stay_open`` processes fed in batches.

Only options from a fixed read-only whitelist can be produced. Batches that time
out, crash ExifTool or return invalid JSON are split in two until the faulty file
is isolated; that file gets an error and the others are kept.
"""

from __future__ import annotations

import contextlib
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from trieur.core import paths
from trieur.core.events import ControlToken

TAGS: tuple[str, ...] = (
    "DateTimeOriginal", "CreateDate", "SubSecTimeOriginal", "OffsetTimeOriginal",
    "DateCreated", "TimeCreated", "DateTimeCreated", "CreationDate", "MediaCreateDate",
    "TrackCreateDate", "CreationTime", "FileType", "MIMEType", "Make", "Model",
    "ImageWidth", "ImageHeight", "Duration", "Error", "Warning",
)

READ_OPTIONS: tuple[str, ...] = (
    "-json", "-G1", "-a", "-s", "-charset", "filename=utf8", "-charset", "utf8",
    "-api", "largefilesupport=1", "-api", "WindowsLongPath=1", "-api", "IgnoreMinorErrors=1",
)

_FORBIDDEN_OPTIONS = frozenset({
    "-overwrite_original", "-overwrite_original_in_place", "-tagsfromfile", "-o", "-out",
    "-delete_original", "-delete_original!", "-restore_original", "-geotag", "-w", "-w!",
    "-w+", "-textout", "-tagout", "-srcfile", "-p", "-printformat", "-k", "-pause",
    "-config", "-stay_open", "-@", "-common_args", "-userparam", "-if", "-fileorder",
})
_WRITE_RE = re.compile(r"^-[^=<>]*[+\-^]?[<>]?=|^-[^=]*<")


class ExifToolError(Exception):
    pass


class ExifToolNotFound(ExifToolError):
    pass


class UnsafeCommand(ExifToolError):
    """Raised when a command that could write metadata is about to be built."""


class BatchFailed(ExifToolError):
    pass


def assert_read_only(args: Sequence[str], tags: Sequence[str] = TAGS) -> None:
    """Refuse any option outside the read-only whitelist."""
    allowed_tags = frozenset(tags) | frozenset(TAGS)
    allowed_values = {"filename=utf8", "utf8", "largefilesupport=1", "WindowsLongPath=1",
                      "IgnoreMinorErrors=1"}
    for a in args:
        if not a.startswith("-"):
            if "=" in a and a not in allowed_values:
                raise UnsafeCommand(a)
            continue
        low = a.casefold()
        if low in _FORBIDDEN_OPTIONS or _WRITE_RE.match(a):
            raise UnsafeCommand(a)
        if a in READ_OPTIONS:
            continue
        if a[1:] in allowed_tags:
            continue
        if a.startswith("-execute") and a[8:].isdigit():
            continue
        raise UnsafeCommand(a)


def build_read_args(files: Sequence[str], tags: Sequence[str] = TAGS) -> list[str]:
    """Arguments for one batch. Every file must be an absolute path.

    *tags* lets another module read a different set of tags (still read-only: each
    tag is a plain name, optionally with ``#`` for its numeric value).
    """
    for t in tags:
        if not re.fullmatch(r"[A-Za-z0-9]+#?", t):
            raise UnsafeCommand(t)
    args = list(READ_OPTIONS) + [f"-{t}" for t in tags]
    assert_read_only(args, tags)
    for f in files:
        if not os.path.isabs(f) or "\n" in f or "\r" in f:
            raise UnsafeCommand(f)
    return args + list(files)


def locate_exiftool() -> str:
    """Bundled copy first, then ``TRIEUR_EXIFTOOL``, then the PATH."""
    env = os.environ.get("TRIEUR_EXIFTOOL")
    if env and Path(env).is_file():
        return env
    exe = "exiftool.exe" if os.name == "nt" else "exiftool"
    roots: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        roots.append(Path(meipass) / "exiftool")
    roots.append(Path(sys.executable).parent / "exiftool")
    roots.append(Path(__file__).resolve().parents[3] / "resources" / "exiftool")
    for r in roots:
        cand = r / exe
        if cand.is_file():
            return str(cand)
    found = shutil.which("exiftool")
    if found:
        return found
    raise ExifToolNotFound("ExifTool est introuvable.")


def _popen_kwargs() -> dict[str, Any]:
    kw: dict[str, Any] = {}
    if os.name == "nt":
        kw["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    return kw


def exiftool_version(exe: str) -> str:
    out = subprocess.run([exe, "-ver"], capture_output=True, timeout=60, check=True,
                         **_popen_kwargs())
    return str(out.stdout.decode("utf-8", "replace").strip())


def _source_key(p: str) -> str:
    if os.name == "nt":
        p = p.replace("/", "\\")
    return paths.key(paths.to_display(p))


class ExifToolProcess:
    """One persistent ``exiftool -stay_open True -@ -`` process."""

    def __init__(self, exe: str):
        self.exe = exe
        self._proc: subprocess.Popen[bytes] | None = None
        self._out: queue.Queue[bytes] = queue.Queue()
        self._counter = 0
        self.executions = 0

    def start(self) -> None:
        self._proc = subprocess.Popen(
            [self.exe, "-stay_open", "True", "-@", "-"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            **_popen_kwargs())
        self._out = queue.Queue()
        stdout = self._proc.stdout
        assert stdout is not None
        threading.Thread(target=self._pump, args=(stdout, self._out), daemon=True).start()

    @staticmethod
    def _pump(stream: Any, q: queue.Queue[bytes]) -> None:
        while True:
            chunk = stream.read1(65536) if hasattr(stream, "read1") else stream.read(65536)
            if not chunk:
                q.put(b"")
                return
            q.put(chunk)

    @property
    def alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @property
    def pid(self) -> int | None:
        return self._proc.pid if self._proc else None

    def execute(self, args: Sequence[str], timeout: float) -> bytes:
        if not self.alive:
            self.start()
        assert self._proc is not None and self._proc.stdin is not None
        self._counter += 1
        n = self._counter
        payload = "\n".join([*args, f"-execute{n}", ""]).encode("utf-8")
        try:
            self._proc.stdin.write(payload)
            self._proc.stdin.flush()
        except OSError as exc:
            self.kill()
            raise BatchFailed(f"écriture vers ExifTool impossible : {exc}") from exc
        marker = f"{{ready{n}}}".encode()
        buf = bytearray()
        end = time.monotonic() + timeout
        while True:
            remaining = end - time.monotonic()
            if remaining <= 0:
                self.kill()
                raise BatchFailed("délai dépassé")
            try:
                chunk = self._out.get(timeout=min(remaining, 0.5))
            except queue.Empty:
                if not self.alive:
                    self.kill()
                    raise BatchFailed("ExifTool s'est arrêté") from None
                continue
            if chunk == b"":
                self.kill()
                raise BatchFailed("ExifTool s'est arrêté")
            buf.extend(chunk)
            idx = buf.find(marker)
            if idx >= 0:
                self.executions += 1
                return bytes(buf[:idx])

    def close(self) -> None:
        if self._proc is None:
            return
        if self.alive and self._proc.stdin is not None:
            try:
                self._proc.stdin.write(b"-stay_open\nFalse\n")
                self._proc.stdin.flush()
                self._proc.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                pass
        self.kill()

    def kill(self) -> None:
        p = self._proc
        if p is None:
            return
        if p.poll() is None:
            p.kill()
            with contextlib.suppress(subprocess.TimeoutExpired):
                p.wait(timeout=5)
        for s in (p.stdin, p.stdout):
            try:
                if s:
                    s.close()
            except OSError:
                pass
        self._proc = None


@dataclass(frozen=True, slots=True)
class MetaResult:
    path: str
    tags: dict[str, Any] | None
    error: str = ""


class ExifToolPool:
    """Pool of persistent processes; ``read`` streams results batch by batch."""

    def __init__(self, exe: str | None = None, workers: int = 2, batch_size: int = 200,
                 base_timeout: float = 30.0, per_file_timeout: float = 2.0,
                 tags: Sequence[str] = TAGS):
        self.exe = exe or locate_exiftool()
        self.tags = tuple(tags)
        self.workers = max(1, workers)
        self.batch_size = max(1, batch_size)
        self.base_timeout = base_timeout
        self.per_file_timeout = per_file_timeout
        self._idle: queue.Queue[ExifToolProcess] = queue.Queue()
        self._all: list[ExifToolProcess] = []
        self._lock = threading.Lock()
        self.calls = 0  # batches sent, for tests and statistics
        self._version: str | None = None

    @property
    def version(self) -> str:
        if self._version is None:
            self._version = exiftool_version(self.exe)
        return self._version

    def __enter__(self) -> ExifToolPool:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _acquire(self) -> ExifToolProcess:
        try:
            return self._idle.get_nowait()
        except queue.Empty:
            p = ExifToolProcess(self.exe)
            with self._lock:
                self._all.append(p)
            return p

    def close(self) -> None:
        with self._lock:
            procs = list(self._all)
            self._all.clear()
        for p in procs:
            p.close()
        self._idle = queue.Queue()

    def pids(self) -> list[int]:
        with self._lock:
            return [p.pid for p in self._all if p.pid is not None]

    def _run_batch(self, files: Sequence[str]) -> list[MetaResult]:
        proc = self._acquire()
        try:
            return self._run_with_bisect(proc, list(files))
        finally:
            self._idle.put(proc)

    def _run_with_bisect(self, proc: ExifToolProcess, files: list[str]) -> list[MetaResult]:
        try:
            return self._run_once(proc, files)
        except BatchFailed as exc:
            if len(files) == 1:
                return [MetaResult(files[0], None, f"ExifTool : {exc}")]
            mid = len(files) // 2
            return (self._run_with_bisect(proc, files[:mid])
                    + self._run_with_bisect(proc, files[mid:]))

    def _run_once(self, proc: ExifToolProcess, files: list[str]) -> list[MetaResult]:
        args = build_read_args(files, self.tags)
        with self._lock:
            self.calls += 1
        raw = proc.execute(args, self.base_timeout + self.per_file_timeout * len(files))
        text = raw.decode("utf-8", "replace").strip()
        data: list[dict[str, Any]] = []
        if text:
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError as exc:
                raise BatchFailed("sortie JSON invalide") from exc
            if not isinstance(parsed, list):
                raise BatchFailed("sortie JSON inattendue")
            data = [d for d in parsed if isinstance(d, dict)]
        by_key = {_source_key(str(d.get("SourceFile", ""))): d for d in data}
        out: list[MetaResult] = []
        for f in files:
            d = by_key.get(_source_key(f))
            if d is None:
                out.append(MetaResult(f, None, "ExifTool n'a pas pu lire le fichier"))
                continue
            d = {k: v for k, v in d.items() if k != "SourceFile"}
            err = d.get("ExifTool:Error") or ""
            out.append(MetaResult(f, d, str(err)))
        return out

    def _run_batch_when_running(self, files: Sequence[str], token: ControlToken,
                                ) -> list[MetaResult]:
        """Run a queued batch only once the operation is not paused (or cancelled)."""
        token.wait_while_paused()
        if token.cancelled:
            return []
        return self._run_batch(files)

    def read(self, files: Sequence[str], token: ControlToken | None = None,
             on_batch: Callable[[list[MetaResult]], None] | None = None,
             ) -> Iterator[MetaResult]:
        """Read metadata for *files*, in batches, using all workers."""
        token = token or ControlToken()
        batches = [files[i : i + self.batch_size] for i in range(0, len(files), self.batch_size)]
        if not batches:
            return
        with ThreadPoolExecutor(max_workers=self.workers,
                                thread_name_prefix="exiftool") as ex:
            pending: set[Future[list[MetaResult]]] = set()
            it = iter(batches)
            try:
                for b in it:
                    token.checkpoint()
                    pending.add(ex.submit(self._run_batch_when_running, b, token))
                    if len(pending) >= self.workers * 2:
                        done, pending = wait(pending, return_when=FIRST_COMPLETED)
                        for fut in done:
                            res = fut.result()
                            if on_batch:
                                on_batch(res)
                            yield from res
                while pending:
                    token.checkpoint()
                    done, pending = wait(pending, timeout=0.5, return_when=FIRST_COMPLETED)
                    for fut in done:
                        res = fut.result()
                        if on_batch:
                            on_batch(res)
                        yield from res
            finally:
                for fut in pending:
                    fut.cancel()
