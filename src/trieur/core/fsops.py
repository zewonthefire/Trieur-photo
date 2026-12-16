"""The only module allowed to create, rename or delete user files.

Rules enforced here:

* a file is never overwritten: every final rename fails if the target exists;
* a copy is written to ``<name>.trieur-part``, flushed, re-read and compared by
  SHA-256 before it receives its final name;
* a source file is deleted by exactly one function, which demands a verification
  proof and re-checks the journal first;
* in test mode (``TRIEUR_TEST_MODE=1``) any write outside the system temporary
  directory is refused, and fault-injection points become active.
"""

from __future__ import annotations

import contextlib
import ctypes
import errno
import hashlib
import os
import shutil
import stat
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass

from trieur.core import paths
from trieur.core.config import PART_SUFFIX

CHUNK = 1 << 20


class SafetyError(Exception):
    """An operation was refused because it could lose or overwrite data."""


class VerificationError(SafetyError):
    """The copy does not match the source."""


class DestinationExists(SafetyError):
    """The final destination already exists; nothing was overwritten."""


# ---------------------------------------------------------------- test mode & faults
FaultHook = Callable[[str, str], None]
_fault_hook: FaultHook | None = None
_crash_counts: dict[str, int] = {}


def test_mode() -> bool:
    return os.environ.get("TRIEUR_TEST_MODE") == "1"


def set_fault_hook(hook: FaultHook | None) -> None:
    """Install a callback ``hook(point, path)``; only honoured in test mode."""
    global _fault_hook
    if hook is not None and not test_mode():
        raise SafetyError("Fault injection is only available in test mode")
    _fault_hook = hook


def fault(point: str, path: str = "") -> None:
    """Fault-injection / crash point. A no-op outside test mode."""
    if not test_mode():
        return
    crash = os.environ.get("TRIEUR_CRASH_AT", "")
    if crash:
        name, _, nth = crash.partition(":")
        if name == point:
            _crash_counts[point] = _crash_counts.get(point, 0) + 1
            if _crash_counts[point] >= int(nth or 1):
                os._exit(137)
    if _fault_hook is not None:
        _fault_hook(point, path)


def _guard(path: str) -> None:
    if not test_mode():
        return
    tmp = os.path.realpath(tempfile.gettempdir())
    real = os.path.realpath(paths.to_display(path))
    if not paths.is_within(real, tmp):
        raise SafetyError(f"TRIEUR_TEST_MODE: écriture refusée hors du dossier temporaire : {path}")


# ---------------------------------------------------------------- helpers
def sha256_of(path: str) -> str:
    h = hashlib.sha256()
    with open(paths.fs(path), "rb") as f:
        while True:
            b = f.read(CHUNK)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def exists(path: str) -> bool:
    return os.path.lexists(paths.fs(path))


def same_volume(a: str, b: str) -> bool:
    """True when both paths (or their nearest existing parents) are on one volume."""
    try:
        return os.stat(paths.fs(_existing_parent(a))).st_dev == os.stat(
            paths.fs(_existing_parent(b))).st_dev
    except OSError:
        return False


def _existing_parent(path: str) -> str:
    p = path
    while p and not os.path.exists(paths.fs(p)):
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    return p


def free_space(path: str) -> int:
    return shutil.disk_usage(paths.fs(_existing_parent(path))).free


def temp_name(final: str) -> str:
    return final + PART_SUFFIX


# ---------------------------------------------------------------- directories
def ensure_dir(path: str, on_create: Callable[[str], None]) -> None:
    """Create *path* and missing parents; ``on_create`` is called before each mkdir."""
    missing: list[str] = []
    p = path
    while not os.path.isdir(paths.fs(p)):
        missing.append(p)
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    for d in reversed(missing):
        _guard(d)
        on_create(d)
        try:
            os.mkdir(paths.fs(d))
        except FileExistsError:
            if not os.path.isdir(paths.fs(d)):
                raise


def remove_junk_file(path: str) -> None:
    """Delete a clutter file (``desktop.ini``, ``Thumbs.db``…) of a folder being removed.

    Only regular files, never links or folders; the caller decides what is clutter.
    A read-only or system attribute (usual on ``desktop.ini``) is cleared first.
    """
    _guard(path)
    st = os.lstat(paths.fs(path))
    reparse = int(getattr(st, "st_reparse_tag", 0) or 0)
    if not stat.S_ISREG(st.st_mode) or reparse:
        raise SafetyError(f"pas un fichier ordinaire : {path}")
    try:
        os.unlink(paths.fs(path))
    except PermissionError:
        os.chmod(paths.fs(path), stat.S_IWRITE | stat.S_IREAD)
        os.unlink(paths.fs(path))


def remove_dir_if_empty(path: str) -> None:
    """``rmdir`` that raises on failure; retries once without a read-only attribute."""
    _guard(path)
    try:
        os.rmdir(paths.fs(path))
    except PermissionError:
        if os.name != "nt":
            raise
        os.chmod(paths.fs(path), stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC)
        os.rmdir(paths.fs(path))


def remove_empty_dir(path: str) -> bool:
    """Remove a directory only if it is empty. Returns True when removed."""
    _guard(path)
    try:
        os.rmdir(paths.fs(path))
        return True
    except OSError:
        return False


# ---------------------------------------------------------------- no-overwrite rename
_RENAME_NOREPLACE = 1
_libc: ctypes.CDLL | None = None


def _renameat2(src: str, dst: str) -> bool:
    """Linux atomic no-replace rename. Returns False when unsupported."""
    global _libc
    if not sys.platform.startswith("linux"):
        return False
    try:
        if _libc is None:
            _libc = ctypes.CDLL(None, use_errno=True)
        fn = _libc.renameat2
    except (OSError, AttributeError):
        return False
    at_fdcwd = -100
    res = fn(at_fdcwd, os.fsencode(src), at_fdcwd, os.fsencode(dst), _RENAME_NOREPLACE)
    if res == 0:
        return True
    err = ctypes.get_errno()
    if err == errno.EEXIST:
        raise DestinationExists(dst)
    if err in (errno.EINVAL, errno.ENOSYS, errno.ENOTSUP):
        return False
    raise OSError(err, os.strerror(err), src)


def rename_no_replace(src: str, dst: str) -> None:
    """Rename *src* to *dst*, failing with :class:`DestinationExists` if *dst* exists."""
    _guard(src)
    _guard(dst)
    s, d = paths.fs(src), paths.fs(dst)
    if os.path.lexists(d):
        raise DestinationExists(dst)
    if os.name == "nt":
        try:
            os.rename(s, d)  # Windows MoveFileEx without REPLACE_EXISTING: fails if d exists
        except FileExistsError as exc:
            raise DestinationExists(dst) from exc
        return
    if _renameat2(s, d):
        return
    try:
        os.link(s, d)  # fails atomically if d exists
    except FileExistsError as exc:
        raise DestinationExists(dst) from exc
    except OSError as exc:
        if exc.errno not in (errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EMLINK,
                             errno.EXDEV):
            raise
        if os.path.lexists(d):
            raise DestinationExists(dst) from exc
        os.rename(s, d)  # file system without hard links: checked just above
        return
    os.unlink(s)


# ---------------------------------------------------------------- timestamps
def copy_times(src_stat: os.stat_result, dst: str) -> None:
    """Carry the modification (and on Windows creation) time over to *dst*."""
    _guard(dst)
    os.utime(paths.fs(dst), ns=(src_stat.st_atime_ns, src_stat.st_mtime_ns))
    if os.name == "nt":
        birth: int = getattr(src_stat, "st_birthtime_ns", 0) or src_stat.st_ctime_ns
        _set_creation_time(dst, int(birth))


def _set_creation_time(path: str, ns: int) -> None:  # pragma: no cover - Windows only
    try:
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        create_file = kernel32.CreateFileW
        create_file.restype = wintypes.HANDLE
        handle = create_file(paths.fs(path), 0x100, 0x7, None, 3, 0x02000000, None)
        if handle in (None, wintypes.HANDLE(-1).value):
            return
        try:
            ft = ns // 100 + 116444736000000000
            ctime = wintypes.FILETIME(ft & 0xFFFFFFFF, ft >> 32)
            kernel32.SetFileTime(handle, ctypes.byref(ctime), None, None)
        finally:
            kernel32.CloseHandle(handle)
    except (OSError, AttributeError, ValueError):
        return


# ---------------------------------------------------------------- verified copy
@dataclass(frozen=True)
class CopyResult:
    src_hash: str
    dst_hash: str
    size: int


def copy_to_temp_verified(src: str, temp: str,
                          progress: Callable[[int], None] | None = None) -> CopyResult:
    """Stream *src* into *temp*, fsync, re-read and compare SHA-256.

    On any failure the temporary file is removed and the exception propagates; the
    source is only ever opened for reading.
    """
    _guard(temp)
    if not temp.endswith(PART_SUFFIX):
        raise SafetyError(f"nom temporaire invalide : {temp}")
    src_h = hashlib.sha256()
    size = 0
    created = False
    try:
        with open(paths.fs(src), "rb") as fin, open(paths.fs(temp), "xb") as fout:
            created = True
            while True:
                block = fin.read(CHUNK)
                if not block:
                    break
                fault("write_block", temp)
                src_h.update(block)
                fout.write(block)
                size += len(block)
                if progress:
                    progress(len(block))
            fout.flush()
            os.fsync(fout.fileno())
        fault("after_temp_write", temp)
        dst_hash = sha256_of(temp)
        src_hash = src_h.hexdigest()
        if dst_hash != src_hash:
            raise VerificationError(f"la copie ne correspond pas à la source : {src}")
        st = os.stat(paths.fs(src))
        copy_times(st, temp)
        return CopyResult(src_hash, dst_hash, size)
    except BaseException:
        if created:
            remove_temp(temp)
        raise


def remove_temp(temp: str) -> None:
    """Delete a ``.trieur-part`` file written by this application."""
    _guard(temp)
    if not temp.endswith(PART_SUFFIX):
        raise SafetyError(f"refus de supprimer un fichier non temporaire : {temp}")
    with contextlib.suppress(FileNotFoundError):
        os.remove(paths.fs(temp))


# ---------------------------------------------------------------- source deletion
@dataclass(frozen=True)
class VerificationProof:
    src: str
    dst: str
    src_hash: str
    dst_hash: str
    expected_size: int
    expected_mtime_ns: int
    journal_ref: str


def delete_verified_source(proof: VerificationProof,
                           journal_confirms: Callable[[VerificationProof], bool],
                           rehash_destination: bool = True) -> None:
    """Delete a source file after a verified copy. The only deletion of user files.

    Refuses unless: both hashes are present and equal, the journal confirms the
    COPIED_VERIFIED state for this exact proof, the destination exists with the
    same size and hash, and the source still has the size and mtime of the plan.
    """
    _guard(proof.src)
    if not proof.src_hash or proof.src_hash != proof.dst_hash:
        raise SafetyError("preuve de vérification absente ou incohérente")
    if not journal_confirms(proof):
        raise SafetyError("le journal ne confirme pas la copie vérifiée")
    if paths.key(proof.src) == paths.key(proof.dst):
        raise SafetyError("source et destination identiques")
    try:
        dst_st = os.stat(paths.fs(proof.dst))
        src_st = os.stat(paths.fs(proof.src))
    except OSError as exc:
        raise SafetyError(f"vérification impossible : {exc}") from exc
    if os.path.samefile(paths.fs(proof.src), paths.fs(proof.dst)):
        # Hard link left by an interrupted no-replace rename: dropping the source name is safe.
        fault("before_delete", proof.src)
        os.unlink(paths.fs(proof.src))
        return
    if dst_st.st_size != proof.expected_size or src_st.st_size != proof.expected_size:
        raise SafetyError("taille différente de celle attendue")
    if src_st.st_mtime_ns != proof.expected_mtime_ns:
        raise SafetyError("la source a été modifiée depuis la copie")
    if rehash_destination and sha256_of(proof.dst) != proof.dst_hash:
        raise VerificationError("la copie en destination ne correspond plus")
    fault("before_delete", proof.src)
    os.remove(paths.fs(proof.src))


def move_same_volume(src: str, dst: str) -> None:
    """Atomic move on one volume, never overwriting (data is not rewritten)."""
    fault("before_rename", src)
    rename_no_replace(src, dst)
