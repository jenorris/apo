"""One all-or-nothing change to several vault files (D14: links follow moves).

POSIX gives one atomic step per file (``os.replace``), not per set of files, so
a multi-note change is a small write-ahead journal:

1. **Stage.** Each new content goes to a same-directory temp, fsynced. Each
   file the change will replace, rename over or delete is hard-linked to a
   backup first, so its old bytes survive the swap (a copy where the
   filesystem has no hard links).
2. **Journal.** ``<runtime dir>/txn/<id>.json`` names every staged path and
   records ``state: prepared``, then ``applying``. The journal lives outside
   the vault, like the note locks, so git sync and the watcher never see it.
3. **Apply** the ops in order. Any failure rolls back every op already applied,
   newest first, from the backups.
4. **Finish.** Drop the backups and the journal.

A crash leaves a journal. :func:`recover` (called before every move and at
watcher start) rolls a ``prepared`` or ``applying`` journal back and finishes a
``committed`` one, so a reader never sees half a change after recovery.

Staged temps and backups are named ``.<name>.apo-txn-<id>.(new|bak)``: a dot
name with a non-note suffix, so the index, lint and git-sync filters skip them.

Callers hold :func:`atomic_io.note_write_lock` on every path for the whole
transaction. Each transaction also holds an exclusive ``flock`` on
``<id>.lock`` while it runs; :func:`recover` skips a journal whose lock is held,
so one process never rolls back another process's live change.
"""

from __future__ import annotations

import errno
import fcntl
import json
import os
import shutil
import secrets
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from apo_engine import deferred
from apo_engine.atomic_io import _fsync_parent_directory, atomic_write_text

TXN_DIRNAME = "txn"


def txn_dir() -> Path:
    return deferred.DEFERRED_DIR / TXN_DIRNAME


class TxnError(OSError):
    """A transaction failed and was rolled back (``rolled_back``) or not (crash)."""

    def __init__(self, message: str, *, rolled_back: bool, cause: BaseException | None = None):
        super().__init__(message)
        self.rolled_back = rolled_back
        self.cause = cause


@dataclass
class _Op:
    kind: str  # write | rename | delete
    target: Path  # write/delete: the file; rename: the destination
    src: Path | None = None  # rename only
    content: bytes | None = None  # write only
    temp: Path | None = None  # write: staged new bytes
    backup: Path | None = None  # hard link to the bytes this op replaces or removes

    def to_json(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "target": str(self.target),
            "src": str(self.src) if self.src else None,
            "temp": str(self.temp) if self.temp else None,
            "backup": str(self.backup) if self.backup else None,
        }

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> _Op:
        def p(key: str) -> Path | None:
            return Path(d[key]) if d.get(key) else None

        return cls(kind=d["kind"], target=Path(d["target"]), src=p("src"), temp=p("temp"), backup=p("backup"))


@dataclass
class NoteTxn:
    """Collect ops, then :meth:`commit` them as one change.

    Ops apply in the order added. For a move, add the referrer writes first, then
    the rename, then sidecar ops: rollback runs in reverse.
    """

    ops: list[_Op] = field(default_factory=list)
    id: str = field(default_factory=lambda: secrets.token_hex(8))
    _applied: int = 0

    # -- building ----------------------------------------------------------

    def write(self, path: Path, content: str | bytes) -> None:
        data = content.encode("utf-8") if isinstance(content, str) else content
        self.ops.append(_Op("write", Path(path), content=data))

    def rename(self, src: Path, dst: Path) -> None:
        self.ops.append(_Op("rename", Path(dst), src=Path(src)))

    def delete(self, path: Path) -> None:
        self.ops.append(_Op("delete", Path(path)))

    # -- running -----------------------------------------------------------

    def commit(self) -> None:
        """Apply every op or none. Raises :class:`TxnError` after a rollback."""
        if not self.ops:
            return
        lock_fd = _lock(self.id, blocking=True)
        try:
            self._commit_locked()
        finally:
            _unlock(self.id, lock_fd)

    def _commit_locked(self) -> None:
        try:
            self._stage()
        except BaseException as e:
            self._discard_staging()
            raise TxnError(f"could not stage the change: {e}", rolled_back=True, cause=e) from e
        try:
            self._journal("prepared")
        except BaseException as e:
            self._discard_staging()
            self._journal_path().unlink(missing_ok=True)
            raise TxnError(f"could not write the journal: {e}", rolled_back=True, cause=e) from e
        try:
            self._journal("applying")
            for op in self.ops:
                self._apply_one(op)
                self._applied += 1
            # Until this lands, recovery treats the change as unfinished and undoes it.
            self._journal("committed")
        except BaseException as e:
            try:
                self._rollback()
            except BaseException as rb:  # leave the journal: recover() retries
                raise TxnError(
                    f"change failed ({e}) and rollback failed ({rb}); "
                    f"journal kept at {self._journal_path()}",
                    rolled_back=False, cause=e,
                ) from e
            raise TxnError(f"change rolled back: {e}", rolled_back=True, cause=e) from e
        self._finish()

    def _staged_name(self, path: Path, suffix: str) -> Path:
        return path.parent / f".{path.name}.apo-txn-{self.id}.{suffix}"

    def _stage(self) -> None:
        for op in self.ops:
            for p in (op.target, op.src):
                if p is not None and p.is_symlink():
                    raise OSError(f"refusing to change symlink {p}")
            if op.kind == "write":
                op.target.parent.mkdir(parents=True, exist_ok=True)
                op.temp = self._staged_name(op.target, "new")
                try:
                    mode = stat.S_IMODE(op.target.stat().st_mode)
                except FileNotFoundError:
                    mode = None
                fd = os.open(op.temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_CLOEXEC", 0), 0o666)
                with os.fdopen(fd, "wb") as fh:
                    if mode is not None:
                        os.fchmod(fh.fileno(), mode)
                    fh.write(op.content or b"")
                    fh.flush()
                    os.fsync(fh.fileno())
            elif op.kind == "rename":
                if op.src is None or not op.src.exists():
                    raise FileNotFoundError(f"rename source missing: {op.src}")
                op.target.parent.mkdir(parents=True, exist_ok=True)
            # Back up what this op replaces or removes. A file written earlier in
            # this same transaction already has a backup of its original bytes.
            if op.target.exists() and not self._has_backup_for(op.target, before=op):
                op.backup = self._staged_name(op.target, "bak")
                _backup(op.target, op.backup)
        for parent in {op.target.parent for op in self.ops}:
            _fsync_parent_directory(parent)

    def _has_backup_for(self, path: Path, *, before: _Op) -> bool:
        for op in self.ops:
            if op is before:
                return False
            if op.backup is not None and op.target == path:
                return True
        return False

    def _apply_one(self, op: _Op) -> None:
        if op.kind == "write":
            assert op.temp is not None
            os.replace(op.temp, op.target)
        elif op.kind == "rename":
            assert op.src is not None
            os.replace(op.src, op.target)
            _fsync_parent_directory(op.src.parent)
        elif op.kind == "delete":
            op.target.unlink(missing_ok=True)
        _fsync_parent_directory(op.target.parent)

    def _rollback(self) -> None:
        for op in reversed(self.ops[: self._applied + 1]):
            _undo(op)
        self._discard_staging()
        self._journal_path().unlink(missing_ok=True)

    def _discard_staging(self) -> None:
        for op in self.ops:
            for p in (op.temp, op.backup):
                if p is not None:
                    p.unlink(missing_ok=True)

    def _finish(self) -> None:
        self._discard_staging()
        self._journal_path().unlink(missing_ok=True)
        _fsync_parent_directory(txn_dir())

    def _journal_path(self) -> Path:
        return txn_dir() / f"{self.id}.json"

    def _journal(self, state: str) -> None:
        txn_dir().mkdir(parents=True, exist_ok=True)
        doc = {"id": self.id, "state": state, "applied": self._applied, "ops": [o.to_json() for o in self.ops]}
        atomic_write_text(self._journal_path(), json.dumps(doc, indent=1))


_NO_HARDLINK = {errno.EPERM, errno.EXDEV, errno.EMLINK, errno.ENOSYS,
                getattr(errno, "ENOTSUP", errno.EPERM), getattr(errno, "EOPNOTSUPP", errno.EPERM)}


def _backup(src: Path, dst: Path) -> None:
    """Keep ``src``'s current bytes at ``dst``: a hard link, or a durable copy where
    the filesystem has none (exFAT, some network and sync mounts)."""
    try:
        os.link(src, dst)
        return
    except OSError as e:
        if e.errno not in _NO_HARDLINK:
            raise
    shutil.copy2(src, dst)
    fd = os.open(dst, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _undo(op: _Op) -> None:
    """Undo one op. Idempotent, so recovery may run it on an op that never applied."""
    if op.kind == "write":
        if op.backup is not None and op.backup.exists():
            os.replace(op.backup, op.target)
        elif op.backup is None and op.temp is not None and not op.temp.exists():
            # A new file this op created (its temp is gone because it was applied).
            op.target.unlink(missing_ok=True)
    elif op.kind == "rename":
        assert op.src is not None
        if op.target.exists() and not op.src.exists():
            os.replace(op.target, op.src)
        if op.backup is not None and op.backup.exists():
            os.replace(op.backup, op.target)
    elif op.kind == "delete":
        if op.backup is not None and op.backup.exists():
            os.replace(op.backup, op.target)
    _fsync_parent_directory(op.target.parent)


def _lock(txn_id: str, *, blocking: bool) -> int | None:
    """Exclusive flock on ``<id>.lock``; None when ``blocking=False`` and another holder has it."""
    d = txn_dir()
    d.mkdir(parents=True, exist_ok=True)
    fd = os.open(d / f"{txn_id}.lock", os.O_RDWR | os.O_CREAT | getattr(os, "O_CLOEXEC", 0), 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        if blocking:
            raise
        return None
    return fd


def _unlock(txn_id: str, fd: int | None) -> None:
    if fd is None:
        return
    try:
        (txn_dir() / f"{txn_id}.lock").unlink(missing_ok=True)
    finally:
        os.close(fd)


def recover() -> list[dict[str, Any]]:
    """Roll back interrupted transactions; finish committed ones. Returns one row per journal.

    A journal whose transaction still holds its lock is live and is skipped.
    """
    d = txn_dir()
    if not d.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for path in sorted(d.glob("*.json")):
        fd = _lock(path.stem, blocking=False)
        if fd is None:
            continue  # a live transaction in this or another process
        try:
            out.append(_recover_one(path))
        finally:
            _unlock(path.stem, fd)
    return out


def _recover_one(path: Path) -> dict[str, Any]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        ops = [_Op.from_json(o) for o in doc.get("ops") or []]
        state = str(doc.get("state") or "")
    except FileNotFoundError:
        return {"journal": str(path), "state": "gone", "action": "none"}
    except (OSError, ValueError, KeyError) as e:
        return {"journal": str(path), "error": f"unreadable journal: {e}"}
    try:
        if state == "committed":
            action = "finished"
        else:  # prepared / applying: nothing or part applied — undo all of it
            for op in reversed(ops):
                _undo(op)
            action = "rolled_back"
        for op in ops:
            for p in (op.temp, op.backup):
                if p is not None:
                    p.unlink(missing_ok=True)
        path.unlink(missing_ok=True)
        return {"journal": str(path), "state": state, "action": action}
    except OSError as e:
        return {"journal": str(path), "state": state, "error": str(e)}
