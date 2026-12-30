"""What core may call from the history extension (``extensions.service("history")``), via :mod:`apo_engine.note_history`."""

from apo_engine.ext.history.history_sidecar import (
    SIDECAR_SUFFIX,
    _Loader,
    check_sidecar,
    has_sidecar,
    is_sidecar,
    load,
    note_for,
    sidecar_for,
    split_parts,
)
from apo_engine.ext.history.history_stamp import (
    cause_gate,
    remove_with_note,
    sidecar_after_write,
    stage_move_sidecars,
    stamp_after_write,
    stamp_context,
)

__all__ = [
    "SIDECAR_SUFFIX",
    "_Loader",
    "cause_gate",
    "check_sidecar",
    "has_sidecar",
    "is_sidecar",
    "load",
    "note_for",
    "remove_with_note",
    "sidecar_after_write",
    "sidecar_for",
    "split_parts",
    "stage_move_sidecars",
    "stamp_after_write",
    "stamp_context",
]
