"""Settings of the Google Photos module, stored apart from the sorting settings.

The file is ``gphotos.json`` in the application data folder. Changing any field that
alters the outcome of a dry run changes :meth:`GPhotosConfig.fingerprint`, which
invalidates the approval of an earlier dry run (same idea as ``plan_is_current``).
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path
from typing import Any

from trieur.core import paths
from trieur.core.config import data_dir
from trieur.gphotos.models import BackupPolicy, RootRole

DEFAULT_EDITED_SUFFIXES: tuple[str, ...] = (
    "-edited", "-modifié", "-modifie", "-bearbeitet", "-editado", "-modificato", "-bewerkt",
    "-edytowane", "-redigeret", "-muokattu", "-editada",
)

# Fields that change a dry run; anything else (rate, UI) does not.
_FINGERPRINT_FIELDS = (
    "local_roots", "excluded_dirs", "excluded_extensions", "min_date", "max_date",
    "backup_policy", "custom_copies", "attested_independent", "phash_threshold",
    "dhash_threshold", "ahash_threshold", "edited_suffixes", "similar_cleanup",
    "similar_min_score",
)


@dataclass
class LocalRoot:
    path: str
    role: RootRole = RootRole.PERMANENT
    validated: str = ""  # ISO time of the explicit validation (needed for promoted Takeout)

    def __post_init__(self) -> None:
        self.role = RootRole(self.role)

    def to_dict(self) -> dict[str, Any]:
        return {"path": self.path, "role": str(self.role), "validated": self.validated}


@dataclass
class AccountConfig:
    """A Google account, managed separately: own imports, profile, reports, campaigns."""

    email: str
    label: str = ""
    takeout_sources: list[str] = field(default_factory=list)  # ZIP files or folders
    browser_port: int = 0  # 0 = automatic (one port per account)
    # partner sharing: this account also sees (in its grid) the photos of these accounts,
    # which stay theirs and are never cleaned from here
    sees_photos_of: list[str] = field(default_factory=list)

    @property
    def direct(self) -> bool:
        """No Takeout export: the library is read in the browser (direct mode)."""
        return not self.takeout_sources

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class GPhotosConfig:
    local_roots: list[LocalRoot] = field(default_factory=list)
    excluded_dirs: list[str] = field(default_factory=list)
    excluded_extensions: list[str] = field(default_factory=list)
    min_date: str = ""  # YYYY-MM-DD, inclusive; "" = no bound
    max_date: str = ""
    accounts: list[AccountConfig] = field(default_factory=list)
    backup_policy: BackupPolicy = BackupPolicy.RECOMMENDED
    custom_copies: int = 2
    attested_independent: list[str] = field(default_factory=list)  # network device ids
    phash_threshold: int = 6
    # opt-in: a photo whose local copy looks the same (at least similar_min_score) and is
    # of equal or better quality may go to the trash like an exact copy
    similar_cleanup: bool = False
    similar_min_score: float = 0.99
    dhash_threshold: int = 8
    ahash_threshold: int = 8
    edited_suffixes: list[str] = field(default_factory=lambda: list(DEFAULT_EDITED_SUFFIXES))
    hash_workers_hdd: int = 1
    hash_workers_ssd: int = 4
    hash_workers_network: int = 2
    low_priority: bool = False
    batch_size: int = 25
    interval_s: float = 10.0
    daily_cap: int = 500
    pilot_size: int = 5
    nav_retries: int = 2
    browser_channel: str = "msedge"  # msedge | chrome
    ui_language: str = "fr"  # Google Photos interface language for the selector set
    rehash_max_age_s: int = 600  # check 3: local re-hash at most 10 minutes old
    # direct mode (account without Takeout): inventory through the browser
    direct_interval_s: float = 1.0  # pause between two downloads of originals
    direct_max_downloads: int = 2000  # per analysis; the rest waits for the next one
    direct_date_tolerance_s: int = 2  # grid date vs local EXIF date
    direct_workers: int = 3  # browser tabs downloading originals at once (1 to 6)
    direct_quick_crawl: bool = True  # stop scrolling the grid on a long run of known items
    direct_quick_known: int = 300  # known tiles in a row that end a quick crawl
    direct_full_crawl_days: int = 7  # a full crawl at least this often (it alone sees removals)

    def __post_init__(self) -> None:
        self.local_roots = [r if isinstance(r, LocalRoot) else LocalRoot(**r)
                            for r in self.local_roots]
        self.accounts = [a if isinstance(a, AccountConfig) else AccountConfig(**a)
                         for a in self.accounts]
        self.backup_policy = BackupPolicy(self.backup_policy)
        self.custom_copies = max(1, int(self.custom_copies))
        self.excluded_extensions = sorted({
            ("." + e.strip().lower().lstrip("*.")) for e in self.excluded_extensions
            if e.strip()})
        self.excluded_dirs = [d.strip() for d in self.excluded_dirs if d.strip()]
        self.batch_size = max(1, int(self.batch_size))
        self.pilot_size = max(1, int(self.pilot_size))
        self.daily_cap = max(1, int(self.daily_cap))
        self.interval_s = max(0.0, float(self.interval_s))
        self.direct_interval_s = max(0.0, float(self.direct_interval_s))
        self.direct_max_downloads = max(1, int(self.direct_max_downloads))
        self.direct_date_tolerance_s = max(0, int(self.direct_date_tolerance_s))
        self.direct_workers = min(6, max(1, int(self.direct_workers)))
        self.similar_cleanup = bool(self.similar_cleanup)
        self.similar_min_score = min(1.0, max(0.97, float(self.similar_min_score)))
        self.direct_quick_crawl = bool(self.direct_quick_crawl)
        self.direct_quick_known = max(50, int(self.direct_quick_known))
        self.direct_full_crawl_days = max(1, int(self.direct_full_crawl_days))

    # ------------------------------------------------------------------ derived
    def required_copies(self) -> int:
        if self.backup_policy == BackupPolicy.STANDARD:
            return 1
        if self.backup_policy == BackupPolicy.RECOMMENDED:
            return 2
        return self.custom_copies

    def requires_independent_devices(self) -> bool:
        return self.backup_policy != BackupPolicy.STANDARD

    def account(self, email: str) -> AccountConfig | None:
        k = email.strip().casefold()
        return next((a for a in self.accounts if a.email.strip().casefold() == k), None)

    def viewers_of(self, email: str) -> list[str]:
        """Accounts that see *email*'s photos through partner sharing."""
        k = email.strip().casefold()
        return [a.email for a in self.accounts
                if k in (x.strip().casefold() for x in a.sees_photos_of)]

    def roots_with_role(self, role: RootRole) -> list[LocalRoot]:
        return [r for r in self.local_roots if r.role == role]

    # ------------------------------------------------------------------ persistence
    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["backup_policy"] = str(self.backup_policy)
        d["local_roots"] = [r.to_dict() for r in self.local_roots]
        d["accounts"] = [a.to_dict() for a in self.accounts]
        return d

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2, sort_keys=True)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GPhotosConfig:
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})

    @classmethod
    def load(cls, path: Path | None = None) -> GPhotosConfig:
        try:
            return cls.from_dict(json.loads((path or config_path()).read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return cls()

    def save(self, path: Path | None = None) -> None:
        target = path or config_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        tmp.write_text(self.to_json(), encoding="utf-8")
        os.replace(tmp, target)  # application data folder only

    def copy(self, **changes: Any) -> GPhotosConfig:
        return replace(self, **changes)

    def fingerprint(self) -> str:
        d = self.to_dict()
        payload: dict[str, Any] = {k: d[k] for k in _FINGERPRINT_FIELDS}
        payload["local_roots"] = sorted(
            (paths.key(r.path), str(r.role), bool(r.validated)) for r in self.local_roots)
        payload["excluded_dirs"] = sorted(paths.key(x) for x in self.excluded_dirs)
        payload["attested_independent"] = sorted(self.attested_independent)
        blob = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        return hashlib.sha256(blob).hexdigest()


def config_path() -> Path:
    return data_dir() / "gphotos.json"


def validate(cfg: GPhotosConfig, check_disk: bool = True) -> tuple[list[str], list[str]]:
    """Errors and warnings (French texts, translated by the GUI)."""
    errors: list[str] = []
    warnings: list[str] = []
    permanent = cfg.roots_with_role(RootRole.PERMANENT)
    if not permanent:
        warnings.append("Aucune bibliothèque permanente : aucun élément ne pourra être éligible.")
    seen: set[str] = set()
    for r in cfg.local_roots:
        k = paths.key(r.path)
        if k in seen:
            errors.append(f"Dossier local en double : {r.path}")
        seen.add(k)
        if check_disk and not os.path.isdir(paths.fs(r.path)):
            warnings.append(f"Dossier local inaccessible (débranché ?) : {r.path}")
    emails: set[str] = set()
    for a in cfg.accounts:
        e = a.email.strip().casefold()
        if not e or "@" not in e:
            errors.append(f"Adresse de compte Google invalide : {a.email}")
        if e in emails:
            errors.append(f"Compte Google en double : {a.email}")
        emails.add(e)
        for other in a.sees_photos_of:
            if other.strip().casefold() == e or cfg.account(other) is None:
                errors.append(f"Partage avec un partenaire : {other} n'est pas un autre compte "
                              f"configuré (compte {a.email}).")
        if a.direct:
            warnings.append(f"Compte {a.email} en mode direct (sans Takeout) : ouvrez son "
                            "navigateur de connexion et connectez-vous avant l'analyse.")
        for src in a.takeout_sources:
            for root in permanent:
                if paths.is_within(src, root.path) and not root.validated:
                    warnings.append(
                        f"L'export Takeout {src} est dans la bibliothèque permanente {root.path}"
                        " : il n'y comptera pas comme sauvegarde.")
    for bound in (cfg.min_date, cfg.max_date):
        if bound:
            try:
                from datetime import date

                date.fromisoformat(bound)
            except ValueError:
                errors.append(f"Date invalide (AAAA-MM-JJ attendu) : {bound}")
    if cfg.min_date and cfg.max_date and cfg.min_date > cfg.max_date:
        errors.append("La date minimale est postérieure à la date maximale.")
    if cfg.backup_policy == BackupPolicy.CUSTOM and cfg.custom_copies < 1:
        errors.append("La politique personnalisée exige au moins une copie.")
    return errors, warnings
