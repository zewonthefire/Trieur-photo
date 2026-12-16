"""Fixtures of the Google Photos tests: isolated engine, fake devices, no network."""

from __future__ import annotations

import socket
from pathlib import Path

import pytest

from trieur.core.store import Store
from trieur.gphotos.config import AccountConfig, GPhotosConfig, LocalRoot
from trieur.gphotos.db import GPStore
from trieur.gphotos.devices import FakeResolver
from trieur.gphotos.models import DeviceInfo, DeviceKind, RootRole


@pytest.fixture(autouse=True)
def _no_external_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Any connection outside this machine fails the test (no test may reach Google)."""
    real = socket.socket.connect

    def guarded(self: socket.socket, address: object) -> object:
        host = address[0] if isinstance(address, tuple) else str(address)
        if isinstance(host, str) and host not in ("127.0.0.1", "localhost", "::1") and \
                not host.startswith("/"):
            raise AssertionError(f"accès réseau interdit pendant les tests : {host}")
        return real(self, address)  # type: ignore[arg-type]

    monkeypatch.setattr(socket.socket, "connect", guarded)


@pytest.fixture
def gp(tmp_path: Path) -> GPStore:
    store = Store(tmp_path / "state.db")
    g = GPStore(store)
    yield g
    store.close()


def disk(serial: str, kind: DeviceKind = DeviceKind.DISK) -> DeviceInfo:
    return DeviceInfo(f"disk:{serial}", kind, model=f"Model {serial}", verified=True,
                      volume_serial=serial)


@pytest.fixture
def resolver(tmp_path: Path) -> FakeResolver:
    return FakeResolver({str(tmp_path / "lib1"): disk("AAA"), str(tmp_path / "lib2"): disk("BBB"),
                         str(tmp_path / "lib1b"): disk("AAA")})


def make_cfg(tmp_path: Path, takeouts: list[str], email: str = "test@example.com",
             roots: tuple[str, ...] = ("lib1", "lib2"), **kw: object) -> GPhotosConfig:
    for r in roots:
        (tmp_path / r).mkdir(exist_ok=True)
    cfg = GPhotosConfig(local_roots=[LocalRoot(str(tmp_path / r), RootRole.PERMANENT)
                                     for r in roots],
                        accounts=[AccountConfig(email, takeout_sources=takeouts)])
    return cfg.copy(**kw) if kw else cfg


def evaluator(gp: GPStore, cfg: GPhotosConfig, tmp_path: Path, **kw: object):  # type: ignore[no-untyped-def]
    """Evaluator whose temporary folders are inside tmp_path (pytest itself runs in /tmp)."""
    from trieur.gphotos.eligibility import Evaluator

    temps = [str(tmp_path / "_tmp"), str(tmp_path / "_appdata")]
    temps += [s for a in cfg.accounts for s in a.takeout_sources]
    return Evaluator(gp, cfg, temp_dirs=temps, **kw)  # type: ignore[arg-type]
