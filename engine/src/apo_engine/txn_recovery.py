"""Recover note transactions a crash interrupted (journals written by :mod:`note_txn`).

Recovery takes the note locks for the journal's paths, and undoes an op only when the
file still holds the bytes the journal says the op (or the state before it) left there.
A file someone changed after the crash is kept as it is and reported under ``kept``; the
pre-crash bytes it would have been reset to are saved in ``<runtime dir>/txn/kept/``.
"""

from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path
from typing import Any

from apo_engine import note_txn
from apo_engine.atomic_io import note_write_lock

log = logging.getLogger(__name__)


def _changed_since(op: note_txn._Op) -> bool:
    """True when undoing ``op`` would overwrite, remove or resurrect something changed after the crash.

    The op's target must hold what the op wrote (applied) or what was there before
    (not applied). A journal from before hashes were recorded has nothing to compare.
    """
    now = note_txn._sha(op.target)
    if op.kind == "rename":
        assert op.src is not None
        if op.new_sha is None or (now is not None and not op.src.exists()):
            return False  # moving the file back keeps whatever it holds now
        return now != op.old_sha
    if op.kind == "write" and op.new_sha is None:
        return False
    if op.kind == "delete" and op.old_sha is None:
        return False
    return now not in (op.old_sha, op.new_sha)


def _keep_backup(txn_id: str, op: note_txn._Op) -> None:
    """Save the pre-crash bytes of a target recovery left alone, outside the vault."""
    if op.backup is None or not op.backup.exists():
        return
    if op.old_sha is not None and note_txn._sha(op.backup) != op.old_sha:
        return  # a hard link to a file since edited in place: it holds the edit, not the old bytes
    d = note_txn.txn_dir() / "kept"
    d.mkdir(parents=True, exist_ok=True)
    shutil.copy2(op.backup, d / f"{txn_id}-{op.target.name}")


def recover() -> list[dict[str, Any]]:
    """Roll back interrupted transactions; finish committed ones. Returns one row per journal.

    A journal whose transaction still holds its lock is live and is skipped. Takes the
    note locks for each journal's paths, so call it before locking notes (or while
    holding them all, as git sync does). ``kept`` in a row lists files changed since the
    crash, which stay as they are.
    """
    d = note_txn.txn_dir()
    if not d.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for path in sorted(d.glob("*.json")):
        fd = note_txn._lock(path.stem, blocking=False)
        if fd is None:
            continue  # a live transaction in this or another process
        # Its owner is gone (it held this lock before the journal existed), so no one
        # who holds these note locks can be waiting for this transaction.
        try:
            with note_write_lock(*_journal_paths(path)):
                out.append(_recover_one(path))
        finally:
            note_txn._unlock(path.stem, fd)
    return out


def _journal_paths(path: Path) -> list[Path]:
    """Every file the journal's ops touch ([] when it cannot be read)."""
    try:
        ops = json.loads(path.read_text(encoding="utf-8")).get("ops") or []
        return [Path(o[k]) for o in ops for k in ("target", "src") if o.get(k)]
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        return []


def _recover_one(path: Path) -> dict[str, Any]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        ops = [note_txn._Op.from_json(o) for o in doc.get("ops") or []]
        state = str(doc.get("state") or "")
    except FileNotFoundError:
        return {"journal": str(path), "state": "gone", "action": "none"}
    except (OSError, ValueError, KeyError) as e:
        return {"journal": str(path), "error": f"unreadable journal: {e}"}
    kept: list[str] = []
    try:
        if state == "committed":
            action = "finished"
        else:  # prepared / applying: nothing or part applied — undo all of it
            for op in reversed(ops):
                if _changed_since(op):
                    _keep_backup(path.stem, op)
                    kept.append(str(op.target))
                else:
                    note_txn._undo(op)
            action = "rolled_back"
        for op in ops:
            for p in (op.temp, op.backup):
                if p is not None:
                    p.unlink(missing_ok=True)
        path.unlink(missing_ok=True)
        if kept:  # a reply names only notes its caller may read, so the log keeps the full list
            log.warning("%s: rolled back, but kept notes changed since: %s", path.name, ", ".join(kept))
        row = {"journal": str(path), "state": state, "action": action}
        return {**row, "kept": kept} if kept else row
    except OSError as e:
        return {"journal": str(path), "state": state, "error": str(e)}


def _other_vault_note(path: str) -> str | None:
    """``vault:rel`` of a note outside the caller's vault, or None when they may not read it."""
    from apo_engine.ops_common import visible_roots

    for vid, root in (visible_roots() or {}).items():
        if Path(path).is_relative_to(root):
            return f"{vid}:{Path(path).relative_to(root).as_posix()}"
    return None


def recovery_reply(rows: list[dict[str, Any]], root: Path) -> tuple[int, str | None]:
    """``(recovered count, warning or None)`` for the reply of the write that ran :func:`recover`."""
    done = [r for r in rows if r.get("action") in ("rolled_back", "finished")]
    kept = []
    for p in (k for r in done for k in r.get("kept") or []):
        try:
            kept.append(Path(p).relative_to(root).as_posix())
        except ValueError:
            if (name := _other_vault_note(p)) is not None:
                kept.append(name)
    if not kept:
        return len(done), None
    return len(done), (
        f"an earlier interrupted change was rolled back, but {', '.join(kept)} changed after it and was "
        "kept as is: check its links"
    )
