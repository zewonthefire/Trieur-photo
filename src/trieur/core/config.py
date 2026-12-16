"""Sorting configuration: defaults, JSON persistence, validation and fingerprint."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path
from typing import Any

from trieur.core import paths
from trieur.core.models import DuplicatePolicy, Hierarchy, Reliability

DEFAULT_SOURCE = "C:\\Photos"
DEFAULT_DESTINATION = "C:\\Photos_sorted"
UNKNOWN_DATE_DIR = "Unknown Date"
DUPLICATES_DIR = "_Duplicates"
PART_SUFFIX = ".trieur-part"

PHOTO_EXTENSIONS: tuple[str, ...] = (
    ".jpg", ".jpeg", ".jpe", ".png", ".heic", ".heif", ".tif", ".tiff", ".webp", ".avif",
    ".gif", ".bmp", ".cr2", ".cr3", ".crw", ".nef", ".nrw", ".arw", ".srf", ".sr2", ".raf",
    ".dng", ".orf", ".rw2", ".pef", ".srw", ".x3f", ".3fr", ".iiq", ".rwl",
)
VIDEO_EXTENSIONS: tuple[str, ...] = (
    ".mp4", ".m4v", ".mov", ".qt", ".avi", ".mkv", ".mts", ".m2ts", ".m2t", ".wmv", ".3gp",
    ".3g2", ".mpg", ".mpeg", ".webm",
)
SIDECAR_EXTENSIONS: tuple[str, ...] = (".xmp", ".aae", ".thm")

# Fields that change the outcome of a preview; anything else is cosmetic.
# Files that do not keep a folder "non empty" for the empty-folder clean-up: Windows,
# macOS and photo-tool clutter. Media files and sidecars never match (checked in cleanup).
JUNK_PATTERNS: tuple[str, ...] = (
    "desktop.ini", "*.ini", "thumbs.db", "ehthumbs.db", "ehthumbs_vista.db", ".ds_store",
    "._*", "*.tmp", "zbthumbnail.info", "folder.jpg.tmp", "*.lnk", ".nomedia",
)

_FINGERPRINT_FIELDS = (
    "sources", "excluded_dirs", "exclude_patterns", "destination", "hierarchy",
    "duplicate_policy", "photo_extensions", "video_extensions", "sidecar_extensions",
    "min_reliability", "min_year", "video_timezone", "month_language", "follow_links",
    "skip_offline",
)

MONTH_NAMES = {
    "en": ("January", "February", "March", "April", "May", "June", "July", "August",
           "September", "October", "November", "December"),
    "fr": ("Janvier", "Février", "Mars", "Avril", "Mai", "Juin", "Juillet", "Août",
           "Septembre", "Octobre", "Novembre", "Décembre"),
}


def _norm_exts(exts: list[str] | tuple[str, ...]) -> list[str]:
    out: list[str] = []
    for e in exts:
        e = e.strip().lower()
        if not e:
            continue
        if not e.startswith("."):
            e = "." + e
        if e not in out:
            out.append(e)
    return out


@dataclass
class Config:
    sources: list[str] = field(default_factory=lambda: [DEFAULT_SOURCE])
    excluded_dirs: list[str] = field(default_factory=list)
    exclude_patterns: list[str] = field(default_factory=list)
    destination: str = DEFAULT_DESTINATION
    hierarchy: Hierarchy = Hierarchy.YEAR_MONTH
    duplicate_policy: DuplicatePolicy = DuplicatePolicy.SKIP_IDENTICAL
    photo_extensions: list[str] = field(default_factory=lambda: list(PHOTO_EXTENSIONS))
    video_extensions: list[str] = field(default_factory=lambda: list(VIDEO_EXTENSIONS))
    sidecar_extensions: list[str] = field(default_factory=lambda: list(SIDECAR_EXTENSIONS))
    min_reliability: Reliability = Reliability.MEDIUM
    min_year: int = 1990
    video_timezone: str = ""  # "" = Windows local time zone, else an IANA name
    month_language: str = "en"
    follow_links: bool = False
    skip_offline: bool = True
    exiftool_workers: int = 0  # 0 = automatic
    exiftool_batch_size: int = 200
    hash_workers: int = 2
    csv_separator: str = ";"
    html_report: bool = True
    free_space_margin_ratio: float = 0.05
    free_space_margin_bytes: int = 1 << 30
    junk_patterns: list[str] = field(default_factory=lambda: list(JUNK_PATTERNS))
    ui_language: str = ""  # "" = system language, else "fr" or "en"

    def __post_init__(self) -> None:
        self.hierarchy = Hierarchy(self.hierarchy)
        self.duplicate_policy = DuplicatePolicy(self.duplicate_policy)
        self.min_reliability = Reliability(int(self.min_reliability))
        self.photo_extensions = _norm_exts(self.photo_extensions)
        self.video_extensions = _norm_exts(self.video_extensions)
        self.sidecar_extensions = _norm_exts(self.sidecar_extensions)
        self.sources = [s for s in (x.strip() for x in self.sources) if s]
        self.excluded_dirs = [s for s in (x.strip() for x in self.excluded_dirs) if s]
        self.exclude_patterns = [s for s in (x.strip() for x in self.exclude_patterns) if s]
        self.junk_patterns = [s for s in (x.strip() for x in self.junk_patterns) if s]

    # ------------------------------------------------------------------ persistence
    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["hierarchy"] = str(self.hierarchy)
        d["duplicate_policy"] = str(self.duplicate_policy)
        d["min_reliability"] = int(self.min_reliability)
        return d

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2, sort_keys=True)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Config:
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})

    @classmethod
    def from_json(cls, text: str) -> Config:
        return cls.from_dict(json.loads(text))

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(self.to_json(), encoding="utf-8")
        os.replace(tmp, path)  # app data dir only, never user media

    @classmethod
    def load(cls, path: Path) -> Config:
        try:
            return cls.from_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return cls()

    def copy(self, **changes: Any) -> Config:
        return replace(self, **changes)

    # ------------------------------------------------------------------ derived
    def fingerprint(self) -> str:
        """Stable hash of every option that changes the plan."""
        d = self.to_dict()
        payload: dict[str, Any] = {k: d[k] for k in _FINGERPRINT_FIELDS}
        payload["sources"] = sorted(paths.key(s) for s in self.sources)
        payload["excluded_dirs"] = sorted(paths.key(s) for s in self.excluded_dirs)
        payload["exclude_patterns"] = sorted(p.casefold() for p in self.exclude_patterns)
        payload["destination"] = paths.key(self.destination)
        for k in ("photo_extensions", "video_extensions", "sidecar_extensions"):
            payload[k] = sorted(payload[k])
        blob = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        return hashlib.sha256(blob).hexdigest()

    @property
    def in_place(self) -> bool:
        """Sorting in place: the destination is one of the sources."""
        dest = paths.key(self.destination) if self.destination.strip() else ""
        return bool(dest) and any(paths.key(s) == dest for s in self.sources)

    def effective_exclusions(self) -> list[str]:
        """Excluded directories plus the destination when it lies inside a source.

        When sorting in place (destination equal to a source), the destination is the
        collection itself and is scanned: files already in their folder are left alone.
        """
        out = list(self.excluded_dirs)
        dest = self.destination
        if dest and not self.in_place and any(paths.is_within(dest, s) for s in self.sources):
            out.append(dest)
        return out

    def month_folder(self, month: int) -> str:
        names = MONTH_NAMES.get(self.month_language, MONTH_NAMES["en"])
        return f"{month:02d} - {names[month - 1]}"

    def workers(self) -> int:
        if self.exiftool_workers > 0:
            return self.exiftool_workers
        return max(1, min(4, (os.cpu_count() or 2) // 2))


@dataclass(frozen=True)
class Validation:
    errors: list[str]
    warnings: list[str]
    auto_excluded: list[str]

    @property
    def ok(self) -> bool:
        return not self.errors


def validate(cfg: Config, check_disk: bool = True) -> Validation:
    """Check a configuration before a preview. Error and warning texts are in French."""
    errors: list[str] = []
    warnings: list[str] = []
    auto: list[str] = []
    if not cfg.sources:
        errors.append("Aucun dossier source n'est sélectionné.")
    if not cfg.destination.strip():
        errors.append("Aucun dossier de destination n'est sélectionné.")
    dest = cfg.destination
    seen: list[str] = []
    for src in cfg.sources:
        if check_disk and not os.path.isdir(paths.fs(src)):
            errors.append(f"Le dossier source n'existe pas ou n'est pas accessible : {src}")
        if dest and paths.key(src) == paths.key(dest):
            warnings.append(
                f"Tri sur place dans {src} : les fichiers sont rangés dans ses sous-dossiers "
                "et ceux déjà à leur place ne bougent pas. Le mode Déplacer est conseillé "
                "(Copier laisserait chaque original à côté de sa copie).")
        elif dest and paths.is_within(src, dest):
            errors.append(f"Le dossier source est situé dans la destination : {src}")
        elif dest and paths.is_within(dest, src):
            auto.append(dest)
            warnings.append(
                f"La destination est dans la source {src} : elle sera exclue automatiquement."
            )
        for other in seen:
            if paths.is_within(src, other) or paths.is_within(other, src):
                warnings.append(f"Les sources se recouvrent : {other} et {src}. "
                                "Les fichiers communs ne seront traités qu'une fois.")
        seen.append(src)
    if not cfg.photo_extensions and not cfg.video_extensions:
        errors.append("Aucune extension de fichier n'est prise en charge.")
    if cfg.min_year < 1800 or cfg.min_year > 2100:
        errors.append("L'année minimale doit être comprise entre 1800 et 2100.")
    if cfg.video_timezone:
        try:
            from zoneinfo import ZoneInfo

            ZoneInfo(cfg.video_timezone)
        except (KeyError, ValueError, OSError):
            errors.append(f"Fuseau horaire inconnu : {cfg.video_timezone}")
    if cfg.csv_separator not in (";", ",", "\t", "|"):
        errors.append("Séparateur CSV non pris en charge.")
    return Validation(errors=errors, warnings=warnings, auto_excluded=auto)


def data_dir() -> Path:
    """Application data directory (``%LOCALAPPDATA%\\TrieurPhoto`` on Windows)."""
    override = os.environ.get("TRIEUR_DATA_DIR")
    if override:
        return Path(override)
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "TrieurPhoto"
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "TrieurPhoto"
