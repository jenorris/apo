"""Deprecation plumbing for the 0.45 → 1.0 window (docs/release-1.0.md).

Every behaviour 1.0 removes or flips is announced in 0.45 by a **code**:

- the reply gets ``deprecated: [code, …]`` (its own key, so ``warning`` and
  ``tip`` are left alone);
- one row per (call, code) goes to the ``deprecations`` table of the metrics DB,
  so ``vault(action=stats)`` can show counts by code and surface over N days;
- ``apo-local`` prints one stderr line per code;
- ``APO_STRICT_DEPRECATIONS=1`` turns each deprecated call into its 1.0 refusal
  (``error: "deprecated"``), to rehearse 1.0 before it ships.

Nothing here may fail a tool call: recording is best-effort.
"""

from __future__ import annotations

import logging
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

log = logging.getLogger("apo.deprecation")

# code -> what 1.0 does instead (one sentence, shown to agents and operators).
CODES: dict[str, str] = {
    "write_note.blind_overwrite": (
        "1.0 refuses overwriting an existing note without expected_modified, a region hash, or overwrite=true"
    ),
    # 0.45.2: 1.0 removals that had no 0.45 warning (D11, D12); see forward_compat.
    "write_guard.expected_mtime": "1.0 renames the write guard expected_mtime to expected_modified and refuses the old name",
    "mcp.backlinks": '1.0 removes the backlinks tool: use graph_neighbors(path, direction="in")',
    "patch_note.append_ops": (
        "1.0 removes the append, prepend and append_eof patch ops: use append_note(path, text, heading=, position=)"
    ),
    "patch_note.target_alias": "1.0 removes the target alias on patch ops: pass heading",
    "filter_notes.sort_mtime": '1.0 renames filter_notes sort="mtime" to sort="modified" and refuses the old name',
    "replace_text.frontmatter_default": (
        "1.0 makes unscoped replace_text body-only; pass body_only=true now, or scope.heading"
    ),
    "patch_note.place_op": (
        "1.0 removes the patch_note place op: use move_note (in-vault); host and cross-vault copy move to apo_admin"
    ),
    "apo_admin.delete_note": "1.0 removes apo_admin delete_note: use the delete_note tool",
    "vault.lint_fix": "1.0 removes vault lint fix=true: use apo_admin invoke lint_fix",
    "vault.clone": "1.0 removes vault clone: use apo_admin invoke vault_clone",
    "apo_admin.memory_status": "1.0 renames apo_admin memory_status to status",
    "mcp.tool_alias": "1.0 removes the hidden tool aliases (read, search, write, append, patch, filter): use the *_note names",
    "history.path_with_browse_params": (
        "history(path=) returns the git log and ignores since/until/preview/heading/exclude/fields; 1.0 refuses them"
    ),
    "env.deprecated_name": "1.0 removes deprecated APO_* environment names: rename to the canonical one",
    "patch_note.partial_default": (
        "1.0 makes strict the default: a patch applies all ops or none; pass strict=false for best-effort"
    ),
}

_warned: set[str] = set()
# Deprecated env names this process read (old -> canonical), for status replies.
DEPRECATED_ENV: dict[str, str] = {}


def note_env(deprecated: str, canonical: str) -> None:
    """A deprecated environment name supplied a value: warn once, count it."""
    if deprecated in DEPRECATED_ENV:
        return
    DEPRECATED_ENV[deprecated] = canonical
    log.warning("deprecated: environment name %s — rename to %s (removed in 1.0)", deprecated, canonical)
    record("env.deprecated_name", tool=deprecated)


def strict_mode() -> bool:
    return os.environ.get("APO_STRICT_DEPRECATIONS", "").strip() in ("1", "true", "yes")


def refusal(code: str) -> dict[str, Any]:
    """The reply 1.0 will give, for ``APO_STRICT_DEPRECATIONS=1``."""
    return {"ok": False, "error": "deprecated", "deprecated": [code], "message": f"{code}: {CODES.get(code, code)}"}


def mark(out: dict[str, Any], code: str, *, tool: str = "", surface: str = "") -> dict[str, Any]:
    """Add ``code`` to ``out['deprecated']`` and record it. Returns ``out``."""
    codes = out.setdefault("deprecated", [])
    if code not in codes:
        codes.append(code)
    if code not in _warned:
        _warned.add(code)
        log.warning("deprecated: %s — %s", code, CODES.get(code, ""))
    record(code, tool=tool, surface=surface or os.environ.get("APO_SURFACE", "") or "engine")
    return out


# --------------------------------------------------------------------------- #
# Persistence: a table of its own in the metrics DB (no tool_calls migration).
# --------------------------------------------------------------------------- #


def _db():
    from apo_engine.tool_metrics import _connect, metrics_db_path

    conn = _connect(metrics_db_path(None))
    conn.execute(
        "CREATE TABLE IF NOT EXISTS deprecations (ts TEXT NOT NULL, code TEXT NOT NULL, tool TEXT, surface TEXT)"
    )
    return conn


def record(code: str, *, tool: str = "", surface: str = "") -> None:
    try:
        conn = _db()
        try:
            conn.execute(
                "INSERT INTO deprecations (ts, code, tool, surface) VALUES (?, ?, ?, ?)",
                (datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), code, tool or None, surface or None),
            )
        finally:
            conn.close()
    except (sqlite3.Error, OSError, ImportError):  # never fail the call
        pass


def counts(days: int = 7) -> dict[str, Any]:
    """``{"total": n, "by_code": {code: {surface: n}}}`` over the last ``days``."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    out: dict[str, Any] = {"total": 0, "by_code": {}}
    try:
        conn = _db()
        try:
            rows = conn.execute(
                "SELECT code, COALESCE(surface, ''), COUNT(*) FROM deprecations WHERE ts >= ? GROUP BY 1, 2",
                (since,),
            ).fetchall()
        finally:
            conn.close()
    except (sqlite3.Error, OSError, ImportError):
        return out
    for code, surface, n in rows:
        out["by_code"].setdefault(code, {})[surface or "unknown"] = n
        out["total"] += n
    return out
