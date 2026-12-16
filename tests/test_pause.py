"""Pause really stops the work: worker threads and long copies wait, then finish on resume."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

from trieur.core import hashing
from trieur.core.api import Engine
from trieur.core.config import Config
from trieur.core.events import ControlToken, Phase, ProgressEvent
from trieur.core.models import Mode


def _same_size_files(root: Path, n: int) -> None:
    root.mkdir(parents=True)
    for i in range(n):  # same size, different content: every file needs hashing
        (root / f"IMG_20200101_1000{i % 60:02d}_{i:04d}.jpg").write_bytes(f"{i:06d}".encode() * 50)


def _run_in_thread(fn: Any) -> tuple[threading.Thread, dict[str, Any]]:
    out: dict[str, Any] = {}

    def target() -> None:
        try:
            out["result"] = fn()
        except BaseException as exc:
            out["error"] = exc

    t = threading.Thread(target=target, daemon=True)
    t.start()
    return t, out


def test_pause_stops_hash_workers(tmp_path: Path, monkeypatch: Any) -> None:
    from trieur.core import duplicates

    real = duplicates.partial_hash

    def slow_partial(path: str, size: int) -> str:
        time.sleep(0.01)  # a slow disk: the queue cannot drain in the pause window
        return real(path, size)

    monkeypatch.setattr(duplicates, "partial_hash", slow_partial)
    _same_size_files(tmp_path / "src", 400)
    eng = Engine(tmp_path / "state", pool_factory=lambda cfg: None)
    cfg = Config(sources=[str(tmp_path / "src")], destination=str(tmp_path / "dst"),
                 hash_workers=4)
    token = ControlToken()
    paused_at = threading.Event()

    def sink(e: object) -> None:
        if isinstance(e, ProgressEvent) and e.phase == Phase.HASH and not paused_at.is_set():
            token.pause()
            paused_at.set()

    try:
        t, out = _run_in_thread(lambda: eng.preview(cfg, token, sink))
        assert paused_at.wait(30)
        time.sleep(0.3)  # files already being hashed finish
        before = hashing.COUNTER.partial
        time.sleep(1.0)
        assert hashing.COUNTER.partial == before, "hashing went on while paused"
        assert t.is_alive()
        token.resume()
        t.join(60)
        assert "error" not in out, out.get("error")
        _, stats = out["result"]
        assert stats.total_files == 400
    finally:
        eng.close()


def test_pause_holds_a_copy_in_progress(tmp_path: Path, monkeypatch: Any) -> None:
    from trieur.core import fsops

    monkeypatch.setattr(fsops, "same_volume", lambda a, b: False)
    monkeypatch.setattr(fsops, "CHUNK", 1024)
    src = tmp_path / "src"
    src.mkdir()
    (src / "IMG_20200101_100000.jpg").write_bytes(b"x" * 64 * 1024)
    eng = Engine(tmp_path / "state", pool_factory=lambda cfg: None)
    cfg = Config(sources=[str(src)], destination=str(tmp_path / "dst"),
                 free_space_margin_bytes=0)
    try:
        run, _ = eng.preview(cfg)
        token = ControlToken()
        blocks = {"n": 0}

        def hook(point: str, path: str) -> None:
            if point == "write_block":
                blocks["n"] += 1
                if blocks["n"] == 5:
                    token.pause()

        fsops.set_fault_hook(hook)
        try:
            t, out = _run_in_thread(lambda: eng.execute(run, cfg, Mode.COPY, token))
            time.sleep(1.0)
            assert blocks["n"] <= 6, "the copy went on while paused"
            assert t.is_alive()
            token.resume()
            t.join(60)
        finally:
            fsops.set_fault_hook(None)
        assert "error" not in out, out.get("error")
        assert (tmp_path / "dst" / "2020" / "01" / "IMG_20200101_100000.jpg").stat().st_size \
            == 64 * 1024
    finally:
        eng.close()
