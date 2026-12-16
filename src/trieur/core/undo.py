"""Reverse the completed moves of a run from its manifest, never overwriting.

For each manifest entry, newest first: the destination must still exist with the
recorded SHA-256 and the original location must be free; the file is then moved
back with the same verified procedure. Directories created by the run are removed
only if empty. Running undo twice is harmless: restored files are recognised.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from trieur.core import fsops, paths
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
from trieur.core.executor import ExecutionRefused, ExecutionResult
from trieur.core.fsops import DestinationExists, SafetyError, VerificationProof
from trieur.core.models import JournalState, Mode, RunState
from trieur.core.reports import Manifest
from trieur.core.store import Store


def undo_run(store: Store, original_run: str, undo_run_id: str, token: ControlToken,
             sink: EventSink, report_dir: Path) -> ExecutionResult:
    run = store.get_run(original_run)
    if run is None:
        raise ExecutionRefused("Exécution inconnue")
    if run.mode != Mode.MOVE:
        raise ExecutionRefused("Seuls les déplacements peuvent être annulés")
    source = Manifest(Path(run.report_dir) / "manifest.jsonl")
    entries = source.entries()
    unique: dict[int, dict[str, Any]] = {}
    for e in entries:
        if e.get("type") == "file" and e.get("action") == "move":
            unique.pop(int(e["item_id"]), None)
            unique[int(e["item_id"])] = e  # keep the last entry, in completion order
    files = list(unique.values())
    dirs = [e["path"] for e in entries if e.get("type") == "dir"]
    own = Manifest(report_dir / "manifest.jsonl")
    result = ExecutionResult(undo_run_id, RunState.RUNNING, report_dir=str(report_dir))
    progress = Progress(sink, Phase.UNDO, total=len(files),
                        bytes_total=sum(int(e.get("size", 0)) for e in files))
    sink(PhaseEvent(Phase.UNDO, "Annulation du déplacement"))

    def journal(item_id: int, state: JournalState, **kw: Any) -> None:
        store.journal_set(undo_run_id, item_id, state, **kw)
        fsops.fault(f"undo_{state.value}", str(item_id))

    def skip(e: dict[str, Any], msg: str, failed: bool = True) -> None:
        journal(int(e["item_id"]), JournalState.FAILED if failed else JournalState.DONE,
                src=e["dst"], dst=e["src"], error=msg)
        if failed:
            result.failed += 1
        else:
            result.skipped += 1
        sink(ItemEvent(int(e["item_id"]), e["dst"], "failed" if failed else "skipped", msg))
        if failed:
            sink(LogEvent("warning", msg, e["dst"]))

    def mkdir(path: str) -> None:
        store.add_run_dir(undo_run_id, path)
        own.append({"type": "dir", "path": path})

    try:
        for e in reversed(files):
            token.checkpoint()
            item_id = int(e["item_id"])
            back, here, digest = e["src"], e["dst"], e["sha256"]
            size = int(e.get("size", 0))
            here_exists, back_exists = fsops.exists(here), fsops.exists(back)
            if not here_exists:
                if back_exists and fsops.sha256_of(back) == digest:
                    skip(e, "Déjà restauré", failed=False)
                else:
                    skip(e, "Fichier absent de la destination : ignoré")
                progress.advance(1, size, here)
                continue
            if back_exists:
                if os.path.samefile(paths.fs(back), paths.fs(here)):
                    # interrupted no-replace rename: keep the original name, drop the copy
                    journal(item_id, JournalState.COPIED_VERIFIED, src=here, dst=back,
                            src_hash=digest, dst_hash=digest)
                    _drop(store, undo_run_id, item_id, here, back, digest, size)
                    result.done += 1
                    progress.advance(1, size, here)
                    continue
                skip(e, "L'emplacement d'origine est occupé : rien n'est écrasé")
                progress.advance(1, size, here)
                continue
            if fsops.sha256_of(here) != digest:
                skip(e, "Fichier modifié en destination depuis le déplacement : ignoré")
                progress.advance(1, size, here)
                continue
            try:
                fsops.ensure_dir(os.path.dirname(back), mkdir)
                if fsops.same_volume(here, os.path.dirname(back)):
                    journal(item_id, JournalState.MOVING, src=here, dst=back, src_hash=digest)
                    fsops.move_same_volume(here, back)
                else:
                    temp = fsops.temp_name(back)
                    journal(item_id, JournalState.COPYING, src=here, dst=back, temp=temp)
                    res = fsops.copy_to_temp_verified(here, temp)
                    if res.src_hash != digest:
                        fsops.remove_temp(temp)
                        raise SafetyError("contenu différent du manifeste")
                    fsops.rename_no_replace(temp, back)
                    journal(item_id, JournalState.COPIED_VERIFIED, src_hash=digest,
                            dst_hash=res.dst_hash)
                    _drop(store, undo_run_id, item_id, here, back, digest, size)
            except DestinationExists:
                skip(e, "L'emplacement d'origine est apparu entre-temps : rien n'est écrasé")
                progress.advance(1, size, here)
                continue
            except (OSError, SafetyError) as exc:
                skip(e, f"Erreur : {exc}")
                progress.advance(1, size, here)
                continue
            journal(item_id, JournalState.DONE, src_hash=digest, dst_hash=digest)
            own.append({"type": "file", "item_id": item_id, "action": "restore", "src": here,
                        "dst": back, "size": size, "sha256": digest})
            result.done += 1
            result.bytes_done += size
            sink(ItemEvent(item_id, here, "done"))
            progress.advance(1, size, here)
    except Cancelled:
        result.state = RunState.CANCELLED
        return result
    for d in sorted(set(dirs), key=lambda p: (-len(p), p)):
        fsops.remove_empty_dir(d)
    result.state = RunState.COMPLETED
    return result


def _drop(store: Store, run_id: str, item_id: int, here: str, back: str, digest: str,
          size: int) -> None:
    st = os.stat(paths.fs(here))
    proof = VerificationProof(here, back, digest, digest, size, st.st_mtime_ns,
                              f"{run_id}/{item_id}")

    def confirms(p: VerificationProof) -> bool:
        row = store.journal_get(run_id, item_id)
        return (row is not None and row["state"] == JournalState.COPIED_VERIFIED.value
                and row["dst_hash"] == p.dst_hash)

    fsops.delete_verified_source(proof, confirms)
