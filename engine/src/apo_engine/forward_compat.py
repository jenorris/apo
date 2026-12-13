"""0.45.2: the 1.0 names, accepted and sent alongside the 0.45 ones.

1.0 renames the write guard and several reply keys with no dual-emit (D11), and
removes ``backlinks``, the ``append``/``prepend``/``append_eof`` patch ops, the
``target`` alias and ``sort="mtime"`` (D12). Before this module, 0.45 knew none
of the 1.0 names, so no caller could be written to work against both: every
caller had to switch on the day its engine did.

This module lets a caller move first:

- **Write guard.** Every write tool takes ``expected_modified`` as well as
  ``expected_mtime`` (same value, same check). Passing both with different
  values is a ``bad_request``. ``expected_mtime`` is counted as
  ``write_guard.expected_mtime``.
- **Reply keys.** Top-level reply keys gain their 1.0 twin next to the 0.45 key:
  ``mtime`` → ``modified`` (float), ``size`` / ``file_bytes`` → ``bytes``,
  ``actual_mtime`` → ``actual_modified``, ``expected_mtime`` →
  ``expected_modified``, ``git_tip_mtime`` → ``git_tip_modified``. Nested rows
  (search hits, ``filter_notes`` and ``history`` rows) are left alone: their
  ``modified`` is an ISO string in 0.45 and only becomes a float in 1.0.
- **Removed surface is counted**, so the soak gate in docs/release-1.0.md sees
  callers that would break: ``mcp.backlinks``, ``patch_note.append_ops``,
  ``patch_note.target_alias``, ``filter_notes.sort_mtime``.

``APO_STRICT_DEPRECATIONS=1`` refuses each of these as 1.0 will.
"""

from __future__ import annotations

from typing import Any

from apo_engine import deprecations

# 0.45 top-level reply key -> its 1.0 name.
_REPLY_TWINS: tuple[tuple[str, str], ...] = (
    ("mtime", "modified"),
    ("file_bytes", "bytes"),
    ("size", "bytes"),
    ("actual_mtime", "actual_modified"),
    ("expected_mtime", "expected_modified"),
    ("git_tip_mtime", "git_tip_modified"),
)

APPEND_OPS = frozenset({"append", "prepend", "append_eof"})


def resolve_guard(
    expected_mtime: float | None, expected_modified: float | None
) -> tuple[float | None, dict[str, Any] | None, bool]:
    """Fold the two guard names into one value.

    Returns ``(value, refusal, used_old_name)``. ``refusal`` is a reply to
    return as is (conflicting values, or the old name under strict mode).
    """
    if expected_mtime is None:
        return expected_modified, None, False
    if expected_modified is not None and float(expected_modified) != float(expected_mtime):
        return (
            None,
            {
                "ok": False,
                "error": "bad_request",
                "message": (
                    "expected_mtime and expected_modified disagree; pass expected_modified only "
                    "(expected_mtime is its 0.45 name, refused in 1.0)"
                ),
            },
            True,
        )
    if expected_modified is None and deprecations.strict_mode():
        return None, deprecations.refusal("write_guard.expected_mtime"), True
    return float(expected_mtime), None, expected_modified is None


def add_reply_twins(out: Any) -> Any:
    """Add the 1.0 name beside each 0.45 top-level key, keeping key order."""
    if not isinstance(out, dict):
        return out
    todo = {
        old: new
        for old, new in _REPLY_TWINS
        if old in out and new not in out and _twin_value(old, out[old]) is not None
    }
    # size and file_bytes both map to bytes: the first one present wins.
    seen_new: set[str] = set()
    for old in list(todo):
        if todo[old] in seen_new:
            del todo[old]
        else:
            seen_new.add(todo[old])
    if not todo:
        return out
    rebuilt: dict[str, Any] = {}
    for key, value in out.items():
        rebuilt[key] = value
        if key in todo:
            rebuilt[todo[key]] = _twin_value(key, value)
    out.clear()
    out.update(rebuilt)
    return out


def _twin_value(old: str, value: Any) -> Any:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None  # e.g. an ISO string: not the 1.0 float, so no twin
    if old in ("size", "file_bytes"):
        return int(value)
    return float(value)


def finish_write(out: Any, *, tool: str, used_old_guard: bool) -> Any:
    """Reply post-processing shared by the write tools."""
    if isinstance(out, dict):
        add_reply_twins(out)
        if used_old_guard:
            deprecations.mark(out, "write_guard.expected_mtime", tool=tool)
    return out


def _op_fields(op: Any) -> dict[str, Any]:
    if hasattr(op, "model_dump"):
        try:
            return op.model_dump(mode="python", exclude_none=True)
        except Exception:  # noqa: BLE001 — a scan must never fail the call
            return {}
    return op if isinstance(op, dict) else {}


def patch_op_codes(ops: Any) -> list[str]:
    """Deprecation codes for patch ops 1.0 removes (append ops, ``target``)."""
    if not isinstance(ops, list):
        return []
    codes: list[str] = []
    for op in ops:
        fields = _op_fields(op)
        if fields.get("op") in APPEND_OPS and "patch_note.append_ops" not in codes:
            codes.append("patch_note.append_ops")
        if fields.get("target") is not None and "patch_note.target_alias" not in codes:
            codes.append("patch_note.target_alias")
    return codes
