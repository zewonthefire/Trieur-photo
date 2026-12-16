"""Shared value types of the engine. Pure data, no I/O."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import IntEnum, StrEnum


class Mode(StrEnum):
    DRY_RUN = "dry_run"
    COPY = "copy"
    MOVE = "move"
    UNDO = "undo"


class MediaKind(StrEnum):
    PHOTO = "photo"
    VIDEO = "video"
    SIDECAR = "sidecar"


class Hierarchy(StrEnum):
    YEAR_MONTH = "year_month"
    YEAR_MONTH_DAY = "year_month_day"
    YEAR_MONTH_NAME = "year_month_name"


class DuplicatePolicy(StrEnum):
    SKIP_IDENTICAL = "skip_identical"
    KEEP_ALL = "keep_all"
    SEPARATE_FOLDER = "separate_folder"


class DateSource(StrEnum):
    EXIF_ORIGINAL = "exif_datetimeoriginal"
    EXIF_CREATE = "exif_createdate"
    XMP_IPTC = "xmp_iptc"
    VIDEO = "video_metadata"
    FILENAME = "filename"
    FILESYSTEM = "filesystem_mtime"
    MANUAL = "manual"
    NONE = "none"


class Reliability(IntEnum):
    NONE = 0
    LOW = 1
    MEDIUM = 2
    GOOD = 3
    HIGH = 4


class DuplicateStatus(StrEnum):
    UNIQUE = "unique"
    ORIGINAL = "original"
    IDENTICAL = "identical"
    IN_DESTINATION = "in_destination"


class Action(StrEnum):
    TRANSFER = "transfer"
    TRANSFER_DUPLICATE = "transfer_duplicate"
    SKIP_DUPLICATE = "skip_duplicate"
    SKIP_PRESENT = "skip_present"
    SKIP_IN_PLACE = "skip_in_place"
    SKIP_ORPHAN = "skip_orphan"
    SKIP_OFFLINE = "skip_offline"
    EXCLUDED = "excluded"
    ERROR = "error"


TRANSFER_ACTIONS = frozenset({Action.TRANSFER, Action.TRANSFER_DUPLICATE})


class ItemStatus(StrEnum):
    PLANNED = "planned"
    DONE = "done"
    SKIPPED = "skipped"
    FAILED = "failed"
    MODIFIED = "modified_since_preview"


class JournalState(StrEnum):
    PLANNED = "PLANNED"
    COPYING = "COPYING"
    MOVING = "MOVING"
    COPIED_VERIFIED = "COPIED_VERIFIED"
    DONE = "DONE"
    FAILED = "FAILED"


class RunState(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    INTERRUPTED = "interrupted"
    CANCELLED = "cancelled"
    CLOSED = "closed"
    FAILED = "failed"


DATE_SOURCE_LEVEL: dict[DateSource, int] = {
    DateSource.MANUAL: 0,
    DateSource.EXIF_ORIGINAL: 1,
    DateSource.EXIF_CREATE: 2,
    DateSource.XMP_IPTC: 3,
    DateSource.VIDEO: 4,
    DateSource.FILENAME: 5,
    DateSource.FILESYSTEM: 6,
    DateSource.NONE: 7,
}


@dataclass(frozen=True, slots=True)
class RejectedCandidate:
    field: str
    value: str
    reason: str


@dataclass(frozen=True, slots=True)
class DateDecision:
    """Outcome of the capture-date resolution for one file."""

    date: datetime | None
    source: DateSource
    reliability: Reliability
    field: str = ""
    raw_value: str = ""
    offset: str = ""
    time_known: bool = True
    rejected: tuple[RejectedCandidate, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(slots=True)
class ScannedFile:
    path: str
    size: int
    mtime_ns: int
    kind: MediaKind
    ext: str
    offline: bool = False
    master: str | None = None
    sidecars: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class ScanIssue:
    path: str
    message: str


@dataclass(frozen=True, slots=True)
class Stats:
    total_files: int = 0
    photos: int = 0
    videos: int = 0
    sidecars: int = 0
    total_bytes: int = 0
    exif_dated: int = 0
    other_metadata_dated: int = 0
    filename_dated: int = 0
    filesystem_dated: int = 0
    undated: int = 0
    duplicates: int = 0
    name_conflicts: int = 0
    errors: int = 0
    warnings: int = 0
    excluded: int = 0
    to_transfer: int = 0
    required_bytes: int = 0


@dataclass(frozen=True, slots=True)
class PlanItem:
    """One row of a plan, as read back from the store."""

    item_id: int
    path: str
    name: str
    ext: str
    kind: MediaKind
    size: int
    mtime_ns: int
    date: datetime | None
    date_source: DateSource
    reliability: Reliability
    date_field: str
    dest_path: str
    dup_status: DuplicateStatus
    dup_group: str
    renamed: bool
    variant: bool
    action: Action
    status: ItemStatus
    master_id: int | None
    sha256: str
    error: str
    warnings: str
    manual_excluded: bool
    manual_date: bool


@dataclass(frozen=True, slots=True)
class RunInfo:
    run_id: str
    mode: Mode
    state: RunState
    started: str
    finished: str
    fingerprint: str
    config_json: str
    parent_run: str
    totals_json: str
    report_dir: str


@dataclass(frozen=True, slots=True)
class TreeNode:
    path: str
    name: str
    files: int
    bytes: int
    children: tuple[TreeNode, ...] = ()
