"""Enumerations and small value types shared by the Google Photos module."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum, StrEnum


class RootRole(StrEnum):
    """Role of a local folder. Only ``permanent`` folders count as backups."""

    PERMANENT = "permanent"
    TRANSIT = "transit"  # Takeout staging, downloads... never a backup
    EXCLUDED = "excluded"


class DeviceKind(StrEnum):
    DISK = "disk"
    USB = "usb"
    NETWORK = "network"
    UNKNOWN = "unknown"


class MatchLevel(IntEnum):
    """Matching levels. Only EXACT can ever lead to an automated trash action."""

    EXACT = 1  # same size and SHA-256
    PIXELS = 2  # identical decoded image
    PERCEPTUAL = 3  # pHash / dHash / aHash within thresholds
    METADATA = 4  # date, name, size, camera... candidate only
    NONE = 5  # no reliable local equivalent: protected


class FileRole(StrEnum):
    ORIGINAL = "original"
    EDITED = "edited"
    COMPANION = "companion"  # Live Photo / motion photo video


class AssocState(StrEnum):
    """Association between a media file and its supplemental JSON."""

    OK = "ok"
    NO_JSON = "no_json"
    AMBIGUOUS = "ambiguous"
    INVALID_JSON = "invalid_json"
    UNCONFIRMED = "unconfirmed"  # candidate JSON whose title does not confirm the name


class CloudState(StrEnum):
    PRESENT = "present"
    GONE = "gone"  # absent from the latest import of its account
    TRASHED = "trashed"  # confirmed in the Google Photos trash
    MANUAL_DONE = "manual_done"  # declared by the user, not verified


class Decision(StrEnum):
    """Manual review decision on a cloud item."""

    NONE = ""
    APPROVE = "approve"  # manual deletion list (levels 2-4) - never automated
    EXCLUDE = "exclude"
    PROTECT = "protect"
    IMPORT = "import"


class BackupPolicy(StrEnum):
    STANDARD = "standard"  # one verified permanent copy
    RECOMMENDED = "recommended"  # two copies on two physical devices
    CUSTOM = "custom"  # N independent copies


class Check(IntEnum):
    """The nine eligibility checks, in the order of the specification."""

    EXACT_COPY = 1
    ACCESSIBLE = 2
    REHASHED = 3
    NOT_TEMPORARY = 4
    CLOUD_IDENTIFIED = 5
    CLOUD_VERIFIED = 6
    NO_AMBIGUITY = 7
    METADATA_PRESERVED = 8
    BACKUP_POLICY = 9


class CheckResult(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    PENDING = "pending"  # only done during the real cleanup (checks 3 and 6)
    UNVERIFIED = "unverified"  # could not be established: counts as a failure


class Color(StrEnum):
    GREEN = "green"  # exact match, every check passed
    ORANGE = "orange"  # manual review required
    RED = "red"  # missing or unverified local backup
    GREY = "grey"  # excluded or unsupported
    BLUE = "blue"  # pending processing


class Step(IntEnum):
    """Per-item cleanup sequence; each step is written to the audit before it runs."""

    REVALIDATE = 1
    OPEN = 2
    VERIFY_CLOUD = 3
    TRASH = 4
    CONFIRM = 5
    CLOSE = 6


class ActionState(StrEnum):
    STARTED = "started"
    OK = "ok"
    FAILED = "failed"
    UNCONFIRMED = "unconfirmed"
    CONFIRMED_AFTER_RESUME = "confirmed_after_resume"
    REQUEUED = "requeued"
    MANUAL_FOLLOWUP = "manual_followup"
    USER_DECLARED = "user_declared"
    SKIPPED = "skipped"


class RunState(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    PAUSED = "paused"
    STOPPED = "stopped"  # immediate stop condition met
    CANCELLED = "cancelled"
    DONE = "done"
    CRASHED = "crashed"


@dataclass(frozen=True, slots=True)
class DeviceInfo:
    """Physical storage device behind a path."""

    device_id: str  # stable identifier: serial, \\server\share, or "" when unknown
    kind: DeviceKind
    model: str = ""
    bus: str = ""
    volume_serial: str = ""
    verified: bool = False  # identity established by the system (not guessed)
    detail: str = ""


@dataclass(slots=True)
class CheckOutcome:
    check: Check
    result: CheckResult
    reason: str = ""


@dataclass(slots=True)
class Eligibility:
    item_id: int
    outcomes: list[CheckOutcome] = field(default_factory=list)

    @property
    def eligible_for_dry_run(self) -> bool:
        """Every check passes, or is pending until the real cleanup (3 and 6)."""
        return bool(self.outcomes) and all(
            o.result in (CheckResult.PASS, CheckResult.PENDING) for o in self.outcomes)

    @property
    def eligible_now(self) -> bool:
        return bool(self.outcomes) and all(o.result == CheckResult.PASS for o in self.outcomes)

    def refusals(self) -> list[CheckOutcome]:
        return [o for o in self.outcomes if o.result in (CheckResult.FAIL, CheckResult.UNVERIFIED)]


MEDIA_PHOTO_EXTS = frozenset({
    ".jpg", ".jpeg", ".jpe", ".png", ".heic", ".heif", ".tif", ".tiff", ".webp", ".avif",
    ".gif", ".bmp", ".dng", ".cr2", ".cr3", ".nef", ".arw", ".raf", ".orf", ".rw2", ".mp",
})
MEDIA_VIDEO_EXTS = frozenset({
    ".mp4", ".m4v", ".mov", ".qt", ".avi", ".mkv", ".3gp", ".3g2", ".mts", ".m2ts", ".wmv",
    ".mpg", ".mpeg", ".webm",
})
DECODABLE_EXTS = frozenset({
    ".jpg", ".jpeg", ".jpe", ".png", ".heic", ".heif", ".tif", ".tiff", ".webp", ".gif", ".bmp",
})

MIME_BY_EXT = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".jpe": "image/jpeg", ".png": "image/png",
    ".heic": "image/heic", ".heif": "image/heif", ".tif": "image/tiff", ".tiff": "image/tiff",
    ".webp": "image/webp", ".avif": "image/avif", ".gif": "image/gif", ".bmp": "image/bmp",
    ".dng": "image/x-adobe-dng", ".mp4": "video/mp4", ".m4v": "video/x-m4v",
    ".mov": "video/quicktime", ".qt": "video/quicktime", ".avi": "video/x-msvideo",
    ".mkv": "video/x-matroska", ".3gp": "video/3gpp", ".3g2": "video/3gpp2",
    ".mts": "video/mp2t", ".m2ts": "video/mp2t", ".wmv": "video/x-ms-wmv",
    ".mpg": "video/mpeg", ".mpeg": "video/mpeg", ".webm": "video/webm", ".mp": "image/jpeg",
}


def is_media_ext(ext: str) -> bool:
    e = ext.lower()
    return e in MEDIA_PHOTO_EXTS or e in MEDIA_VIDEO_EXTS


def is_video_ext(ext: str) -> bool:
    return ext.lower() in MEDIA_VIDEO_EXTS


def mime_for(ext: str) -> str:
    return MIME_BY_EXT.get(ext.lower(), "application/octet-stream")
