"""Physical storage device behind a path, to tell independent backups apart.

Rules: two folders or partitions of one disk are one device; a volume spread over
several disks (RAID, Storage Spaces) is one device; two shares of one server are one
device (``net:\\\\server``). A virtual disk, an unresolved substituted drive or an
unreadable identity gives ``verified=False``: the backup requirement is then
"unverified", hence not satisfied under the recommended policy.

Windows identity comes from standard system calls through ctypes
(GetVolumePathNameW, IOCTL_VOLUME_GET_VOLUME_DISK_EXTENTS, IOCTL_STORAGE_QUERY_PROPERTY).
Tests use :class:`FakeResolver`.
"""

from __future__ import annotations

import ntpath
import os
from collections.abc import Callable
from typing import ClassVar, Protocol

from trieur.core import paths
from trieur.gphotos.models import DeviceInfo, DeviceKind

UNKNOWN = DeviceInfo("", DeviceKind.UNKNOWN, verified=False, detail="identité inconnue")


class DeviceResolver(Protocol):
    def resolve(self, path: str) -> DeviceInfo: ...


def share_server(path: str) -> str | None:
    """``\\\\srv\\share\\x`` -> ``srv`` (case-folded), else None."""
    p = paths.to_display(path).replace("/", "\\")
    if p.startswith("\\\\") and not p.startswith("\\\\?\\") and not p.startswith("\\\\.\\"):
        parts = [x for x in p[2:].split("\\") if x]
        if parts:
            return parts[0].casefold()
    return None


def network_device(server: str, share_detail: str = "") -> DeviceInfo:
    return DeviceInfo(f"net:\\\\{server}", DeviceKind.NETWORK, verified=True,
                      detail=share_detail or f"partage réseau \\\\{server}")


class FakeResolver:
    """Maps path prefixes to devices (longest prefix wins). For tests and simulations."""

    def __init__(self, mapping: dict[str, DeviceInfo] | None = None):
        self.mapping = dict(mapping or {})

    def add(self, prefix: str, info: DeviceInfo) -> None:
        self.mapping[prefix] = info

    def resolve(self, path: str) -> DeviceInfo:
        server = share_server(path)
        if server is not None:
            return network_device(server)
        best: tuple[int, DeviceInfo] | None = None
        for prefix, info in self.mapping.items():
            if paths.is_within(path, prefix) and (best is None or len(prefix) > best[0]):
                best = (len(prefix), info)
        return best[1] if best else UNKNOWN


class CachedResolver:
    """Caches results per volume root to avoid repeated system calls."""

    def __init__(self, inner: DeviceResolver, root_of: Callable[[str], str] | None = None):
        self.inner = inner
        self.root_of = root_of or _volume_root
        self._cache: dict[str, DeviceInfo] = {}

    def resolve(self, path: str) -> DeviceInfo:
        root = self.root_of(path)
        hit = self._cache.get(root)
        if hit is None:
            hit = self.inner.resolve(path)
            self._cache[root] = hit
        return hit

    def clear(self) -> None:
        self._cache.clear()


def _volume_root(path: str) -> str:
    if os.name == "nt":
        drive, _ = ntpath.splitdrive(paths.to_display(path))
        return drive.casefold() or path
    try:
        return str(os.stat(path).st_dev)
    except OSError:
        return path


def default_resolver() -> DeviceResolver:
    if os.name == "nt":
        return CachedResolver(WindowsResolver())
    return CachedResolver(PosixResolver())


# ---------------------------------------------------------------------- Linux / macOS
class PosixResolver:
    """Best effort for development machines: /proc/mounts and /sys/dev/block."""

    NETWORK_FS = frozenset({"nfs", "nfs4", "cifs", "smb3", "smbfs", "sshfs", "fuse.sshfs",
                            "9p", "afs"})

    def resolve(self, path: str) -> DeviceInfo:
        server = share_server(path)
        if server is not None:
            return network_device(server)
        try:
            st = os.stat(path)
        except OSError:
            return UNKNOWN
        mount = self._mount_of(path)
        if mount is not None and mount[1] in self.NETWORK_FS:
            src = mount[0]
            host = src.split(":", 1)[0] if ":" in src else src.lstrip("/").split("/", 1)[0]
            return network_device(host.casefold(), src)
        major, minor = os.major(st.st_dev), os.minor(st.st_dev)
        sys_dir = f"/sys/dev/block/{major}:{minor}"
        try:
            real = os.path.realpath(sys_dir)
        except OSError:
            return UNKNOWN
        if not os.path.exists(real):
            return DeviceInfo("", DeviceKind.UNKNOWN, verified=False,
                              detail=f"périphérique {major}:{minor} sans identité")
        disk = real
        if os.path.exists(os.path.join(real, "partition")):
            disk = os.path.dirname(real)
        name = os.path.basename(disk)
        if name.startswith(("loop", "dm-", "md", "zram", "nbd")):
            return DeviceInfo(f"virt:{name}", DeviceKind.UNKNOWN, verified=False,
                              detail=f"volume virtuel {name}")
        serial = ""
        for f in ("device/serial", "device/wwid", "wwid", "serial"):
            try:
                with open(os.path.join(disk, f), encoding="ascii", errors="replace") as fh:
                    serial = fh.read().strip()
            except OSError:
                continue
            if serial:
                break
        model = ""
        try:
            with open(os.path.join(disk, "device/model"), encoding="ascii",
                      errors="replace") as fh:
                model = fh.read().strip()
        except OSError:
            pass
        kind = DeviceKind.USB if "/usb" in disk else DeviceKind.DISK
        if not serial:
            return DeviceInfo(f"blk:{name}", kind, model=model, verified=False,
                              detail="numéro de série illisible")
        return DeviceInfo(f"disk:{serial}", kind, model=model, verified=True)

    @staticmethod
    def _mount_of(path: str) -> tuple[str, str] | None:
        try:
            with open("/proc/mounts", encoding="utf-8", errors="replace") as fh:
                mounts = [line.split()[:3] for line in fh if line.strip()]
        except OSError:
            return None
        real = os.path.realpath(path)
        best: tuple[int, tuple[str, str]] | None = None
        for src, mnt, fstype in mounts:
            inside = real == mnt or real.startswith(mnt.rstrip("/") + "/")
            if inside and (best is None or len(mnt) > best[0]):
                best = (len(mnt), (src, fstype))
        return best[1] if best else None


# ---------------------------------------------------------------------- Windows
class WindowsResolver:
    """Volume -> disk extents -> physical disk descriptor (serial, product, bus)."""

    BUS_USB = 7
    BUS_VIRTUAL = 14
    BUS_FILE_BACKED = 15
    BUS_SPACES = 16
    BUS_NAMES: ClassVar[dict[int, str]] = {
                 1: "SCSI", 2: "ATAPI", 3: "ATA", 4: "1394", 5: "SSA", 6: "Fibre",
                 7: "USB", 8: "RAID", 9: "iSCSI", 10: "SAS", 11: "SATA", 12: "SD", 13: "MMC",
                 14: "Virtual", 15: "FileBackedVirtual", 16: "Spaces", 17: "NVMe", 18: "SCM",
                 19: "UFS"}

    def resolve(self, path: str) -> DeviceInfo:  # pragma: no cover - Windows only
        try:
            return self._resolve(paths.to_display(paths.normalize(path)), depth=0)
        except Exception as exc:  # noqa: BLE001 - any failure means "unverified"
            return DeviceInfo("", DeviceKind.UNKNOWN, verified=False, detail=f"erreur : {exc}")

    def _resolve(self, path: str, depth: int) -> DeviceInfo:  # pragma: no cover
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        server = share_server(path)
        if server is not None:
            return network_device(server)
        drive = ntpath.splitdrive(path)[0]
        if len(drive) == 2 and drive[1] == ":":
            dtype = k32.GetDriveTypeW(drive + "\\")
            if dtype == 4:  # DRIVE_REMOTE: mapped network drive
                mpr = ctypes.WinDLL("mpr")  # type: ignore[attr-defined]
                buf = ctypes.create_unicode_buffer(1024)
                size = wintypes.DWORD(1024)
                if mpr.WNetGetConnectionW(drive, buf, ctypes.byref(size)) == 0:
                    srv = share_server(buf.value)
                    if srv:
                        return network_device(srv, buf.value)
                return DeviceInfo("", DeviceKind.NETWORK, verified=False,
                                  detail="lecteur réseau non résolu")
            target = ctypes.create_unicode_buffer(1024)
            if k32.QueryDosDeviceW(drive, target, 1024):
                t = target.value
                if t.startswith("\\??\\") and depth < 3:  # SUBST drive
                    rest = path[2:]
                    return self._resolve(t[4:].rstrip("\\") + rest, depth + 1)
        vol = ctypes.create_unicode_buffer(1024)
        if not k32.GetVolumePathNameW(path, vol, 1024):
            return DeviceInfo("", DeviceKind.UNKNOWN, verified=False,
                              detail="volume introuvable")
        mount = vol.value
        serial = wintypes.DWORD(0)
        k32.GetVolumeInformationW(mount, None, 0, ctypes.byref(serial), None, None, None, 0)
        vol_serial = f"{serial.value:08X}"
        guid = ctypes.create_unicode_buffer(1024)
        if not k32.GetVolumeNameForVolumeMountPointW(mount, guid, 1024):
            return DeviceInfo("", DeviceKind.UNKNOWN, volume_serial=vol_serial, verified=False,
                              detail="volume sans identifiant")
        disks = self._disk_numbers(guid.value.rstrip("\\"))
        if not disks:
            return DeviceInfo("", DeviceKind.UNKNOWN, volume_serial=vol_serial, verified=False,
                              detail="disque physique introuvable")
        descs = [self._descriptor(n) for n in sorted(disks)]
        if any(d is None for d in descs):
            return DeviceInfo("", DeviceKind.UNKNOWN, volume_serial=vol_serial, verified=False,
                              detail="descripteur de disque illisible")
        serials, models, buses = [], [], []
        for d in descs:
            assert d is not None
            s, m, b = d
            if b in (self.BUS_VIRTUAL, self.BUS_FILE_BACKED):
                return DeviceInfo(f"virt:{vol_serial}", DeviceKind.UNKNOWN, model=m,
                                  bus=self.BUS_NAMES.get(b, str(b)), volume_serial=vol_serial,
                                  verified=False, detail="disque virtuel")
            if not s:
                return DeviceInfo("", DeviceKind.UNKNOWN, model=m,
                                  bus=self.BUS_NAMES.get(b, str(b)), volume_serial=vol_serial,
                                  verified=False, detail="numéro de série absent")
            serials.append(s)
            models.append(m)
            buses.append(b)
        kind = DeviceKind.USB if self.BUS_USB in buses else DeviceKind.DISK
        return DeviceInfo("disk:" + "+".join(serials), kind, model=" + ".join(models),
                          bus="+".join(self.BUS_NAMES.get(b, str(b)) for b in buses),
                          volume_serial=vol_serial, verified=True,
                          detail="volume réparti sur plusieurs disques" if len(serials) > 1
                          else "")

    @staticmethod
    def _open(name: str) -> int:  # pragma: no cover
        import ctypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        k32.CreateFileW.restype = ctypes.c_void_p
        h = k32.CreateFileW(name, 0, 3, None, 3, 0, None)  # no access, share R/W, OPEN_EXISTING
        return int(h) if h not in (None, ctypes.c_void_p(-1).value) else 0

    def _disk_numbers(self, volume: str) -> list[int]:  # pragma: no cover
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        h = self._open(volume)
        if not h:
            return []
        try:
            buf = ctypes.create_string_buffer(8 + 24 * 32)
            ret = wintypes.DWORD(0)
            ok = k32.DeviceIoControl(ctypes.c_void_p(h), 0x00560000, None, 0, buf, len(buf),
                                     ctypes.byref(ret), None)
            if not ok:
                return []
            count = int.from_bytes(buf.raw[0:4], "little")
            out = []
            for i in range(min(count, 32)):
                off = 8 + 24 * i
                out.append(int.from_bytes(buf.raw[off : off + 4], "little"))
            return out
        finally:
            k32.CloseHandle(ctypes.c_void_p(h))

    def _descriptor(self, disk: int) -> tuple[str, str, int] | None:  # pragma: no cover
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        h = self._open(f"\\\\.\\PhysicalDrive{disk}")
        if not h:
            return None
        try:
            query = (ctypes.c_uint32 * 3)(0, 0, 0)  # StorageDeviceProperty, standard query
            buf = ctypes.create_string_buffer(4096)
            ret = wintypes.DWORD(0)
            ok = k32.DeviceIoControl(ctypes.c_void_p(h), 0x002D1400, query, 12, buf, len(buf),
                                     ctypes.byref(ret), None)
            if not ok:
                return None
            raw = buf.raw

            def text_at(offset_pos: int) -> str:
                off = int.from_bytes(raw[offset_pos : offset_pos + 4], "little")
                if off == 0 or off >= len(raw):
                    return ""
                end = raw.find(b"\x00", off)
                return raw[off:end].decode("ascii", "replace").strip()

            # STORAGE_DEVICE_DESCRIPTOR: ProductIdOffset @12, SerialNumberOffset @20,
            # BusType @24
            product = text_at(12)
            serial = text_at(20)
            bus = int.from_bytes(raw[24:28], "little")
            return serial, product, bus
        finally:
            k32.CloseHandle(ctypes.c_void_p(h))


def independent_count(devices: list[DeviceInfo], attested: set[str]) -> tuple[int, bool]:
    """Number of distinct physical devices among *devices*, and whether it is verified.

    A network share counts as independent from local disks only if the user attested
    that it is not hosted on this computer. Unverified devices are not counted.
    """
    ids: set[str] = set()
    all_verified = True
    has_local = any(d.kind in (DeviceKind.DISK, DeviceKind.USB) and d.verified for d in devices)
    for d in devices:
        if not d.verified or not d.device_id:
            all_verified = False
            continue
        if d.kind == DeviceKind.NETWORK and has_local and d.device_id not in attested:
            all_verified = False
            continue
        ids.add(d.device_id)
    return len(ids), all_verified
