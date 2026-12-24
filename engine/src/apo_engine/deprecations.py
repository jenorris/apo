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
from pathlib import Path
from datetime import datetime, timedelta, timezone
from typing import Any

log = logging.getLogger("apo.deprecation")

# code -> what the next major does instead (one sentence, shown to agents and
# operators). Empty at 1.0.0: every 0.45 code was retired by its removal.
CODES: dict[str, str] = {}

_warned: set[str] = set()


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
    # Same file as the telemetry extension's metrics (~/.apo/metrics.sqlite) but
    # core: the 1.0 soak counts deprecations whether or not telemetry is loaded.
    raw = os.environ.get("APO_DEFERRED_DIR", "").strip()
    path = (Path(raw).expanduser() if raw else Path.home() / ".apo") / "metrics.sqlite"
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=5.0, isolation_level=None)
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA journal_mode = WAL")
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
