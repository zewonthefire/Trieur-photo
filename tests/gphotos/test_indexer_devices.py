"""Local index (G2) and physical device identity (G8)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from tests.gphotos import synth
from tests.gphotos.conftest import disk, make_cfg
from trieur.gphotos.devices import FakeResolver, PosixResolver, independent_count, share_server
from trieur.gphotos.indexer import index_libraries
from trieur.gphotos.models import DeviceInfo, DeviceKind


def test_second_pass_reads_nothing_and_detects_changes(gp, tmp_path: Path, resolver) -> None:
    cfg = make_cfg(tmp_path, [])
    for i in range(5):
        (tmp_path / "lib1" / f"{i}.jpg").write_bytes(synth.jpeg_bytes(i))
    (tmp_path / "lib1" / "notes.txt").write_text("x")
    r1 = index_libraries(gp, cfg, resolver)
    assert r1.new == 5
    gp.conn.execute("UPDATE gp_local_file SET sha256='cached'")
    gp.conn.commit()
    r2 = index_libraries(gp, cfg, resolver)
    assert (r2.new, r2.changed, r2.unchanged) == (0, 0, 5)
    assert gp.scalar("SELECT COUNT(*) FROM gp_local_file WHERE sha256='cached'") == 5
    p = tmp_path / "lib1" / "0.jpg"
    p.write_bytes(synth.jpeg_bytes(99))
    os.utime(p, ns=(1, 1_000_000_000))
    (tmp_path / "lib1" / "1.jpg").unlink()
    r3 = index_libraries(gp, cfg, resolver)
    assert r3.changed == 1 and r3.missing == 1
    assert gp.scalar("SELECT sha256 FROM gp_local_file WHERE name='0.jpg'") == ""
    assert gp.scalar("SELECT state FROM gp_local_file WHERE name='1.jpg'") == "missing"


def test_exclusions_and_extension_filters(gp, tmp_path: Path, resolver) -> None:
    cfg = make_cfg(tmp_path, [], excluded_dirs=[str(tmp_path / "lib1" / "skip")],
                   excluded_extensions=["png"])
    (tmp_path / "lib1" / "skip").mkdir()
    (tmp_path / "lib1" / "skip" / "a.jpg").write_bytes(b"x")
    (tmp_path / "lib1" / "b.png").write_bytes(b"x")
    (tmp_path / "lib1" / "c.jpg").write_bytes(b"x")
    index_libraries(gp, cfg, resolver)
    assert [r[0] for r in gp.all("SELECT name FROM gp_local_file")] == ["c.jpg"]


def test_disconnected_drive_keeps_index(gp, tmp_path: Path, resolver) -> None:
    cfg = make_cfg(tmp_path, [])
    (tmp_path / "lib2" / "a.jpg").write_bytes(b"x")
    index_libraries(gp, cfg, resolver)
    r = index_libraries(gp, cfg, resolver, is_accessible=lambda p: not p.endswith("lib2"))
    assert r.disconnected == [str(tmp_path / "lib2")]
    assert gp.scalar("SELECT state FROM gp_local_file WHERE name='a.jpg'") == "ok"
    assert gp.scalar("SELECT state FROM gp_library_root WHERE path LIKE '%lib2'") == \
        "disconnected"


def test_volume_serial_change_rechecks_root(gp, tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path, [], roots=("lib1",))
    (tmp_path / "lib1" / "a.jpg").write_bytes(b"x")
    res = FakeResolver({str(tmp_path / "lib1"): disk("AAA")})
    index_libraries(gp, cfg, res)
    gp.conn.execute("UPDATE gp_local_file SET sha256='abc'")
    gp.conn.commit()
    res.add(str(tmp_path / "lib1"), disk("ZZZ"))
    r = index_libraries(gp, cfg, res)
    assert r.rechecked_roots and gp.scalar("SELECT sha256 FROM gp_local_file") == ""


def test_independence_rules() -> None:
    a1, a2, b = disk("A"), disk("A"), disk("B")
    assert independent_count([a1, a2], set()) == (1, True)  # two partitions, one disk
    assert independent_count([a1, b], set()) == (2, True)
    net = DeviceInfo("net:\\\\nas", DeviceKind.NETWORK, verified=True)
    assert independent_count([a1, net], set()) == (1, False)  # not attested
    assert independent_count([a1, net], {"net:\\\\nas"}) == (2, True)
    unknown = DeviceInfo("", DeviceKind.UNKNOWN, verified=False)
    assert independent_count([a1, unknown], set()) == (1, False)
    raid = DeviceInfo("disk:S1+S2", DeviceKind.DISK, verified=True)
    assert independent_count([raid], set()) == (1, True)


def test_shares_of_one_server_are_one_device() -> None:
    r = FakeResolver()
    a = r.resolve("\\\\NAS\\photos\\2020")
    b = r.resolve("\\\\nas\\backup\\x")
    assert a.device_id == b.device_id == "net:\\\\nas"
    assert share_server("C:\\x") is None


@pytest.mark.skipif(os.name == "nt", reason="POSIX resolver")
def test_posix_resolver_never_raises(tmp_path: Path) -> None:
    info = PosixResolver().resolve(str(tmp_path))
    assert isinstance(info, DeviceInfo)
    assert PosixResolver().resolve(str(tmp_path / "missing")).verified is False
