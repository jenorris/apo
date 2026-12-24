"""The history extension's read hint: a note's past values are recorded, and the call to see them."""

from __future__ import annotations

import os
import shlex
from pathlib import Path


def history_hint(root: Path, rel: str, *, vault: str = "") -> str | None:
    """One line when the note has a history sidecar, so an agent can find past values.

    B2 (docs/plans/1.0-history-sidecar.md §5): agents that read a current-state note did
    not look for its history on their own. The reply carries the lookup, ready to run.
    """
    from apo_engine import note_history

    hs = note_history.service()
    if hs is None or not rel.lower().endswith(".md"):
        return None
    side = root / hs.sidecar_for(rel)
    if not side.is_file():
        return None
    try:
        n = len(hs.load(side.read_text(encoding="utf-8"), document=rel)["milestones"])
    except (OSError, ValueError):  # SidecarError, bad UTF-8 and YAML limits are ValueErrors
        return None
    if not n:
        return None
    other = ""
    if vault:
        try:
            from apo_engine import vaults

            other = vault if vault != vaults.load_bindings()[0] else ""
        except Exception:  # noqa: BLE001 - the hint is best effort
            pass
    if os.environ.get("APO_SURFACE") == "cli":
        call = "apo-local history" + (f" --vault {other}" if other else "") + f" --path {shlex.quote(rel)}"
    else:
        quoted = rel.replace("'", "''")
        sql = f"SELECT date, field, old_value, new_value FROM milestones WHERE path='{quoted}'"
        call = "query(" + (f'vaults=["{other}"], ' if other else "") + f'sql="{sql}")'
    return f"{n} past change(s) to this note are recorded; earlier values: {call}"
