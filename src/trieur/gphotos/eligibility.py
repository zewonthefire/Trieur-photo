"""The nine eligibility checks and the backup policy.

An item is eligible only if the nine checks pass for EVERY one of its files
(original, edited version, companion video). A failed check, or a check that cannot be
established, makes it ineligible with a displayed reason. Checks 3 (fresh re-hash)
and 6 (independent cloud verification) only happen during the real cleanup; a dry run
shows them as pending.

Only :data:`MatchLevel.EXACT` is accepted by default: a manual decision on a level 2, 3
or 4 match cannot make an item automatable (see :func:`assert_automatable`).

One opt-in exception (``similar_cleanup``, off by default): a photo whose local copy is
the same picture (identical pixels, or perceptual score of at least
``similar_min_score`` with the same capture second and the same file name) AND of equal
or better quality (as many pixels or more; as many bytes or more at equal size). Every
other check still applies to that local copy (permanent library, readable, backup
policy, re-hashed against its own SHA-256 right before the trash), and the cloud
original is still downloaded again and compared with the inventory (check 6).
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from trieur.core import hashing, paths
from trieur.core.config import data_dir
from trieur.gphotos.config import GPhotosConfig
from trieur.gphotos.db import GPStore
from trieur.gphotos.devices import independent_count
from trieur.gphotos.importer import current_exports_sql, metadata_copy_path
from trieur.gphotos.models import (
    AssocState,
    Check,
    CheckOutcome,
    CheckResult,
    CloudState,
    Color,
    Decision,
    DeviceInfo,
    DeviceKind,
    Eligibility,
    FileRole,
    MatchLevel,
)


class NotAutomatable(Exception):
    """Raised when anything but an exact binary match reaches the automated path."""


def assert_automatable(level: MatchLevel | int, similar_proof: bool = False) -> None:
    if isinstance(level, MatchLevel) and level is MatchLevel.EXACT:
        return
    if similar_proof and isinstance(level, MatchLevel) and level in (
            MatchLevel.PIXELS, MatchLevel.PERCEPTUAL):
        return
    raise NotAutomatable(f"niveau {int(level)} : jamais automatisable")


@dataclass
class LocalCopy:
    file_id: int
    path: str
    size: int
    mtime_ns: int
    sha256: str
    root_role: str
    root_validated: str
    root_state: str
    device: DeviceInfo
    offline: bool


@dataclass
class SimilarCopy:
    """A level 2 or 3 match, with what tells whether the local copy is as good."""

    copy: LocalCopy
    level: MatchLevel
    score: float
    ext: str
    width: int
    height: int
    exif_date: str
    name: str


@dataclass
class ExportFileView:
    export_id: int
    name: str
    role: FileRole
    assoc: AssocState
    size: int
    sha256: str
    best_level: MatchLevel
    copies: list[LocalCopy] = field(default_factory=list)  # level 1 matches
    ext: str = ""
    width: int = 0
    height: int = 0
    exif_date: str = ""
    similar: list[SimilarCopy] = field(default_factory=list)  # level 2 and 3 matches
    similar_proof: bool = False  # copies are similar ones of equal or better quality
    cloud_better: bool = False  # a near-identical local copy exists, Google's is better

    @property
    def proven(self) -> bool:
        return self.best_level is MatchLevel.EXACT or self.similar_proof


@dataclass
class ItemView:
    item_id: int
    account_id: int
    ckey: str
    url: str
    title: str
    taken_ts: int | None
    state: str
    decision: str
    flags: set[str]
    files: list[ExportFileView]

    @property
    def level(self) -> MatchLevel:
        if not self.files:
            return MatchLevel.NONE
        return MatchLevel(max(int(f.best_level) for f in self.files))

    @property
    def export_bytes(self) -> int:
        seen: dict[str, int] = {}
        for f in self.files:
            seen[f.sha256 or f"#{f.export_id}"] = f.size
        return sum(seen.values())


@dataclass
class ItemEvaluation:
    item: ItemView
    eligibility: Eligibility
    color: Color
    status: str  # short French label


def temporary_dirs(cfg: GPhotosConfig) -> list[str]:
    out = [tempfile.gettempdir(), str(data_dir())]
    for var in ("TEMP", "TMP", "TMPDIR"):
        v = os.environ.get(var)
        if v:
            out.append(v)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        out += [os.path.join(local, "Temp"),
                os.path.join(local, "Microsoft", "Windows", "INetCache")]
    for a in cfg.accounts:
        out += [s for s in a.takeout_sources]
    return [paths.normalize(p) for p in out if p]


def is_temporary(path: str, temp_dirs: Iterable[str], promoted: bool = False) -> str:
    """Reason why *path* is temporary, or "" when it is not."""
    low = paths.key(path)
    if "/$recycle.bin/" in low or low.endswith("/$recycle.bin") or "/recycler/" in low:
        return "corbeille Windows"
    for d in temp_dirs:
        if paths.is_within(path, d):
            if promoted and not paths.is_within(path, str(data_dir())) and \
                    not paths.is_within(path, tempfile.gettempdir()):
                continue
            return f"dossier temporaire ou de transit ({d})"
    return ""


def load_items(gp: GPStore, account_id: int | None = None,
               item_ids: Iterable[int] | None = None) -> list[ItemView]:
    """Every present cloud item with its current export files and exact local copies."""
    where = ["1=1"]
    params: list[Any] = []
    if account_id is not None:
        where.append("ci.account_id=?")
        params.append(account_id)
    ids = list(item_ids) if item_ids is not None else None
    if ids is not None:
        if not ids:
            return []
        where.append(f"ci.item_id IN ({','.join('?' * len(ids))})")
        params += ids
    items: dict[int, ItemView] = {}
    for r in gp.all(f"SELECT * FROM gp_cloud_item ci WHERE {' AND '.join(where)}", params):
        items[int(r["item_id"])] = ItemView(
            int(r["item_id"]), int(r["account_id"]), r["ckey"], r["url"], r["title"],
            r["taken_ts"], r["state"], r["decision"],
            {f for f in (r["flags"] or "").split(",") if f}, [])
    if not items:
        return []
    files: dict[int, ExportFileView] = {}
    for r in gp.all(f"SELECT e.*, (SELECT MIN(m.level) FROM gp_match m WHERE "
                    f"m.export_id=e.export_id) AS best FROM gp_export_file e WHERE "
                    f"{current_exports_sql('e')}"):
        iv = items.get(int(r["item_id"]))
        if iv is None:
            continue
        fv = ExportFileView(int(r["export_id"]), r["name"], FileRole(r["role"]),
                            AssocState(r["assoc_state"]), int(r["size"]), r["sha256"],
                            MatchLevel(int(r["best"])) if r["best"] else MatchLevel.NONE,
                            ext=r["ext"], width=int(r["width"] or 0),
                            height=int(r["height"] or 0), exif_date=r["exif_date"] or "")
        files[fv.export_id] = fv
        iv.files.append(fv)
    devices = {r["device_id"]: r for r in gp.all("SELECT * FROM gp_device")}
    for r in gp.all("SELECT m.export_id, m.level AS mlevel, m.score AS mscore, l.*, "
                    "rt.role AS root_role, rt.validated AS root_validated, rt.state AS "
                    "root_state FROM gp_match m JOIN gp_local_file l ON l.file_id=m.file_id "
                    "JOIN gp_library_root rt ON rt.root_id=l.root_id WHERE m.level IN (1,2,3)"):
        fcopy = files.get(int(r["export_id"]))
        if fcopy is None:
            continue
        d = devices.get(r["device_id"])
        info = DeviceInfo(r["device_id"], DeviceKind(d["kind"]) if d else DeviceKind.UNKNOWN,
                          model=d["model"] if d else "", bus=d["bus"] if d else "",
                          verified=bool(d["verified"]) if d else False,
                          detail=d["detail"] if d else "")
        local = LocalCopy(int(r["file_id"]), r["path"], int(r["size"]), int(r["mtime_ns"]),
                          r["sha256"], r["root_role"], r["root_validated"], r["root_state"],
                          info, bool(r["offline"]))
        if int(r["mlevel"]) == 1:
            fcopy.copies.append(local)
        else:
            fcopy.similar.append(SimilarCopy(local, MatchLevel(int(r["mlevel"])),
                                             float(r["mscore"] or 0), r["ext"],
                                             int(r["width"] or 0), int(r["height"] or 0),
                                             r["exif_date"] or "", r["name"]))
    return list(items.values())


GOOGLE_BETTER = ("la version Google est plus grande", "la version Google est moins compressée")


def similar_reason(cfg: GPhotosConfig, f: ExportFileView, s: SimilarCopy) -> str:
    """Why a near-identical local copy cannot stand for the cloud file ("" when it can)."""
    from trieur.gphotos import imaging

    if not (imaging.decodable(f.ext) and imaging.decodable(s.ext)):
        return "pas une photo"
    if not s.copy.sha256:
        return "copie locale non hachée"
    if s.level is MatchLevel.PERCEPTUAL:
        if s.score < cfg.similar_min_score:
            return f"ressemblance {s.score:.1%} sous {cfg.similar_min_score:.0%}"
        if not f.exif_date or f.exif_date != s.exif_date:
            return "date de prise de vue différente"
        if paths.split_name(f.name)[0].casefold() != paths.split_name(s.name)[0].casefold():
            return "nom de fichier différent"
    if not (f.width and f.height and s.width and s.height):
        return "dimensions inconnues"
    cloud_px, local_px = f.width * f.height, s.width * s.height
    if local_px < cloud_px:
        return GOOGLE_BETTER[0]
    if s.level is MatchLevel.PERCEPTUAL and local_px == cloud_px and s.copy.size < f.size:
        return GOOGLE_BETTER[1]
    return ""


def _in_range(cfg: GPhotosConfig, taken_ts: int | None) -> bool:
    if not (cfg.min_date or cfg.max_date) or taken_ts is None:
        return True
    try:
        day = datetime.fromtimestamp(int(taken_ts)).date().isoformat()
    except (OverflowError, OSError, ValueError):
        return True
    if cfg.min_date and day < cfg.min_date:
        return False
    return not (cfg.max_date and day > cfg.max_date)


Opener = Callable[[str], bool]


def quick_readable(path: str) -> bool:
    try:
        with open(paths.fs(path), "rb") as f:
            f.read(1 << 16)
        return True
    except OSError:
        return False


@dataclass
class Evaluator:
    gp: GPStore
    cfg: GPhotosConfig
    readable: Opener = quick_readable
    stat_ok: Callable[[LocalCopy], bool] | None = None
    temp_dirs: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.temp_dirs:
            self.temp_dirs = temporary_dirs(self.cfg)
        if self.stat_ok is None:
            self.stat_ok = _unchanged_on_disk

    # -------------------------------------------------------------- counted copies
    def counted_copies(self, f: ExportFileView) -> tuple[list[LocalCopy], list[str]]:
        """Copies that may count as backups for *f*, and the reasons others are refused."""
        ok: list[LocalCopy] = []
        why: list[str] = []
        for c in f.copies:
            if c.root_role != "permanent":
                why.append(f"{c.path} : hors bibliothèque permanente")
                continue
            if c.root_state != "ok":
                why.append(f"{c.path} : support débranché")
                continue
            if c.offline:
                why.append(f"{c.path} : fichier en ligne non téléchargé")
                continue
            reason = is_temporary(c.path, self.temp_dirs, promoted=bool(c.root_validated))
            if reason:
                why.append(f"{c.path} : {reason}")
                continue
            ok.append(c)
        return ok, why

    def prepare(self, item: ItemView) -> None:
        """Near-identical local copies of equal or better quality stand for a cloud photo
        only when ``similar_cleanup`` is on (idempotent)."""
        for f in item.files:
            if f.best_level is MatchLevel.EXACT or f.similar_proof or not f.similar:
                continue
            reasons = [similar_reason(self.cfg, f, s) for s in f.similar]
            f.cloud_better = any(r in GOOGLE_BETTER for r in reasons)
            good = [s.copy for s, r in zip(f.similar, reasons, strict=True) if not r]
            if self.cfg.similar_cleanup and good:
                f.copies = good
                f.similar_proof = True

    def evaluate(self, item: ItemView, live: bool = False) -> ItemEvaluation:
        """Dry-run evaluation (live=False: checks 3 and 6 are pending)."""
        self.prepare(item)
        el = Eligibility(item.item_id)
        add = el.outcomes.append
        level = item.level
        files = item.files
        required = self.cfg.required_copies()
        # 1. exact binary copy in a permanent library, for every file
        missing = [f.name for f in files if not any(
            c.root_role == "permanent" for c in f.copies)]
        if not files:
            add(CheckOutcome(Check.EXACT_COPY, CheckResult.FAIL, "aucun fichier exporté"))
        elif missing:
            add(CheckOutcome(Check.EXACT_COPY, CheckResult.FAIL,
                             f"pas de copie exacte en bibliothèque permanente : "
                             f"{', '.join(missing[:5])}"))
        else:
            similar = [f.name for f in files if f.similar_proof]
            add(CheckOutcome(Check.EXACT_COPY, CheckResult.PASS,
                             f"photo identique à l'œil, de qualité égale ou supérieure en "
                             f"local : {', '.join(similar[:5])}" if similar else ""))
        # 2. accessible, 4. not temporary, 9. backup policy
        access_fail: list[str] = []
        temp_fail: list[str] = []
        policy_fail: list[str] = []
        policy_unverified = False
        for f in files:
            counted, refused = self.counted_copies(f)
            temp_fail += [w for w in refused if "temporaire" in w or "corbeille" in w]
            readable = []
            for c in counted:
                if not self.stat_ok or not self.stat_ok(c):
                    access_fail.append(f"{c.path} : modifié ou disparu depuis l'analyse")
                elif not self.readable(c.path):
                    access_fail.append(f"{c.path} : illisible")
                else:
                    readable.append(c)
            if not readable and f.copies:
                access_fail.append(f"{f.name} : aucune copie accessible")
            if self.cfg.requires_independent_devices():
                n, verified = independent_count([c.device for c in readable],
                                                set(self.cfg.attested_independent))
                if n < required:
                    policy_fail.append(f"{f.name} : {n} support(s) indépendant(s) sur "
                                       f"{required} exigé(s)")
                    policy_unverified |= not verified
            elif len(readable) < required:
                policy_fail.append(f"{f.name} : {len(readable)} copie(s) sur {required}")
        if files and not missing:
            add(CheckOutcome(Check.ACCESSIBLE, CheckResult.FAIL if access_fail
                             else CheckResult.PASS, "; ".join(access_fail[:5])))
        else:
            add(CheckOutcome(Check.ACCESSIBLE, CheckResult.FAIL, "aucune copie à lire"))
        add(CheckOutcome(Check.REHASHED, CheckResult.PENDING if not live else CheckResult.FAIL,
                         "à faire au moment du nettoyage"))
        only_temp = [f.name for f in files if f.copies and not any(
            not is_temporary(c.path, self.temp_dirs, bool(c.root_validated))
            for c in f.copies)]
        if only_temp:
            add(CheckOutcome(Check.NOT_TEMPORARY, CheckResult.FAIL,
                             f"copies seulement dans des dossiers temporaires : "
                             f"{', '.join(only_temp[:5])}"))
        else:
            add(CheckOutcome(Check.NOT_TEMPORARY, CheckResult.PASS,
                             "; ".join(temp_fail[:3]) if temp_fail else ""))
        # 5. cloud item uniquely identified
        if not item.url:
            add(CheckOutcome(Check.CLOUD_IDENTIFIED, CheckResult.FAIL,
                             "aucun lien Google Photos (url) dans le JSON"))
        else:
            add(CheckOutcome(Check.CLOUD_IDENTIFIED, CheckResult.PASS))
        # 6. independent cloud verification (real cleanup only)
        add(CheckOutcome(Check.CLOUD_VERIFIED, CheckResult.PENDING if not live
                         else CheckResult.FAIL, "à faire au moment du nettoyage"))
        # 7. no ambiguity
        amb = [f"{f.name} : {f.assoc}" for f in files if f.assoc != AssocState.OK]
        if item.flags & {"ambiguous", "meta_divergent", "unconfirmed", "invalid_json"}:
            amb.append(f"signalements : {', '.join(sorted(item.flags))}")
        roles = {f.role for f in files}
        if FileRole.EDITED in roles and FileRole.ORIGINAL not in roles:
            amb.append("version modifiée sans son original dans l'export")
        add(CheckOutcome(Check.NO_AMBIGUITY, CheckResult.FAIL if amb else CheckResult.PASS,
                         "; ".join(amb[:5])))
        # 8. metadata preserved
        add(self._metadata_check(item))
        # 9. backup policy
        if policy_fail:
            add(CheckOutcome(Check.BACKUP_POLICY, CheckResult.UNVERIFIED if policy_unverified
                             else CheckResult.FAIL, "; ".join(policy_fail[:5])))
        else:
            add(CheckOutcome(Check.BACKUP_POLICY, CheckResult.PASS if files else
                             CheckResult.FAIL))
        # Manual decisions and exclusions can only make an item LESS eligible.
        if item.decision in (Decision.EXCLUDE, Decision.PROTECT, Decision.IMPORT):
            el.outcomes.append(CheckOutcome(Check.NO_AMBIGUITY, CheckResult.FAIL,
                                            f"décision manuelle : {item.decision}"))
        if not files or not all(f.proven for f in files):
            el.outcomes.append(CheckOutcome(Check.EXACT_COPY, CheckResult.FAIL,
                                            f"niveau {int(level)} : revue manuelle"))
            if any(f.cloud_better for f in files):
                el.outcomes.append(CheckOutcome(
                    Check.EXACT_COPY, CheckResult.FAIL,
                    "la version Google est de meilleure qualité : elle est gardée"))
        if item.state != CloudState.PRESENT:
            el.outcomes.append(CheckOutcome(Check.CLOUD_IDENTIFIED, CheckResult.FAIL,
                                            f"élément {item.state}"))
        excluded = not _in_range(self.cfg, item.taken_ts)
        if excluded:
            el.outcomes.append(CheckOutcome(Check.EXACT_COPY, CheckResult.FAIL,
                                            "hors des bornes de dates"))
        color, status = self._color(item, el, level, excluded)
        return ItemEvaluation(item, el, color, status)

    def _metadata_check(self, item: ItemView) -> CheckOutcome:
        if not item.url:
            return CheckOutcome(Check.METADATA_PRESERVED, CheckResult.FAIL, "pas de JSON associé")
        p = metadata_copy_path(item.account_id, item.ckey)
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return CheckOutcome(Check.METADATA_PRESERVED, CheckResult.FAIL,
                                "copie du JSON absente ou illisible")
        if not isinstance(data, dict) or str(data.get("url") or "") != item.url:
            return CheckOutcome(Check.METADATA_PRESERVED, CheckResult.FAIL,
                                "copie du JSON incohérente")
        return CheckOutcome(Check.METADATA_PRESERVED, CheckResult.PASS)

    @staticmethod
    def _color(item: ItemView, el: Eligibility, level: MatchLevel, excluded: bool,
               ) -> tuple[Color, str]:
        if item.decision == Decision.EXCLUDE or excluded or item.state != CloudState.PRESENT:
            return Color.GREY, "exclu"
        if item.files and all(f.sha256 == "" and f.best_level == MatchLevel.NONE and
                              f.size == 0 for f in item.files):
            return Color.BLUE, "en attente"
        if el.eligible_for_dry_run:
            return Color.GREEN, "éligible"
        if item.decision == Decision.PROTECT:
            return Color.RED, "protégé"
        if any(f.cloud_better and not f.proven for f in item.files):
            return Color.ORANGE, "meilleure version sur Google"
        if level in (MatchLevel.PIXELS, MatchLevel.PERCEPTUAL, MatchLevel.METADATA):
            return Color.ORANGE, "revue manuelle"
        refused = {o.check for o in el.refusals()}
        if level is MatchLevel.EXACT and refused & {Check.CLOUD_IDENTIFIED, Check.NO_AMBIGUITY,
                                                    Check.METADATA_PRESERVED} and not refused & {
                Check.EXACT_COPY, Check.ACCESSIBLE, Check.BACKUP_POLICY, Check.NOT_TEMPORARY}:
            return Color.ORANGE, "revue manuelle"
        if level is MatchLevel.NONE:
            return Color.RED, "absent en local"
        return Color.RED, "sauvegarde non vérifiée"


def _unchanged_on_disk(c: LocalCopy) -> bool:
    try:
        st = os.stat(paths.fs(c.path))
    except OSError:
        return False
    return st.st_size == c.size and st.st_mtime_ns == c.mtime_ns


@dataclass
class Revalidation:
    ok: bool
    local_sha: str
    reasons: list[str]
    devices: list[str]


def revalidate(ev: Evaluator, item: ItemView,
               sha_fn: Callable[[str], str] = hashing.sha256_file) -> Revalidation:
    """Checks 2, 3, 4 and 9 for the real cleanup: every counted copy re-hashed, no cache."""
    reasons: list[str] = []
    shas: list[str] = []
    devs: set[str] = set()
    required = ev.cfg.required_copies()
    ev.prepare(item)
    for f in item.files:
        assert_automatable(f.best_level, f.similar_proof)
        counted, _refused = ev.counted_copies(f)
        good: list[LocalCopy] = []
        for c in counted:
            try:
                digest = sha_fn(c.path)
            except OSError as exc:
                reasons.append(f"{c.path} : illisible ({exc})")
                continue
            # an exact copy has the cloud file's bytes; a near-identical one keeps its own
            if digest != c.sha256 or (not f.similar_proof and digest != f.sha256):
                reasons.append(f"{c.path} : contenu modifié depuis l'analyse")
                continue
            good.append(c)
        if ev.cfg.requires_independent_devices():
            n, _verified = independent_count([c.device for c in good],
                                             set(ev.cfg.attested_independent))
        else:
            n = len(good)
        if n < required:
            reasons.append(f"{f.name} : {n} copie(s) vérifiée(s) sur {required} exigée(s)")
        shas.append(f.sha256)
        devs.update(c.device.device_id for c in good)
    return Revalidation(not reasons and bool(item.files), ",".join(shas), reasons, sorted(devs))
