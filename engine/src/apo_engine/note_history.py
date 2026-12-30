"""Core's view of note history (D24 S5): milestone stamping and ``<stem>.history.yaml``
sidecars, answered by the history extension when it is loaded.

Core never imports :mod:`apo_engine.ext.history`. Without the extension nothing is
written beside a note: no stamp, no sidecar staged on write, move or delete, and a
``cause=`` argument refuses with ``extension_disabled``. Core's default index ignore
list still hides ``*.history.yaml``, so turning history off does not turn a vault's
existing sidecars into notes.
"""

from __future__ import annotations

from contextlib import nullcontext
from pathlib import Path
from typing import Any

from apo_engine import extensions as apo_extensions


def service() -> Any | None:
    return apo_extensions.service("history")


def stamp_context(*, caller: str | None = None, cause: str | None = None) -> Any:
    """Bind the milestone author and/or cause for writes in the block (no-op without history)."""
    h = service()
    return h.stamp_context(caller=caller, cause=cause) if h is not None else nullcontext()


def cause_gate(cause: str | None, path: str, vault: str = "") -> tuple[str | None, dict[str, Any] | None]:
    """``(cause, refusal)``: the history extension checks it; without it any cause refuses."""
    h = service()
    if h is not None:
        return h.cause_gate(cause, path, vault)
    if cause is None or not str(cause).strip():
        return None, None
    return None, {
        "ok": False,
        "error": "extension_disabled",
        "extension": "history",
        "message": "cause= needs the history extension, which is not loaded; leave cause out",
        "path": path,
    }


def stamp_after_write(root: Path, rel: str, before: str | None, after: str) -> str | None:
    h = service()
    return h.stamp_after_write(root, rel, before, after) if h is not None else None


def sidecar_after_write(root: Path, rel: str, before: str | None, after: str) -> tuple[str | None, str | None]:
    h = service()
    return h.sidecar_after_write(root, rel, before, after) if h is not None else (None, None)


def stage_move_sidecars(txn: Any, root: Path, src: str, dst: str, *, overwrite: bool, dst_note: bool) -> str | None:
    h = service()
    return h.stage_move_sidecars(txn, root, src, dst, overwrite=overwrite, dst_note=dst_note) if h is not None else None


def remove_with_note(root: Path, rel: str) -> str | None:
    h = service()
    return h.remove_with_note(root, rel) if h is not None else None


def is_sidecar(rel: str) -> bool:
    """A ``*.history.yaml`` path (any case). Core knows the pattern even without the
    extension: it keeps sidecars out of the index and refuses writes to them, so an
    agent cannot plant history that the extension would later read as milestones."""
    h = service()
    if h is not None:
        return bool(h.is_sidecar(rel))
    from apo_engine.note_format import HISTORY_SIDECAR_GLOB

    return (rel or "").replace("\\", "/").casefold().endswith(HISTORY_SIDECAR_GLOB.lstrip("*"))


def has_sidecar(rel: str) -> bool:
    h = service()
    return bool(h.has_sidecar(rel)) if h is not None else False


def sidecar_for(rel: str) -> str:
    h = service()
    if h is None:
        raise RuntimeError("sidecar_for needs the history extension")
    return h.sidecar_for(rel)
