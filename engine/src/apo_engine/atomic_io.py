"""Durable same-directory atomic file replacement."""

from __future__ import annotations

import contextlib
import errno
import fcntl
import hashlib
import os
import secrets
import stat
import threading
import time
import unicodedata
from collections.abc import Callable, Iterator
from pathlib import Path

from apo_engine import deferred


_UNSUPPORTED_FSYNC_ERRNOS = {
    errno.EINVAL,
    getattr(errno, "ENOTSUP", errno.EINVAL),
    getattr(errno, "EOPNOTSUPP", errno.EINVAL),
}


def _create_temp(path: Path) -> tuple[int, Path]:
    """Create a same-directory temp with ordinary umask-masked file mode."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    flags |= getattr(os, "O_CLOEXEC", 0)
    for _ in range(100):
        candidate = path.parent / f".{path.name}.{secrets.token_hex(8)}.tmp"
        try:
            return os.open(candidate, flags, 0o666), candidate
        except FileExistsError:
            continue
    raise FileExistsError(f"could not allocate temporary file for {path}")


def _fsync_parent_directory(parent: Path) -> None:
    """Persist the directory entry on POSIX filesystems that support it."""
    if os.name != "posix":
        return
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    try:
        fd = os.open(parent, flags)
    except OSError as exc:
        if exc.errno in _UNSUPPORTED_FSYNC_ERRNOS or isinstance(exc, PermissionError):
            return
        raise
    try:
        try:
            os.fsync(fd)
        except OSError as exc:
            if exc.errno not in _UNSUPPORTED_FSYNC_ERRNOS:
                raise
    finally:
        os.close(fd)


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write bytes durably, then atomically replace ``path``."""
    path = Path(path)
    if path.is_symlink():
        raise OSError(errno.EPERM, f"refusing to replace symlink {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        mode = None
    temp_path: Path | None = None
    try:
        fd, temp_path = _create_temp(path)
        with os.fdopen(fd, "wb") as temp:
            if mode is not None:
                os.fchmod(temp.fileno(), mode)
            temp.write(data)
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(temp_path, path)
        temp_path = None
        _fsync_parent_directory(path.parent)
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink()
            except FileNotFoundError:
                pass


def atomic_write_text(path: Path, content: str, *, encoding: str = "utf-8") -> None:
    """Encode text and replace ``path`` with :func:`atomic_write_bytes`."""
    atomic_write_bytes(path, content.encode(encoding))


# --- note write lock -------------------------------------------------------
#
# A note write is stat -> read -> compute -> atomic replace. ``os.replace``
# swaps the inode, so the note file itself cannot carry a lock. The lock lives
# in a sidecar file outside the vault (``<runtime dir>/note-locks``): a lock
# file inside the vault would show up in git sync and the watcher.
#
# The path is hashed into ``_LOCK_STRIPES`` fixed lock files. This keeps the
# lock directory bounded, and the key is NFC + casefolded so two spellings of
# one file on a case/normalization-insensitive filesystem share a lock. Two
# different notes can share a stripe. That costs a little concurrency and never
# correctness.
#
# ``all_notes_lock`` (every git-sync step) and a large ``edit_notes`` batch hold
# one descriptor per stripe, so the count must stay far below the default soft
# limit of 256 open files that launchd and many shells give a process.
#
# Every process must agree on the count. 0.45.2 and older use 256, and no scheme with
# fewer descriptors can exclude them from ``all_notes_lock``, so UPGRADING.md says to
# stop all Apo processes before starting a new version. Changing it again needs the same.
_LOCK_STRIPES = 64
_held = threading.local()


def _stripe_for(path: Path) -> int:
    key = unicodedata.normalize("NFC", str(path)).casefold()
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") % _LOCK_STRIPES


class NoteLockTimeout(TimeoutError):
    """A bounded wait for note locks ran out; nothing was locked or written."""


class NoteLockUnavailable(NoteLockTimeout):
    """A lock file could not be opened (too many open files, unwritable runtime dir).

    Nothing was locked or written. A subclass of :class:`NoteLockTimeout`, so callers
    that skip or retry on a busy note (git sync, bulk fixes) treat it the same way.
    """


def _env_seconds(name: str, default: float) -> float:
    try:
        return max(0.0, float(os.environ.get(name, "") or default))
    except ValueError:
        return default


# Bulk writers (lint_fix, hygiene, okf fix/linkify, contract migrate) wait this
# long per note for an agent's write to finish, then skip the note as busy.
BULK_LOCK_WAIT_S = _env_seconds("APO_NOTE_LOCK_WAIT_S", 10.0)
# Git sync waits this long for in-flight note writes before a work-tree step
# (merge, rebase, commit); on timeout it skips this cycle and retries.
SYNC_LOCK_WAIT_S = _env_seconds("APO_SYNC_LOCK_WAIT_S", 30.0)
_POLL_S = 0.02


@contextlib.contextmanager
def note_write_lock(*paths: Path, timeout: float | None = None) -> Iterator[None]:
    """Hold an exclusive ``fcntl.flock`` for the canonical note ``paths``.

    Pass already-resolved paths. Take the lock before the stat that feeds an
    ``expected_modified`` check and release it after the replace/unlink, so a
    concurrent writer sees the new mtime and returns ``stale_write``.

    Several paths (move) lock in sorted stripe order, so two movers cannot
    deadlock. ``flock`` conflicts between separate open file descriptions even
    inside one process, so threads exclude each other. A stripe this thread
    already holds is not locked again, because a second descriptor would
    deadlock against the first.

    ``timeout=None`` waits as long as it takes (agent writes). A number bounds
    the wait: when it runs out every stripe taken so far is released and
    :class:`NoteLockTimeout` is raised, so the caller can skip or retry.
    """
    with _stripes_lock(sorted({_stripe_for(Path(p)) for p in paths}), timeout=timeout):
        yield


@contextlib.contextmanager
def all_notes_lock(*, timeout: float | None = None) -> Iterator[None]:
    """Every note stripe at once: no note write, move or transaction runs meanwhile.

    For steps that change arbitrary vault files outside the ops layer (git
    merge, rebase, commit). Same sorted order as :func:`note_write_lock`, so it
    cannot deadlock against note writers. Machine-wide: keep it short.
    """
    with _stripes_lock(list(range(_LOCK_STRIPES)), timeout=timeout):
        yield


@contextlib.contextmanager
def _stripes_lock(stripes: list[int], *, timeout: float | None) -> Iterator[None]:
    held: dict[int, int] = getattr(_held, "stripes", None) or {}
    _held.stripes = held
    lock_dir = deferred.DEFERRED_DIR / "note-locks"
    deadline = None if timeout is None else time.monotonic() + timeout
    opened: list[tuple[int, int]] = []
    try:
        for stripe in stripes:
            if held.get(stripe):
                held[stripe] += 1
                opened.append((stripe, -1))
                continue
            try:
                lock_dir.mkdir(parents=True, exist_ok=True)
                fd = os.open(
                    lock_dir / f"{stripe:02x}.lock",
                    os.O_RDWR | os.O_CREAT | getattr(os, "O_CLOEXEC", 0),
                    0o600,
                )
            except OSError as e:
                raise NoteLockUnavailable(f"cannot open a note lock in {lock_dir}: {e}") from e
            try:
                if deadline is None:
                    fcntl.flock(fd, fcntl.LOCK_EX)
                else:
                    while True:
                        try:
                            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            break
                        except BlockingIOError:
                            if time.monotonic() >= deadline:
                                raise NoteLockTimeout(
                                    f"note locks busy for {timeout:.1f}s; another write is in progress"
                                ) from None
                            time.sleep(_POLL_S)
            except BaseException:
                os.close(fd)
                raise
            held[stripe] = 1
            opened.append((stripe, fd))
        yield
    finally:
        for stripe, fd in reversed(opened):
            held[stripe] -= 1
            if held[stripe] == 0:
                del held[stripe]
            if fd >= 0:
                os.close(fd)  # closing the descriptor drops the flock


def rewrite_note_locked(
    path: Path,
    seen: str,
    new: str,
    recompute: Callable[[str], str],
    *,
    timeout: float | None = None,
) -> str:
    """Write ``new`` over ``path`` under its note lock, for writers outside the ops layer.

    ``seen`` is the text ``new`` was computed from. If the note changed before
    the lock was won, ``recompute(fresh)`` runs on the current text instead, so a
    bulk fix never overwrites an agent's edit. Returns ``written``,
    ``unchanged`` (nothing left to fix) or ``busy`` (lock wait ran out).
    """
    path = Path(path)
    wait = BULK_LOCK_WAIT_S if timeout is None else timeout
    try:
        with note_write_lock(path.resolve(), timeout=wait):
            try:
                fresh = path.read_text(encoding="utf-8")
            except FileNotFoundError:
                return "unchanged"  # moved or deleted meanwhile: nothing to fix here
            if fresh != seen:
                new = recompute(fresh)
                if new == fresh:
                    return "unchanged"
            atomic_write_text(path, new)
            return "written"
    except NoteLockTimeout:
        return "busy"
