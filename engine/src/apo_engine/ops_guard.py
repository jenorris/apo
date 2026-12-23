"""Write guards for ops mutators: mtime compare-and-swap checks, process-local
touch tracking, index enqueue, and the shared write-finalization step."""

from __future__ import annotations

from apo_engine import reply_keys as rk

import threading
import time
from pathlib import Path
from typing import Any

from apo_engine import deferred as index_deferred, vaults
from apo_engine import extensions as apo_extensions
from apo_engine.write_guard import (
    check_write_precondition,
    PathTouch,
    snapshot_from_content,
    WriteRegions,
)
from apo_engine.ops_common import (
    _enqueue_state,
    _attach_flaws,
    _attach_tip,
    _binding,
    _err,
    _drop_defaults,
    _stamp_qualified,
    OpsError,
)
from apo_engine.ops_admin import _attach_watcher_tip


def _check_mtime(full: Path, expected: float | None, path: str) -> dict[str, Any] | None:
    """Whole-file mtime CAS (place_note / simple paths). Prefer ``_guard_write``."""
    if expected is None or not full.exists():
        return None
    actual = full.stat().st_mtime
    if abs(actual - float(expected)) > 1e-6:
        return _err(
            path=path,
            error="stale_write",
            message="file modified since your last read; re-read before writing",
            expected_modified=float(expected),
            actual_modified=actual,
            stale_region="whole_file",
        )
    return None


def _guard_write(
    full: Path,
    path: str,
    *,
    vault: str,
    regions: WriteRegions,
    expected_modified: float | None = None,
    expected_frontmatter_hash: str | None = None,
    expected_body_hash: str | None = None,
    expected_content_hash: str | None = None,
    content: str | None = None,
    chunk_section: Any = None,
) -> dict[str, Any] | None:
    """mtime + FM/body/section precondition. ``None`` means allow."""
    if (
        expected_modified is None
        and not (expected_frontmatter_hash or "").strip()
        and not (expected_body_hash or "").strip()
        and not (expected_content_hash or "").strip()
    ):
        return None
    if not full.exists():
        return None
    actual = full.stat().st_mtime
    with _touches_lock:
        touch = _recent_touches.get(_write_key(vault, path))
    err = check_write_precondition(
        path=path,
        actual_modified=actual,
        expected_modified=expected_modified,
        content=content,
        regions=regions,
        expected_frontmatter_hash=expected_frontmatter_hash,
        expected_body_hash=expected_body_hash,
        expected_content_hash=expected_content_hash,
        touch=touch if isinstance(touch, PathTouch) else None,
        chunk_section=chunk_section,
    )
    return err


_ENQUEUE_FAILED_WARNING = (
    "index enqueue failed: the write is on disk; search catches up on the watcher's "
    "next reconcile scan (APO_WATCH_RECONCILE_INTERVAL)"
)


def _enqueue_index(b: vaults.VaultBinding, full: Path) -> bool:
    """Queue ``full`` for the watcher. A failure never fails the write (the file is
    already on disk and the reconcile scan finds it), but :func:`_finalize_write`
    says so in the reply instead of reporting a plain success."""
    try:
        index_deferred.enqueue_index(b.collection, str(full.resolve()))
        return True
    except Exception:
        _enqueue_state.failed = True
        return False


def _enqueue_purge(b: vaults.VaultBinding, full: Path) -> bool:
    try:
        index_deferred.enqueue_purge(b.collection, str(full.resolve()))
        return True
    except Exception:
        return False


_MTIME_TIP = (
    "pass expected_modified from the prior read/write for this path to avoid stale_write"
)

# Process-local: vault:path → PathTouch (mtime + region hashes).
# Touches from read_note / expand_chunk / successful writes drive soft mtime tips
# and FM/body/section precondition fallbacks when expected_modified is stale.
_recent_touches: dict[str, PathTouch] = {}
# Guards every read-modify-write of ``_recent_touches``. The per-note flock does not
# cover it: reads (read_note) touch the map without taking a note lock, and prune
# iterates the whole map. RLock because ``_record_path_touch`` calls the prune.
_touches_lock = threading.RLock()
_RECENT_TOUCH_TTL_S = 300.0
# Back-compat alias for tests that clear the habit map.
_recent_writes = _recent_touches


def _write_key(vault: str, path: str) -> str:
    return f"{(vault or '').strip()}:{path.replace(chr(92), '/')}"


def _reject_if_ref(ref: str, *, tool: str = "write") -> dict[str, Any] | None:
    """Hard-reject ``ref=`` on mutators (git catalog is read-only)."""
    r = (ref or "").strip()
    if not r:
        return None
    return _err(
        error="bad_request",
        message=(
            f"{tool} does not support ref= — git catalog views are read-only; "
            "mutate the working tree (or a jj workspace) then search/read with ref= after export"
        ),
    )


def _prune_recent_touches(now: float | None = None) -> None:
    now = time.monotonic() if now is None else now
    with _touches_lock:
        stale = [
            k
            for k, touch in _recent_touches.items()
            if now - touch.mono > _RECENT_TOUCH_TTL_S
        ]
        for k in stale:
            _recent_touches.pop(k, None)


def _read_unchanged(vault: str, path: str, body_hash: str | None) -> bool:
    """True when this process recently read or wrote ``path`` and its body still hashes
    to what that read saw: the caller has seen the current note."""
    if not body_hash:
        return False
    with _touches_lock:
        touch = _recent_touches.get(_write_key(vault, path))
    return isinstance(touch, PathTouch) and touch.body_hash == body_hash


def _record_path_touch(
    vault: str,
    path: str,
    file_mtime: float | None = None,
    content: str | None = None,
    *,
    heading: str | None = None,
    frontmatter_hash: str | None = None,
    body_hash: str | None = None,
    section_hash: str | None = None,
) -> None:
    """Record a successful read/expand/write so a follow-up write can tip expected_modified."""
    now = time.monotonic()
    with _touches_lock:
        _prune_recent_touches(now)
        key = _write_key(vault, path)
        if frontmatter_hash is not None or body_hash is not None:
            touch = PathTouch(
                mono=now,
                mtime=file_mtime,
                frontmatter_hash=frontmatter_hash,
                body_hash=body_hash,
            )
            if heading and section_hash:
                from apo_engine.markdown_patch import _normalize_heading

                touch.sections[_normalize_heading(heading)] = section_hash
            _recent_touches[key] = touch
            return
        if content is not None:
            _recent_touches[key] = snapshot_from_content(
                now, file_mtime, content, heading=heading
            )
            return
        prior = _recent_touches.get(key)
        if prior is not None:
            prior.mono = now
            if file_mtime is not None:
                prior.mtime = file_mtime
            return
        _recent_touches[key] = PathTouch(mono=now, mtime=file_mtime)


def _attach_mtime_tip(
    out: dict[str, Any],
    *,
    vault: str,
    path: str,
    expected_modified: float | None,
    content: str | None = None,
) -> dict[str, Any]:
    """Tip when a follow-up write omits ``expected_modified`` after a recent read/write."""
    with _touches_lock:
        now = time.monotonic()
        _prune_recent_touches(now)

        key = _write_key(vault or str(out.get("vault") or ""), path)
        prior = _recent_touches.get(key)
        if (
            expected_modified is None
            and prior is not None
            and (now - prior.mono) <= _RECENT_TOUCH_TTL_S
        ):
            # On a successful write the stored mtime is the one this write just made
            # stale: hand back the new one, the value the next write must send.
            new_mtime = out.get(rk.MODIFIED) if out.get("ok") else None
            if isinstance(new_mtime, (int, float)):
                tip = f"next write to this path: expected_modified={new_mtime}"
            elif prior.mtime is not None:
                tip = f"pass expected_modified={prior.mtime} to avoid stale_write"
            else:
                tip = _MTIME_TIP
            out = _attach_tip(out, tip)
        if out.get("ok"):
            new_mtime = out.get(rk.MODIFIED)
            file_mtime = float(new_mtime) if isinstance(new_mtime, (int, float)) else (
                prior.mtime if prior else None
            )
            fm = out.get("frontmatter_hash")
            body = out.get("body_hash")
            if isinstance(fm, str) or isinstance(body, str):
                _recent_touches[key] = PathTouch(
                    mono=now,
                    mtime=file_mtime,
                    frontmatter_hash=fm if isinstance(fm, str) else None,
                    body_hash=body if isinstance(body, str) else None,
                )
            elif content is not None:
                _recent_touches[key] = snapshot_from_content(now, file_mtime, content)
            elif prior is not None:
                prior.mono = now
                prior.mtime = file_mtime
            else:
                _recent_touches[key] = PathTouch(mono=now, mtime=file_mtime)
    return out


def _prepare_write_content(
    content: str,
    *,
    path: str,
    vault: str,
    okf_result: Any | None = None,
    format_only: bool = False,
) -> tuple[str, list[dict[str, Any]]]:
    """Auto-fix trailing WS before disk write; collect OKF + format flaws.

    ``format_only`` skips OKF flaw mapping (append_note path).
    """
    flaws: list[dict[str, Any]] = []
    if okf_result is not None and not format_only:
        if getattr(okf_result, "okf_type", None) and vault:
            from apo_engine import okf as _okf

            try:
                contract = _okf.get_contract(_binding(vault).resolved().root)
            except Exception:  # noqa: BLE001 - no contract or binding: nothing to compare against
                contract = None
            from apo_engine.type_registry import flaw_unregistered_type

            if (unreg := flaw_unregistered_type(okf_result.okf_type, contract, path=path, vault=vault)):
                flaws.append(unreg)
    # Extensions (lint) map OKF soft violations to flaws[] and auto-fix formatting.
    text, ext_flaws = apo_extensions.write_prepare(
        content, path=path, vault=vault, okf_result=okf_result, format_only=format_only
    )
    flaws = ext_flaws + flaws
    if path.lower().endswith(".md"):
        # Computed fields (OKF type_profiles) are rebuilt on every write.
        from . import type_profiles

        try:
            root = _binding(vault).resolved().root if vault else None
        except Exception:  # noqa: BLE001 - no binding: nothing to compute against
            root = None
        text, changed = type_profiles.apply_computed(root, text, path)
        skipped = [c[len(type_profiles.SKIPPED_PREFIX):] for c in changed if c.startswith(type_profiles.SKIPPED_PREFIX)]
        rebuilt = [c for c in changed if not c.startswith(type_profiles.SKIPPED_PREFIX)]
        if rebuilt:
            flaws.append({"code": "field.computed", "severity": "info", "path": path, "vault": vault or None,
                          "status": "fixed", "remediation": "auto",
                          "message": "rebuilt computed: " + "; ".join(rebuilt)})
        if skipped:
            flaws.append({"code": "field.computed_skipped", "severity": "warn", "path": path,
                          "vault": vault or None, "remediation": "human",
                          "message": "computed mirror " + "; ".join(skipped)})
    return text, flaws


def _attach_archival_write_flaws(
    out: dict[str, Any],
    *,
    vault: str,
    path: str,
    content: str | None = None,
) -> dict[str, Any]:
    """Post-write archival suggest check (eligible + blocked_todos only)."""
    if not out.get("ok") or not path:
        return out
    try:
        b = _binding(vault or str(out.get("vault") or ""))
        root = b.resolved().root
    except OpsError:
        return out
    flaws, tips = apo_extensions.write_review(root, path, content=content)
    for tip in tips:
        out = _attach_tip(out, tip)
    return _attach_flaws(out, flaws)


def _finalize_write(
    out: dict[str, Any],
    *,
    vault: str,
    path: str,
    expected_modified: float | None,
    content: str | None = None,
) -> dict[str, Any]:
    out = _attach_mtime_tip(
        out,
        vault=vault,
        path=path,
        expected_modified=expected_modified,
        content=content,
    )
    out = _attach_archival_write_flaws(
        out, vault=vault, path=path, content=content
    )
    out = _stamp_qualified(out, vault=vault, path=path)
    if getattr(_enqueue_state, "failed", False):
        _enqueue_state.failed = False
        prior = out.get("warning")
        out["warning"] = f"{prior} | {_ENQUEUE_FAILED_WARNING}" if prior else _ENQUEUE_FAILED_WARNING
    return _drop_defaults(_attach_watcher_tip(out))
