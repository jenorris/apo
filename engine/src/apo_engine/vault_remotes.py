"""Cross-repo remotes (GitHub URL -> vault) and the contracts overlay lookup.

Split out of :mod:`apo_engine.vaults` (module size cap); both read the vault registry.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
from pathlib import Path
from typing import Any

from apo_engine import vaults

# --- Cross-repo remotes (GitHub URL → vault) -------------------------------------

_GITHUB_REMOTE = re.compile(
    r"^(?:(?:https?|ssh|git)://(?:[^@/]+@)?github\.com/|[^@/\s]+@github\.com:)?"
    r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$",
    re.IGNORECASE,
)
_git_remote_cache: dict[str, tuple[str, str]] = {}
_remote_map_cache: dict[str, Any] | None = None


def clear_caches() -> None:
    """Drop the remote-map and git-remote caches (called by ``vaults.invalidate_bindings_cache``)."""
    global _remote_map_cache
    _remote_map_cache = None
    _git_remote_cache.clear()


def normalize_remote(url: str) -> str:
    """``owner/repo`` (lowercase) for a GitHub remote URL or bare ``owner/repo``; else ``""``."""
    raw = (url or "").strip()
    if not raw:
        return ""
    if "://" in raw or "@" in raw:
        if "github.com" not in raw.lower():
            return ""
    elif raw.count("/") != 1:
        return ""
    m = _GITHUB_REMOTE.match(raw)
    return f"{m.group(1)}/{m.group(2)}".lower() if m else ""


def _git_remote_and_prefix(root: Path) -> tuple[str, str]:
    """(normalized origin remote, root path relative to the git toplevel with ``/``)."""
    key = str(root)
    hit = _git_remote_cache.get(key)
    if hit is not None:
        return hit
    remote, prefix = "", ""
    try:
        top = subprocess.run(
            ["git", "-C", key, "rev-parse", "--show-toplevel"],
            capture_output=True, text=True, timeout=5,
        )
        if top.returncode == 0 and top.stdout.strip():
            rel = os.path.relpath(key, Path(top.stdout.strip()).resolve())
            prefix = "" if rel == "." else rel.replace(os.sep, "/").strip("/") + "/"
            url = subprocess.run(
                ["git", "-C", key, "remote", "get-url", "origin"],
                capture_output=True, text=True, timeout=5,
            )
            if url.returncode == 0:
                remote = normalize_remote(url.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        pass
    _git_remote_cache[key] = (remote, prefix)
    return remote, prefix


def _remote_and_prefix(b: vaults.VaultBinding) -> tuple[str, str]:
    git_remote, prefix = _git_remote_and_prefix(b.root)
    return (b.remote or git_remote), prefix


def remote_map() -> dict[str, tuple[tuple[str, str], ...]]:
    """``{"owner/repo": ((path_prefix, vault_id), ...)}`` for registered vaults, longest prefix first.

    Empty in legacy single-root mode or when the registry fails to load. Cached on the
    same fingerprint as :func:`load_bindings`.
    """
    global _remote_map_cache
    if not vaults.discovery_active():
        return {}
    fp = vaults._bindings_fingerprint()
    cached = _remote_map_cache
    if cached is not None and cached["fp"] == fp:
        return cached["map"]
    try:
        _default, bindings = vaults.load_bindings()
    except (OSError, ValueError):
        return {}
    grouped: dict[str, list[tuple[str, str]]] = {}
    for b in bindings.values():
        remote, prefix = _remote_and_prefix(b)
        if remote:
            grouped.setdefault(remote, []).append((prefix, b.name))
    out = {
        r: tuple(sorted(entries, key=lambda e: (-len(e[0]), e[1])))
        for r, entries in sorted(grouped.items())
    }
    _remote_map_cache = {"fp": fp, "map": out}
    return out


def remote_map_fingerprint(remotes: dict[str, tuple[tuple[str, str], ...]]) -> str:
    """Short stable hash of a remote map (``""`` when empty) for ``links_schema_version``."""
    if not remotes:
        return ""
    import hashlib

    blob = json.dumps(remotes, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


# --- Contracts overlay -------------------------------------------------------------

_overlay_guard = threading.local()


def contracts_overlay_dir(vault_root: Path) -> Path | None:
    """The registered contracts overlay directory for ``vault_root``, or None.

    Uses the active binding when it is this root; otherwise looks the root up in the
    registry (multi-vault mode only). Re-entrant calls from inside registry loading
    return None, so contract lookups during discovery see only the vault's own files.
    """
    try:
        root = Path(vault_root).expanduser().resolve()
    except OSError:
        return None
    b = vaults._binding.get()
    if b is not None and b.root == root:
        return b.contracts
    if not vaults.discovery_active() or getattr(_overlay_guard, "busy", False):
        return None
    _overlay_guard.busy = True
    try:
        _default, bindings = vaults.load_bindings()
    except (OSError, ValueError):
        return None
    finally:
        _overlay_guard.busy = False
    for cand in bindings.values():
        if cand.root == root:
            return cand.contracts
    return None
