"""``vault(action=lint)``: the merged corpus lint sweep (archival + note lint + skill catalog + contract drift).

Moved out of core ``ops_vault`` with the lint extension (D24 S3). ``apo_admin``
``lint_fix`` reaches it through ``vault_op("lint", fix=True)``.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any

from apo_engine import reply_keys as rk
from apo_engine import vault_contracts, vaults
from apo_engine.ext.lint import archival_contract, note_lint, skill_registry
from apo_engine.ops_common import OpsError, _binding, _err, visible_roots

_lint_sweep_cache: OrderedDict[tuple[str, str, bool, str], tuple[float, dict[str, Any]]] = OrderedDict()
_lint_sweep_cache_lock = threading.Lock()
_LINT_SWEEP_CACHE_TTL = 120.0
_LINT_SWEEP_CACHE_MAX = 32


def _lint_cache_fingerprint(root: Path) -> str:
    # Every contract on disk: lint now depends on okf/read/archival/usage bodies
    # and reports contract-shape drift, so any contract edit must miss the cache.
    return vault_contracts.contract_fingerprint(root)


def _vault_lint_merged_payload(
    b: vaults.VaultBinding,
    *,
    folder_s: str,
    fix: bool,
    known_skills: list[str] | None,
) -> dict[str, Any]:
    """Full merged lint payload — cached across paginated vault(lint) calls."""
    root = b.resolved().root
    visible = visible_roots()
    if known_skills is None:
        # Opt-in via skill-contract: names come from Skill records.
        def _root_or_none(vault_id: str) -> Path | None:
            return (visible or {}).get(vault_id)

        known_skills = skill_registry.derive_known_skills(
            root, vault=b.name, resolve_root=_root_or_none
        )
    cache_key = (
        b.name,
        folder_s,
        bool(fix),
        _lint_cache_fingerprint(root),
        tuple(known_skills) if known_skills is not None else None,
        tuple(sorted(visible or ())),  # flaws name notes in sibling vaults: never share them across scopes
    )
    now = time.monotonic()
    if not fix:
        with _lint_sweep_cache_lock:
            hit = _lint_sweep_cache.get(cache_key)
            if hit is not None and now - hit[0] < _LINT_SWEEP_CACHE_TTL:
                _lint_sweep_cache.move_to_end(cache_key)
                return hit[1]
    data = archival_contract.load_archival_contract(root)
    if data is not None:
        data = archival_contract.parse_contract(data).normalized
    arch = archival_contract.lint_vault(
        root,
        data,
        folder=folder_s,
        limit=100_000,
        offset=0,
        vault_name=b.name,
    )
    notes = note_lint.lint_folder(
        root,
        folder=folder_s,
        limit=100_000,
        offset=0,
        vault_name=b.name,
        include_links=True,
        known_skills=known_skills,
        fix=bool(fix),
    )
    merged_flaws: list[dict[str, Any]] = []
    for part in (arch, notes):
        for f in part.get("flaws") or []:
            if isinstance(f, dict):
                merged_flaws.append(f)
    merged_flaws.extend(
        f.as_dict()
        for f in note_lint.detect_read_contract_type_mismatches(root, vault=b.name)
    )
    merged_flaws.extend(
        f.as_dict()
        for f in skill_registry.lint_catalog(root, vault=b.name, folder=folder_s)
    )
    if not folder_s:
        # Contract-shape drift is vault-level; a folder-scoped sweep stays scoped.
        merged_flaws.extend(
            f.as_dict() for f in note_lint.contract_flaws(root, vault=b.name)
        )
    counts: dict[str, int] = {}
    for f in merged_flaws:
        code = str(f.get("code") or "?")
        counts[code] = counts.get(code, 0) + 1
    payload = {
        "merged_flaws": merged_flaws,
        "counts_by_code": counts,
        "arch": arch,
        "notes": notes,
    }
    if not fix:
        with _lint_sweep_cache_lock:
            _lint_sweep_cache[cache_key] = (now, payload)
            _lint_sweep_cache.move_to_end(cache_key)
            while len(_lint_sweep_cache) > _LINT_SWEEP_CACHE_MAX:
                _lint_sweep_cache.popitem(last=False)
    return payload


def vault_lint(
    *,
    vault: str = "",
    vaults: list[str] | None = None,
    folder: str = "",
    limit: int | None = 50,
    offset: int = 0,
    fix: bool = False,
    confirm: bool = False,
    known_skills: list[str] | None = None,
    **_: Any,
) -> dict[str, Any]:
    if vaults:
        return _err(
            error="bad_request",
            message="lint accepts vault= (single vault), not vaults=",
        )
    key = (vault or "").strip()
    try:
        # fix=true rewrites files: honour a read_only mount like every mutator.
        b = _binding(key, write=bool(fix))
    except OpsError as e:
        return _err(error=e.code, message=e.message)
    if limit is not None and limit < 0:
        return _err(error="bad_request", message="limit must be >= 0 or null")
    if offset < 0:
        return _err(error="bad_request", message="offset must be >= 0")
    folder_s = (folder or "").strip()
    lim = 50 if limit is None else int(limit)
    off = int(offset)
    if fix and not confirm:
        # fix=true rewrites every note with an auto-fixable flaw, in place, each under
        # its note lock; no index enqueue, and a git-synced vault commits and pushes it.
        preview = _vault_lint_merged_payload(b, folder_s=folder_s, fix=False, known_skills=known_skills)
        auto = {
            f.get("path")
            for f in preview["merged_flaws"]
            if f.get("remediation") == "auto" and f.get("path")
        }
        return _err(
            error="confirm_required",
            message=(
                f"lint fix=true would rewrite {len(auto)} file(s) in place, each under its note "
                "lock (a note busy for APO_NOTE_LOCK_WAIT_S is skipped and listed); no index "
                "enqueue, and a git-synced vault commits and pushes them. Re-send with confirm=true."
            ),
            files=len(auto),
            counts_by_code=preview["counts_by_code"],
        )
    merged = _vault_lint_merged_payload(
        b,
        folder_s=folder_s,
        fix=bool(fix),
        known_skills=known_skills,
    )
    merged_flaws = merged["merged_flaws"]
    counts = merged["counts_by_code"]
    arch = merged["arch"]
    notes = merged["notes"]
    sliced = merged_flaws[off : off + lim]
    out: dict[str, Any] = {
        "ok": True,
        "action": "lint",
        "flaws": sliced,
        "counts_by_code": counts,
        "flaws_total": len(merged_flaws),
        "has_more": (off + len(sliced)) < len(merged_flaws),
        "offset": off,
        "limit": lim,
        "vault": b.name,
        "folder": folder_s,
        "fix": bool(fix),
    }
    warnings: list[str] = []
    tips: list[str] = []
    for part in (arch, notes):
        w = part.get("warning")
        if w:
            warnings.append(str(w))
        t = part.get(rk.TIP)
        if t:
            tips.append(str(t))
    if warnings:
        out["warning"] = "; ".join(warnings)
    if tips:
        out[rk.TIP] = "; ".join(dict.fromkeys(tips))
    return out
