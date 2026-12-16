"""Verified copy / move of a frozen plan, with a durable journal and resume.

Invariant: at any instant, including after a power cut, every original source file
exists intact at its original place or at its verified destination.

Journal states (written durably *before* the matching action):

PLANNED -> COPYING -> COPIED_VERIFIED -> DONE   (copy, or move across volumes)
PLANNED -> MOVING -> DONE                       (move on the same volume)
any     -> FAILED                               (error recorded, source untouched)
"""

from __future__ import annotations

import errno
import os
from dataclasses import dataclass, field
from pathlib import Path, PurePath
from typing import Any

from trieur.core import fsops, paths
from trieur.core.config import Config
from trieur.core.events import (
    Cancelled,
    ControlToken,
    EventSink,
    ItemEvent,
    LogEvent,
    Phase,
    PhaseEvent,
    Progress,
)
from trieur.core.fsops import (
    DestinationExists,
    SafetyError,
    VerificationError,
    VerificationProof,
)
from trieur.core.models import ItemStatus, JournalState, Mode, RunState
from trieur.core.reports import Manifest
from trieur.core.scanner import ExclusionRules
from trieur.core.store import Store


class ExecutionRefused(Exception):
    """The execution cannot start (outdated plan, wrong mode, not enough space…)."""


class PlanOutdated(ExecutionRefused):
    pass


class InsufficientSpace(ExecutionRefused):
    pass


@dataclass
class ExecutionResult:
    run_id: str
    state: RunState
    done: int = 0
    skipped: int = 0
    failed: int = 0
    modified: int = 0
    bytes_done: int = 0
    report_dir: str = ""
    messages: list[str] = field(default_factory=list)

    def totals(self) -> dict[str, int]:
        return {"done": self.done, "skipped": self.skipped, "failed": self.failed,
                "modified": self.modified, "bytes_done": self.bytes_done}


def volume_root(path: str) -> str:
    """Drive or share root of ``path`` (``D:\\``, ``\\\\server\\share\\``), else ``""``."""
    return PurePath(path).anchor if os.name == "nt" else ""


def required_space(store: Store, run_id: str, mode: Mode, destination: str) -> int:
    total = 0
    for r in store.conn.execute(
            "SELECT path, size FROM plan_items WHERE run_id=? AND "
            "action IN ('transfer','transfer_duplicate')", (run_id,)):
        if mode == Mode.MOVE and fsops.same_volume(r["path"], destination):
            continue
        total += r["size"]
    return total


def check_free_space(store: Store, run_id: str, mode: Mode, cfg: Config) -> tuple[int, int]:
    need = required_space(store, run_id, mode, cfg.destination)
    if need == 0:
        return 0, fsops.free_space(cfg.destination)
    margin = max(int(need * cfg.free_space_margin_ratio), cfg.free_space_margin_bytes)
    free = fsops.free_space(cfg.destination)
    if free < need + margin:
        raise InsufficientSpace(
            f"Espace insuffisant : {need} octets nécessaires (+ marge {margin}), "
            f"{free} octets libres.")
    return need, free


class Executor:
    def __init__(self, store: Store, run_id: str, cfg: Config, mode: Mode,
                 token: ControlToken, sink: EventSink, report_dir: Path):
        self.store = store
        self.run_id = run_id
        self.cfg = cfg
        self.mode = mode
        self.token = token
        self.sink = sink
        self.manifest = Manifest(report_dir / "manifest.jsonl")
        self.rules = ExclusionRules.build(cfg.excluded_dirs, cfg.exclude_patterns)
        self.result = ExecutionResult(run_id, RunState.RUNNING, report_dir=str(report_dir))

    # ------------------------------------------------------------------ journal helpers
    def _journal(self, item_id: int, state: JournalState, **kw: Any) -> None:
        self.store.journal_set(self.run_id, item_id, state, **kw)
        fsops.fault(f"journal_{state.value}", str(item_id))

    def _confirms(self, item_id: int) -> Any:
        def check(proof: VerificationProof) -> bool:
            row = self.store.journal_get(self.run_id, item_id)
            return (row is not None and row["state"] == JournalState.COPIED_VERIFIED.value
                    and row["src_hash"] == proof.src_hash and row["dst_hash"] == proof.dst_hash
                    and paths.key(row["dst"]) == paths.key(proof.dst))
        return check

    def _mkdir(self, path: str) -> None:
        self.store.add_run_dir(self.run_id, path)
        self.manifest.append({"type": "dir", "path": path})

    def _item_status(self, item_id: int, status: ItemStatus, error: str = "") -> None:
        self.store.update_items(self.run_id, [(item_id, {"status": status.value,
                                                         "error": error})])

    def _complete(self, item: Any, src_hash: str, dst_hash: str, how: str) -> None:
        # Manifest first: a crash between the two lines repeats the entry on resume
        # (readers keep one entry per item), it never loses it.
        self.manifest.append({
            "type": "file", "item_id": item["item_id"], "action": how, "src": item["path"],
            "dst": item["dest_path"], "size": item["size"], "sha256": dst_hash,
            "mtime_ns": item["mtime_ns"]})
        self._journal(item["item_id"], JournalState.DONE, src_hash=src_hash, dst_hash=dst_hash)
        self._item_status(item["item_id"], ItemStatus.DONE)
        self.result.done += 1
        self.result.bytes_done += item["size"]
        self.sink(ItemEvent(item["item_id"], item["path"], "done"))

    def _fail(self, item: Any, message: str, status: ItemStatus = ItemStatus.FAILED) -> None:
        self._journal(item["item_id"], JournalState.FAILED, error=message)
        self._item_status(item["item_id"], status, message)
        if status == ItemStatus.MODIFIED:
            self.result.modified += 1
        else:
            self.result.failed += 1
        self.sink(ItemEvent(item["item_id"], item["path"], status.value, message))
        self.sink(LogEvent("error", message, item["path"]))

    def _skip(self, item: Any, message: str) -> None:
        self._journal(item["item_id"], JournalState.DONE, error=message)
        self._item_status(item["item_id"], ItemStatus.SKIPPED, message)
        self.result.skipped += 1
        self.sink(ItemEvent(item["item_id"], item["path"], "skipped", message))

    # ------------------------------------------------------------------ main loop
    def items(self) -> list[Any]:
        return list(self.store.conn.execute(
            "SELECT * FROM plan_items WHERE run_id=? AND action IN "
            "('transfer','transfer_duplicate') ORDER BY item_id", (self.run_id,)))

    def seed_journal(self) -> None:
        with self.store.tx() as tx:
            tx.execute(
                "INSERT OR IGNORE INTO journal(run_id,item_id,state,src,dst,size,mtime_ns,updated) "
                "SELECT run_id,item_id,'PLANNED',path,dest_path,size,mtime_ns,datetime('now') "
                "FROM plan_items WHERE run_id=? AND action IN ('transfer','transfer_duplicate')",
                (self.run_id,))

    def run(self, retry_failed: bool = False) -> ExecutionResult:
        items = self.items()
        total_bytes = sum(i["size"] for i in items)
        progress = Progress(self.sink, Phase.EXECUTE, total=len(items), bytes_total=total_bytes)
        self.sink(PhaseEvent(Phase.EXECUTE, "Exécution"))
        try:
            for item in items:
                self.token.checkpoint()
                j = self.store.journal_get(self.run_id, item["item_id"])
                state = JournalState(j["state"]) if j else JournalState.PLANNED
                if state == JournalState.DONE or (state == JournalState.FAILED
                                                  and not retry_failed):
                    progress.advance(1, item["size"], item["path"])
                    continue
                if state != JournalState.PLANNED:
                    self.recover_item(item, j)
                    j = self.store.journal_get(self.run_id, item["item_id"])
                    state = JournalState(j["state"]) if j else JournalState.PLANNED
                    if state not in (JournalState.PLANNED, JournalState.FAILED):
                        progress.advance(1, item["size"], item["path"])
                        continue
                try:
                    self.process(item)
                except OSError as exc:
                    lost = self._lost_volume(item["path"])
                    if lost:
                        # Leave the journal as it is: recovery finishes or rolls back
                        # this item when the run is resumed with the drive back.
                        self.result.messages.append(
                            f"Lecteur inaccessible ({lost}) : exécution interrompue. "
                            "Rebranchez-le puis reprenez l'exécution.")
                        self.result.state = RunState.INTERRUPTED
                        return self.result
                    self._fail(item, f"Erreur système : {exc.strerror or exc}")
                    if exc.errno == errno.ENOSPC:
                        self.result.messages.append("Disque plein : exécution interrompue.")
                        self.result.state = RunState.INTERRUPTED
                        return self.result
                except SafetyError as exc:
                    self._fail(item, str(exc))
                progress.advance(1, item["size"], item["path"])
        except Cancelled:
            self.result.state = RunState.CANCELLED
            return self.result
        self.result.state = RunState.COMPLETED
        return self.result

    def _lost_volume(self, src: str) -> str | None:
        """The drive (source or destination) that has disappeared, if any."""
        for path in (self.cfg.destination, src):
            anchor = volume_root(path)
            if anchor and not os.path.exists(anchor):
                return anchor
        return None

    def process(self, item: Any) -> None:
        src: str = item["path"]
        dst: str = item["dest_path"]
        item_id: int = item["item_id"]
        if not dst or not paths.is_within(dst, self.cfg.destination):
            self._fail(item, "Destination hors du dossier de destination")
            return
        if self.rules.dir_excluded(os.path.dirname(src), os.path.basename(
                os.path.dirname(src))) or (not self.cfg.in_place
                                           and paths.is_within(src, self.cfg.destination)):
            self._fail(item, "Fichier situé dans un dossier exclu")
            return
        try:
            st = os.stat(paths.fs(src))
        except FileNotFoundError:
            self._fail(item, "Source introuvable")
            return
        if st.st_size != item["size"] or st.st_mtime_ns != item["mtime_ns"]:
            self._fail(item, "Fichier modifié depuis l'aperçu", ItemStatus.MODIFIED)
            return
        if fsops.exists(dst):
            digest = fsops.sha256_of(src)
            if os.path.isfile(paths.fs(dst)) and fsops.sha256_of(dst) == digest:
                self._skip(item, "Déjà présent en destination (identique)")
            else:
                self._fail(item, "La destination existe déjà : aucun écrasement")
            return
        fsops.ensure_dir(os.path.dirname(dst), self._mkdir)
        if self.mode == Mode.MOVE and fsops.same_volume(src, os.path.dirname(dst)):
            digest = item["sha256"] or fsops.sha256_of(src)
            self._journal(item_id, JournalState.MOVING, src=src, dst=dst, src_hash=digest)
            try:
                fsops.move_same_volume(src, dst)
            except DestinationExists:
                self._fail(item, "La destination existe déjà : aucun écrasement")
                return
            self._complete(item, digest, digest, "move")
            return
        temp = fsops.temp_name(dst)
        if fsops.exists(temp):
            self._fail(item, f"Fichier temporaire inattendu : {temp}")
            return
        self._journal(item_id, JournalState.COPYING, src=src, dst=dst, temp=temp)
        try:
            res = fsops.copy_to_temp_verified(
                src, temp, progress=lambda _n: self.token.wait_while_paused())
        except VerificationError as exc:
            self._fail(item, f"Vérification échouée : {exc}")
            return
        fsops.fault("before_finalize", temp)
        try:
            fsops.rename_no_replace(temp, dst)
        except DestinationExists:
            fsops.remove_temp(temp)
            self._fail(item, "La destination est apparue entre-temps : aucun écrasement")
            return
        self._journal(item_id, JournalState.COPIED_VERIFIED, src_hash=res.src_hash,
                      dst_hash=res.dst_hash)
        if self.mode == Mode.COPY:
            self._complete(item, res.src_hash, res.dst_hash, "copy")
            return
        self._delete_source(item, res.src_hash, res.dst_hash, rehash=False)

    def _delete_source(self, item: Any, src_hash: str, dst_hash: str, rehash: bool) -> None:
        ref = f"{self.run_id}/{item['item_id']}"
        proof = VerificationProof(item["path"], item["dest_path"], src_hash, dst_hash,
                                  item["size"], item["mtime_ns"], ref)
        try:
            fsops.delete_verified_source(proof, self._confirms(item["item_id"]), rehash)
        except (OSError, SafetyError) as exc:
            msg = exc.strerror if isinstance(exc, OSError) and exc.strerror else str(exc)
            self._fail(item, f"Copie vérifiée en place, source conservée : {msg}")
            return
        self._complete(item, src_hash, dst_hash, "move")

    # ------------------------------------------------------------------ recovery
    def recover_item(self, item: Any, j: Any) -> None:
        """Bring an interrupted item back to a consistent journal state."""
        state = JournalState(j["state"])
        src, dst = item["path"], item["dest_path"]
        if state == JournalState.COPYING:
            temp = j["temp"] or fsops.temp_name(dst)
            if fsops.exists(temp):
                fsops.remove_temp(temp)
            if fsops.exists(dst) and fsops.exists(src):
                h_src = fsops.sha256_of(src)
                if fsops.sha256_of(dst) == h_src:
                    self._journal(item["item_id"], JournalState.COPIED_VERIFIED,
                                  src_hash=h_src, dst_hash=h_src)
                    state = JournalState.COPIED_VERIFIED
                else:
                    self._fail(item, "La destination existe déjà : aucun écrasement")
                    return
            else:
                self._journal(item["item_id"], JournalState.PLANNED, temp="")
                return
        if state == JournalState.MOVING:
            src_exists, dst_exists = fsops.exists(src), fsops.exists(dst)
            if dst_exists and not src_exists:
                h = fsops.sha256_of(dst)
                if not j["src_hash"] or h == j["src_hash"]:
                    self._complete(item, j["src_hash"] or h, h, "move")
                else:
                    self._fail(item, "Contenu inattendu en destination")
                return
            if dst_exists and src_exists:
                if os.path.samefile(paths.fs(src), paths.fs(dst)):
                    h = j["src_hash"] or fsops.sha256_of(dst)
                    self._journal(item["item_id"], JournalState.COPIED_VERIFIED, src_hash=h,
                                  dst_hash=h)
                    self._delete_source(item, h, h, rehash=False)
                else:
                    self._fail(item, "La destination existe déjà : aucun écrasement")
                return
            self._journal(item["item_id"], JournalState.PLANNED)
            return
        if state == JournalState.COPIED_VERIFIED:
            j = self.store.journal_get(self.run_id, item["item_id"])
            if self.mode == Mode.COPY or not fsops.exists(src):
                if fsops.exists(dst):
                    self._complete(item, j["src_hash"], j["dst_hash"], self.mode.value)
                else:
                    self._fail(item, "Copie vérifiée introuvable en destination")
                return
            self._delete_source(item, j["src_hash"], j["dst_hash"], rehash=True)


def close_run(store: Store, run_id: str) -> int:
    """Close an unfinished run without touching user files; drop journaled temp files."""
    removed = 0
    for j in store.journal_rows(run_id):
        if j["state"] == JournalState.COPYING.value and j["temp"]:
            if fsops.exists(j["temp"]):
                fsops.remove_temp(j["temp"])
                removed += 1
            store.journal_set(run_id, j["item_id"], JournalState.FAILED,
                              error="Exécution clôturée avant la fin")
    store.set_run_state(run_id, RunState.CLOSED)
    return removed
