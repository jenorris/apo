#!/usr/bin/env python3
"""
Apo MCP server — FastMCP façade over apo_engine.ops (+ admin/resources).

Vault: APO_NOTES_ROOT. Deferred queue: ~/.apo/deferred-<collection>.json
"""

import asyncio
import ipaddress
import json
import os
import threading
from dataclasses import dataclass, field as dc_field, replace as dc_replace
from pathlib import Path
from typing import Annotated, Any, Literal

from fastmcp import FastMCP
from pydantic import Field
from apo_engine import __version__ as apo_version
from apo_engine import apo_admin as apo_admin_ops
from apo_engine import config as apo_config
from apo_engine import deferred as index_deferred
from apo_engine import core as apo_core
from apo_engine import deprecations
from apo_engine import forward_compat as fc
from apo_engine import ops as apo_ops
from apo_engine import vaults as apo_vaults
from apo_engine.mcp_auth import build_auth_provider_from_env
from apo_engine.tool_aliases import ALIAS_TAG, TOOL_ALIASES
from apo_engine.tool_aliases_middleware import AliasListingMiddleware
from apo_engine.mcp_instructions import MCP_INSTRUCTIONS as _MCP_INSTRUCTIONS
from apo_engine.mcp_action_schemas import (
    VAULT_ACTION_FIELD_DESC,
    VaultAction,
)
from apo_engine.patch_ops import (
    OPS_FIELD_DESC,
    TABLE_OPS_FIELD_DESC,
    PatchNoteOp,
    TablePatchOp,
)

# Tool annotation presets
_RO = {"readOnlyHint": True, "openWorldHint": False}
_WRITE = {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}
_MUTATE = {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": False}

# Default MCP search payload: anchors + short preview. Pass snippet_chars=0 for full chunk text.
_DEFAULT_SEARCH_SNIPPET = 240


class VaultError(Exception):
    pass


@dataclass
class Vault:
    """A registered vault's live server-side state.

    Wraps the registry's own ``apo_vaults.VaultBinding`` (kept whole, not
    hand-copied field by field, so a field added there — e.g. ``read_only`` —
    is never silently dropped here) plus the two things that aren't registry
    data: the shared ``ingest_dir`` config value and this vault's mutable
    deferred-queue set.
    """

    binding: apo_vaults.VaultBinding
    ingest_dir: str = "wiki"
    deferred: set[str] = dc_field(default_factory=set)

    @property
    def name(self) -> str:
        return self.binding.name

    @property
    def root(self) -> Path:
        return self.binding.root

    @property
    def collection(self) -> str:
        return self.binding.collection

    @property
    def index_path(self) -> Path:
        return self.binding.index

    @property
    def read_only(self) -> bool:
        return self.binding.read_only


VAULTS: dict[str, Vault] = {}
DEFAULT_VAULT = "default"


def _runtime_config_path() -> Path:
    explicit = os.environ.get("APO_RUNTIME_CONFIG")
    if explicit:
        return Path(explicit).expanduser()
    # Per-collection override file so multiple server instances (one per vault
    # registration) never clobber each other through a shared runtime file.
    coll = apo_config.env_alias("APO_RUNTIME_COLLECTION", "APO_COLLECTION")
    base = Path.home() / ".apo"
    return base / (f"mcp-runtime.{coll}.json" if coll else "mcp-runtime.json")


def _read_runtime_overrides() -> dict:
    p = _runtime_config_path()
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _pick(overrides: dict, key: str, default: str | None = None) -> str | None:
    """Precedence: runtime JSON → process env → default."""
    raw = overrides.get(key)
    if raw is not None and str(raw).strip() != "":
        return str(raw).strip()
    envv = os.environ.get(key)
    if envv is not None and str(envv).strip() != "":
        return str(envv).strip()
    return default


def _pick_alias(
    overrides: dict,
    canonical: str,
    deprecated: str,
    default: str | None = None,
) -> str | None:
    """Resolve a canonical/deprecated runtime override pair."""
    new = str(overrides.get(canonical) or "").strip()
    old = str(overrides.get(deprecated) or "").strip()
    if new and old and new != old:
        raise VaultError(
            f"runtime config conflict: {canonical} and deprecated {deprecated} differ"
        )
    if new or old:
        return new or old
    return apo_config.env_alias(canonical, deprecated, default or "") or default


def _load_deferred(collection: str) -> set[str]:
    return index_deferred.load_index_queue(collection)


def _load_vaults() -> None:
    """(Re)build the vault registry from the discovery env (APO_VAULTS_ROOT /
    APO_VAULT_PATHS, legacy APO_VAULTS, or single-root env).

    Each vault has its own NOTES_ROOT, INDEX_PATH, and deferred COLLECTION.
    Tool calls pass ``vault=`` (name); empty uses DEFAULT_VAULT.
    """
    global VAULTS, DEFAULT_VAULT
    overrides = _read_runtime_overrides()
    ingest = (
        _pick(overrides, "APO_INGEST_DIR", apo_config.INGEST_DIR) or apo_config.INGEST_DIR
    )
    try:
        default_name, bindings = apo_vaults.load_bindings(force=True)
    except (OSError, ValueError, json.JSONDecodeError) as e:
        raise VaultError(f"vault registry error: {e}") from e

    # Runtime JSON may still override collection for the *default* vault only
    # (legacy single-vault desk). Multi-vault collections come from the discovery registry.
    VAULTS = {}
    for name, b in bindings.items():
        coll = b.collection
        if name == default_name:
            coll = _pick_alias(
                overrides,
                "APO_RUNTIME_COLLECTION",
                "APO_COLLECTION",
                coll,
            ) or coll
        VAULTS[name] = Vault(
            binding=dc_replace(b, collection=coll),
            ingest_dir=ingest,
            deferred=_load_deferred(coll),
        )
    DEFAULT_VAULT = default_name


def _vault(name: str = "") -> Vault:
    key = (name or "").strip() or DEFAULT_VAULT
    v = VAULTS.get(key)
    if v is None:
        raise VaultError(f"unknown vault {key!r}; available: {sorted(VAULTS)}")
    return v


def _bound(v: Vault):
    """Context manager: activate this vault's root+index for core.* calls."""
    return apo_vaults.bind(v.binding)


def _safe_resolve(v: Vault, relative_path: str) -> Path:
    """Resolve a vault-relative path and assert it stays within the vault root."""
    from apo_engine.note_format import has_blocked_dot_segment

    full = (v.root / relative_path).resolve()
    rel = full.relative_to(v.root)  # raises ValueError on traversal
    if has_blocked_dot_segment(rel.as_posix()):  # resolved target, not the name asked for
        raise ValueError(f"path is not a note: {relative_path}")
    return full


def _err(**kw: Any) -> dict:
    return {"ok": False, **kw}


def _top_level_dirs(v: Vault) -> list[str]:
    if not v.root.exists():
        return []
    return sorted(p.name for p in v.root.iterdir() if p.is_dir() and not p.name.startswith("."))


###############################################################################
# Server
###############################################################################

# APO_MCP_AUTH unset (the default for stdio/loopback clients — Claude Code,
# Cursor, each Hermes gateway) -> build_auth_provider_from_env() returns None
# and this is byte-identical to no auth= kwarg at all. Only a dedicated
# instance with APO_MCP_AUTH=google (the public portal endpoint) pays for or
# is gated by auth.
_AUTH_PROVIDER = build_auth_provider_from_env()
mcp = FastMCP("Apo", instructions=_MCP_INSTRUCTIONS, auth=_AUTH_PROVIDER)

# FastMCP wraps middleware with reversed(list): first added = outermost.
# Metrics must sit *outside* validation rewrite so schema rejects are recorded as
# validation_error + error_shape (not raw ValidationError with empty shapes).
# Inner: rewrite opaque Pydantic ValidationError → agent-actionable ToolError
# (FastMCP validates args before tool bodies — see apo_engine.validation_hints).
from apo_engine.agent_validation import AgentValidationMiddleware  # noqa: E402

# Apply discovery argv (``--vault-path``/``--default-vault``/``--collection-root``) before
# the first registry load — unconditional so it applies whether this module is
# launched as ``python server.py --vault …`` or via the ``apo-mcp`` console
# script (which imports this module rather than executing it as __main__).
# parse_known_args() ignores anything it doesn't recognize, so this is a no-op
# for hosts that only set env (import-time hosts like tests) or pass no argv.
import sys as _sys

_sys.argv[:] = apo_vaults.apply_discovery_argv(_sys.argv)

_load_vaults()


def _maybe_warm_query_embed() -> None:
    """Preload the embed backend + hydrate the disk query cache on MCP process start."""
    if not getattr(apo_config, "QUERY_EMBED_WARM_ON_START", True):
        return
    if not VAULTS:
        return
    v = VAULTS.get(DEFAULT_VAULT) or next(iter(VAULTS.values()), None)
    if v is None:
        return
    try:
        from apo_engine import core as apo_core

        with _bound(v):
            apo_core.warm_query_embed()
    except (OSError, RuntimeError, ValueError):
        pass


def _metrics_vault_for_args(args: dict[str, Any]) -> tuple[str, Path | None, str]:
    """Resolve (vault_id, vault_root, collection) for ToolMetricsMiddleware."""
    key = str(args.get("vault") or "").strip() or DEFAULT_VAULT
    v = VAULTS.get(key)
    if v is not None:
        return v.name, v.root, v.collection
    if VAULTS:
        dv = VAULTS.get(DEFAULT_VAULT)
        if dv is not None:
            return dv.name, dv.root, dv.collection
    root_s = os.environ.get("APO_NOTES_ROOT", "").strip()
    coll = apo_config.env_alias("APO_RUNTIME_COLLECTION", "APO_COLLECTION") or key or "default"
    return key, Path(root_s).expanduser() if root_s else None, coll


from apo_engine.tool_metrics_middleware import ToolMetricsMiddleware  # noqa: E402
from apo_engine.session_context_middleware import SessionContextMiddleware  # noqa: E402

mcp.add_middleware(SessionContextMiddleware())
mcp.add_middleware(
    ToolMetricsMiddleware(vault_resolver=_metrics_vault_for_args)
)
# Between metrics and validation: metrics records the arguments the agent sent
# (so alias use is counted); validation sees the coerced ones.
from apo_engine.arg_coercion_middleware import ArgCoercionMiddleware  # noqa: E402

mcp.add_middleware(ArgCoercionMiddleware())
mcp.add_middleware(AgentValidationMiddleware())
# Innermost: runs after validation sees the caller's original args; enforces
# a token client's vault scope (no-op for unscoped callers).
from apo_engine.vault_scope import VaultScopeMiddleware, scoped_vault_ids  # noqa: E402

mcp.add_middleware(VaultScopeMiddleware(lambda: VAULTS.keys()))

# Token-auth instances also serve /admin/clients: issue / rescope / rotate /
# revoke scoped clients, for admin clients only (apo_engine.token_admin).
from apo_engine.mcp_auth import StaticBearerTokenVerifier  # noqa: E402

if isinstance(mcp.auth, StaticBearerTokenVerifier):
    from apo_engine.token_admin_http import register_admin_routes  # noqa: E402

    register_admin_routes(mcp, mcp.auth, os.environ["APO_MCP_TOKENS_FILE"], lambda: VAULTS.keys())

# Index backend connects lazily per vault (registry loaded above).


###############################################################################
# Admin ops (invoked via apo_admin — not top-level MCP tools)
###############################################################################


def _reload_config_sync() -> dict:
    _load_vaults()
    apo_ops._reset_search_fanout_pool()
    # Nudge multi-vault watcher to hot-add any new vaults from the registry.
    try:
        from apo_engine import deferred as index_deferred

        index_deferred.touch_registry_wake()
    except Exception:
        pass
    return {
        "ok": True,
        "default_vault": DEFAULT_VAULT,
        "vaults": {
            name: {
                "root": str(v.root),
                "index": str(v.index_path),
                "collection": v.collection,
                "ingest_dir": v.ingest_dir,
            }
            for name, v in VAULTS.items()
        },
        "runtime_file": str(_runtime_config_path()),
        "registry_wake": True,
    }



def _delete_note_sync(
    path: str, vault: str = "", expected_mtime: float | None = None
) -> dict:
    return apo_ops.delete_note(path, vault=vault, expected_mtime=expected_mtime)


def _memory_status_sync() -> dict:
    vaults: dict[str, Any] = {}
    for name, v in VAULTS.items():
        info: dict[str, Any] = {
            "root": str(v.root),
            "root_exists": v.root.exists(),
            "index_path": str(v.index_path),
            "collection": v.collection,
            "ingest_dir": v.ingest_dir,
            "default": name == DEFAULT_VAULT,
            "deferred_queue": len(v.deferred),
        }
        try:
            with _bound(v):
                info["indexed_chunks"] = apo_core.count_chunks()
            info["index"] = "ok"
        except Exception as e:
            info["index"] = f"error: {e}"
        vaults[name] = info

    from apo_engine import deprecations

    return {
        "deprecated_env": dict(deprecations.DEPRECATED_ENV),
        "ok": True,
        "version": apo_version,
        "default_vault": DEFAULT_VAULT,
        "vaults": vaults,
        "watcher": apo_ops.watcher_status(),
        "index_visibility": apo_ops.index_visibility(),
        "runtime_file": str(_runtime_config_path()),
    }


def _git_sync_admin(params: dict[str, Any], *, vault: str = "") -> dict:
    action = str(params.get("action") or "status").strip()
    message = str(params.get("message") or "")
    v = vault or str(params.get("vault") or "")
    return apo_ops.git_sync_op(action, message=message, vault=v)


def _list_refs_admin(params: dict[str, Any], *, vault: str = "") -> dict:
    v = vault or str(params.get("vault") or "")
    kind = str(params.get("kind") or "heads")
    return apo_ops.list_refs_op(vault=v, kind=kind)


def _delete_note_admin(params: dict[str, Any], *, vault: str = "") -> dict:
    path = params.get("path")
    if not isinstance(path, str) or not path.strip():
        return _err(error="bad_request", message="parameters.path string required")
    v = vault or str(params.get("vault") or "")
    expected = params.get("expected_mtime")
    if expected is not None and (
        isinstance(expected, bool) or not isinstance(expected, (int, float))
    ):
        return _err(error="bad_request", message="parameters.expected_mtime must be a number")
    out = _delete_note_sync(path.strip(), vault=v, expected_mtime=expected)
    from apo_engine import deprecations

    return deprecations.mark(out, "apo_admin.delete_note", tool="apo_admin") if isinstance(out, dict) else out


def _reindex_admin(params: dict[str, Any], *, vault: str = "") -> dict:
    """Delegates the actual mechanic to ``ops.reindex`` (shared with ``apo-engine index``);
    this wrapper only keeps the server's per-process ``VAULTS[...].deferred`` bookkeeping
    (used by ``memory_status``) in sync with whichever queue got signaled/drained."""
    mode = str(params.get("mode") or "flush").strip().lower()
    v_name = vault or str(params.get("vault") or "")
    if mode not in ("flush", "rebuild"):
        return _err(error="bad_request", message="mode must be flush or rebuild")
    force = bool(params.get("force"))
    wait = bool(params.get("wait"))
    timeout = float(params.get("timeout") or 30.0)

    out = apo_ops.reindex(vault=v_name, mode=mode, force=force, wait=wait, timeout=timeout)
    if not out.get("ok"):
        return out

    if mode == "flush":
        try:
            targets = list(VAULTS.values()) if not v_name.strip() else [_vault(v_name)]
        except VaultError:
            targets = []
        for v in targets:
            v.deferred = index_deferred.load_index_queue(v.collection)
    else:
        try:
            v = _vault(v_name)
        except VaultError:
            v = None
        if v is not None:
            v.deferred.clear()
            index_deferred.save_index_queue(v.collection, set())
    return out


def _memory_status_admin(_params: dict[str, Any], *, vault: str = "") -> dict:
    del vault
    from apo_engine import deprecations

    return deprecations.mark(_memory_status_sync(), "apo_admin.memory_status", tool="apo_admin")


def _status_admin(_params: dict[str, Any], *, vault: str = "") -> dict:
    del vault
    return _memory_status_sync()


def _lint_fix_admin(params: dict[str, Any], *, vault: str = "") -> dict:
    v = vault or str(params.get("vault") or "")
    return apo_ops.vault_op("lint", vault=v, folder=str(params.get("folder") or ""), fix=True, confirm=True,
                            limit=int(params.get("limit") or 50), _route="admin")


def _vault_clone_admin(params: dict[str, Any], *, vault: str = "") -> dict:
    v = vault or str(params.get("vault") or "")
    return apo_ops.vault_op("clone", vault=v, to=str(params.get("to") or ""),
                            dry_run=bool(params.get("dry_run")), confirm=True, _route="admin")


def _import_note_admin(params: dict[str, Any], *, vault: str = "") -> dict:
    src = str(params.get("src") or "").strip()
    dst = str(params.get("dst") or "").strip()
    if not src or not dst:
        return _err(error="bad_request", message="parameters.src and parameters.dst are required")
    # Copy only: a src inside this vault is a move, which is move_note's job.
    in_vault = not (os.path.isabs(src) or ":" in src)
    if not in_vault and os.path.isabs(src):
        real = os.path.realpath(src)
        in_vault = any(real.startswith(os.path.realpath(str(v.root)) + os.sep) for v in VAULTS.values())
    if in_vault:
        return _err(error="bad_request", message="import_note copies from a host file or another vault; "
                    "to move a note inside its vault use move_note")
    fields = params.get("fields")
    return apo_ops.place_note(src, dst, overwrite=bool(params.get("overwrite")),
                              fields=fields if isinstance(fields, dict) else None,
                              vault=vault or str(params.get("vault") or ""),
                              allow_cross_vault=":" in src and not os.path.isabs(src))


def _index_health_admin(params: dict[str, Any], *, vault: str = "") -> dict:
    v = vault or str(params.get("vault") or "")
    return apo_ops.index_health(vault=v)


def _reload_config_admin(_params: dict[str, Any], *, vault: str = "") -> dict:
    del vault
    return _reload_config_sync()


_ADMIN_HANDLERS: dict[str, apo_admin_ops.AdminHandler] = {
    "reload_config": _reload_config_admin,
    "memory_status": _memory_status_admin,
    "status": _status_admin,
    "lint_fix": _lint_fix_admin,
    "vault_clone": _vault_clone_admin,
    "import_note": _import_note_admin,
    "index_health": _index_health_admin,
    "reindex": _reindex_admin,
    "delete_note": _delete_note_admin,
    "git_sync": _git_sync_admin,
    "list_refs": _list_refs_admin,
}


###############################################################################
# Tools — writing (delegate to ops)
###############################################################################


_FM_HASH_DESC = (
    "frontmatter_hash from a read: a frontmatter-only write proceeds when mtime is stale but this still matches."
)
_BODY_HASH_DESC = "body_hash from a read: same, for body ops."
_CONTENT_HASH_DESC = "content_hash from read_note(heading= or chunk_hash=): same, for that one section."

_EXPECTED_MODIFIED_DESC = "modified (mtime) from your last read/write of this path. Stale → stale_write; re-read, retry."
_EXPECTED_MTIME_DESC = "0.45 name of expected_modified (refused in 1.0)."

_VAULT_REL_PATH_DESC = "Vault-relative path, or vault_id:rel (work:areas/x.md)."

_VAULT_FOLDER_DESC = "Folder scope; may be vault_id:rel."

_VAULT_ARG_DESC = "Vault id; omit when the path carries vault_id: or for the default vault."

_READ_NOTE_PATH_DESC = _VAULT_REL_PATH_DESC + " XOR with chunk_hash."
_READ_NOTE_CHUNK_HASH_DESC = "Section anchor from search_notes hits (XOR with path)."
_READ_NOTE_FORCE_DESC = "chunk_hash mode: return full section above preview threshold."
_READ_NOTE_FIELDS_DESC = "Optional frontmatter projection; [] omits frontmatter key."
_READ_NOTE_REF_DESC = (
    "Path mode only: read a git blob at this ref (branch/bookmark/OID) "
    "from the vault root repo. Read-only; not compatible with chunk_hash=. "
    "For jj WIP preview, pass the exported feature bookmark."
)


@mcp.tool(annotations=_MUTATE)
async def write_note(
    path: Annotated[str, Field(description=_VAULT_REL_PATH_DESC)],
    content: Annotated[
        str | None,
        Field(description="Markdown body only (no --- fence; put properties in frontmatter=). XOR sections[]."),
    ] = None,
    sections: Annotated[
        list[dict] | None,
        Field(
            description=(
                "Structured body (XOR content=): [{heading, content, content_type}]. "
                "content_type is markdown (default), csv, or json/table_json — CSV/JSON "
                "serialize to a GFM table indexed as table rows."
            ),
        ),
    ] = None,
    frontmatter: Annotated[
        dict | None,
        Field(description="Properties as an object, e.g. {title, status, tags}. Use with content=; Apo writes the YAML fence."),
    ] = None,
    expected_mtime: Annotated[
        float | None,
        Field(description=_EXPECTED_MTIME_DESC),
    ] = None,
    expected_modified: Annotated[
        float | None,
        Field(description=_EXPECTED_MODIFIED_DESC),
    ] = None,
    expected_frontmatter_hash: Annotated[
        str | None,
        Field(description=_FM_HASH_DESC),
    ] = None,
    expected_body_hash: Annotated[
        str | None,
        Field(description=_BODY_HASH_DESC),
    ] = None,
    expected_content_hash: Annotated[
        str | None,
        Field(description=_CONTENT_HASH_DESC),
    ] = None,
    overwrite: Annotated[bool, Field(description="Replace an existing note without expected_modified (1.0 requires one of the two).")] = False,
    vault: Annotated[str, Field(description=_VAULT_ARG_DESC)] = "",
) -> dict:
    """Create or overwrite a note: frontmatter={...} for properties, content= for the markdown body. Prefer append_note / patch_note for edits."""
    guard, refused, old_guard = fc.resolve_guard(expected_mtime, expected_modified)
    if refused is not None:
        return refused
    out = await asyncio.to_thread(
        apo_ops.write_note,
        path,
        content,
        sections=sections,
        frontmatter=frontmatter,
        expected_mtime=guard,
        expected_frontmatter_hash=expected_frontmatter_hash,
        expected_body_hash=expected_body_hash,
        expected_content_hash=expected_content_hash,
        vault=vault,
        overwrite=overwrite,
    )
    return fc.finish_write(out, tool="write_note", used_old_guard=old_guard)


@mcp.tool(annotations=_WRITE)
async def append_note(
    text: Annotated[
        str | None,
        Field(description="Body to append (required). Do not repeat the heading."),
    ] = None,
    path: Annotated[str, Field(description=_VAULT_REL_PATH_DESC)] = "",
    heading: str | None = None,
    chunk_hash: str | None = None,
    position: Literal["end", "start"] = "end",
    create: bool = False,
    expected_mtime: Annotated[
        float | None,
        Field(description=_EXPECTED_MTIME_DESC),
    ] = None,
    expected_modified: Annotated[
        float | None,
        Field(description=_EXPECTED_MODIFIED_DESC),
    ] = None,
    expected_frontmatter_hash: Annotated[
        str | None,
        Field(description=_FM_HASH_DESC),
    ] = None,
    expected_body_hash: Annotated[
        str | None,
        Field(description=_BODY_HASH_DESC),
    ] = None,
    expected_content_hash: Annotated[
        str | None,
        Field(description=_CONTENT_HASH_DESC),
    ] = None,
    vault: Annotated[str, Field(description=_VAULT_ARG_DESC)] = "",
) -> dict:
    """Preferred add for prose. Use text=. Anchor: chunk_hash → heading → EOF. List/log item → patch_note add_item."""
    guard, refused, old_guard = fc.resolve_guard(expected_mtime, expected_modified)
    if refused is not None:
        return refused
    out = await asyncio.to_thread(
        apo_ops.append_note,
        path,
        text,
        heading=heading,
        chunk_hash=chunk_hash,
        position=position,
        create=create,
        expected_mtime=guard,
        expected_frontmatter_hash=expected_frontmatter_hash,
        expected_body_hash=expected_body_hash,
        expected_content_hash=expected_content_hash,
        vault=vault,
    )
    return fc.finish_write(out, tool="append_note", used_old_guard=old_guard)


@mcp.tool(annotations=_MUTATE)
async def patch_note(
    path: Annotated[
        str,
        Field(description=_VAULT_REL_PATH_DESC + " Omit for place-only ops."),
    ] = "",
    ops: Annotated[
        list[PatchNoteOp] | None,
        Field(description=OPS_FIELD_DESC),
    ] = None,
    strict: Annotated[bool | None, Field(description="All ops or none. Default: best-effort now, strict in 1.0.")] = None,
    dry_run: bool = False,
    verbose: bool = False,
    expected_mtime: Annotated[
        float | None,
        Field(description=_EXPECTED_MTIME_DESC),
    ] = None,
    expected_modified: Annotated[
        float | None,
        Field(description=_EXPECTED_MODIFIED_DESC),
    ] = None,
    expected_frontmatter_hash: Annotated[
        str | None,
        Field(description=_FM_HASH_DESC),
    ] = None,
    expected_body_hash: Annotated[
        str | None,
        Field(description=_BODY_HASH_DESC),
    ] = None,
    expected_content_hash: Annotated[
        str | None,
        Field(description=_CONTENT_HASH_DESC),
    ] = None,
    vault: Annotated[str, Field(description=_VAULT_ARG_DESC)] = "",
) -> dict:
    """Mutate frontmatter/sections or place (ops place). path+ops or place-only ops."""
    guard, refused, old_guard = fc.resolve_guard(expected_mtime, expected_modified)
    if refused is not None:
        return refused
    out = await asyncio.to_thread(
        apo_ops.patch_entry,
        path=path,
        ops=ops,
        items=None,
        strict=strict,
        dry_run=dry_run,
        verbose=verbose,
        expected_mtime=guard,
        expected_frontmatter_hash=expected_frontmatter_hash,
        expected_body_hash=expected_body_hash,
        expected_content_hash=expected_content_hash,
        vault=vault,
    )
    return fc.finish_write(out, tool="patch_note", used_old_guard=old_guard)


@mcp.tool(annotations=_WRITE)
async def move_note(
    src: str,
    dst: Annotated[str, Field(description="New path, same vault.")],
    overwrite: Annotated[bool, Field(description="Replace a note at dst.")] = False,
    expected_mtime: Annotated[float | None, Field(description=_EXPECTED_MTIME_DESC)] = None,
    expected_modified: Annotated[float | None, Field(description="src modified (mtime) from your last read.")] = None,
    vault: Annotated[str, Field(description=_VAULT_ARG_DESC)] = "",
) -> dict:
    """Move or rename a note inside its vault (backlinks are not rewritten)."""
    guard, refused, old_guard = fc.resolve_guard(expected_mtime, expected_modified)
    if refused is not None:
        return refused
    out = await asyncio.to_thread(
        apo_ops.move_note, src, dst, overwrite=overwrite, expected_mtime=guard, vault=vault
    )
    return fc.finish_write(out, tool="move_note", used_old_guard=old_guard)


@mcp.tool(annotations=_MUTATE)
async def delete_note(
    path: str,
    expected_mtime: Annotated[float | None, Field(description=_EXPECTED_MTIME_DESC)] = None,
    expected_modified: Annotated[float | None, Field(description="modified (mtime) from your last read.")] = None,
    vault: Annotated[str, Field(description=_VAULT_ARG_DESC)] = "",
) -> dict:
    """Delete a note."""
    guard, refused, old_guard = fc.resolve_guard(expected_mtime, expected_modified)
    if refused is not None:
        return refused
    out = await asyncio.to_thread(_delete_note_sync, path, vault=vault, expected_mtime=guard)
    return fc.finish_write(out, tool="delete_note", used_old_guard=old_guard)


@mcp.tool(annotations=_MUTATE)
async def patch_table(
    path: Annotated[str, Field(description=_VAULT_REL_PATH_DESC)],
    ops: Annotated[list[TablePatchOp], Field(description=TABLE_OPS_FIELD_DESC)],
    strict: bool = False,
    dry_run: bool = False,
    verbose: bool = False,
    expected_mtime: Annotated[
        float | None,
        Field(description=_EXPECTED_MTIME_DESC),
    ] = None,
    expected_modified: Annotated[
        float | None,
        Field(description=_EXPECTED_MODIFIED_DESC),
    ] = None,
    expected_content_hash: Annotated[
        str | None,
        Field(description="content_hash from read_note; a whole-note hash (or fresh expected_mtime) covers row ops."),
    ] = None,
    vault: Annotated[str, Field(description=_VAULT_ARG_DESC)] = "",
) -> dict:
    """GFM table row/cell mutators. Anchor from search table_row hits or read_note(format=row)."""
    guard, refused, old_guard = fc.resolve_guard(expected_mtime, expected_modified)
    if refused is not None:
        return refused
    out = await asyncio.to_thread(
        apo_ops.patch_note,
        path,
        ops,
        strict=strict,
        dry_run=dry_run,
        verbose=verbose,
        expected_mtime=guard,
        expected_content_hash=expected_content_hash,
        vault=vault,
    )
    return fc.finish_write(out, tool="patch_table", used_old_guard=old_guard)


###############################################################################
# Tools — reading & search (delegate to ops)
###############################################################################


@mcp.tool(annotations=_RO)
async def read_note(
    path: Annotated[str, Field(description=_READ_NOTE_PATH_DESC)] = "",
    chunk_hash: Annotated[
        str | None,
        Field(description=_READ_NOTE_CHUNK_HASH_DESC),
    ] = None,
    heading: str | None = None,
    vault: Annotated[str, Field(description=_VAULT_ARG_DESC)] = "",
    start_line: int | None = None,
    end_line: int | None = None,
    max_chars: int | None = None,
    force: Annotated[bool, Field(description=_READ_NOTE_FORCE_DESC)] = False,
    fields: Annotated[
        list[str] | None,
        Field(description=_READ_NOTE_FIELDS_DESC),
    ] = None,
    raw: Annotated[
        bool,
        Field(
            description=(
                "Path mode: byte-exact file text (or line slice). "
                "Default returns body only with frontmatter sidecar."
            ),
        ),
    ] = False,
    mode: Annotated[
        str,
        Field(
            description="Path mode: auto = body + size tip; toc = outline, no body; section.",
            json_schema_extra={"enum": ["auto", "toc", "section"]},
        ),
    ] = "auto",
    format: Annotated[
        str,
        Field(
            description=(
                "chunk_hash mode: json = table {headers, rows}; row = table_row {columns, row_key}; "
                "node = mermaid_node {id, label, subgraph, diagram_id}."
            ),
            json_schema_extra={"enum": ["markdown", "json", "row", "node"]},
        ),
    ] = "markdown",
    sibling: Annotated[
        str | None,
        Field(description="chunk_hash mode: hop to the same-depth section/row.",
              json_schema_extra={"enum": ["prev", "next"]}),
    ] = None,
    siblings: Annotated[
        bool,
        Field(description="chunk_hash mode: include full same-depth siblings[] list (default off)."),
    ] = False,
    lint: Annotated[
        bool,
        Field(
            description=(
                "Path mode: when true, attach corpus flaws[] for this note "
                "(links/usage/format). Default off."
            ),
        ),
    ] = False,
    ref: Annotated[str, Field(description=_READ_NOTE_REF_DESC)] = "",
) -> dict:
    """Read by path or search hit chunk_hash. Search → read_note(chunk_hash=)."""
    return fc.add_reply_twins(await asyncio.to_thread(
        apo_ops.read_note,
        path,
        chunk_hash=chunk_hash,
        heading=heading,
        vault=vault,
        start_line=start_line,
        end_line=end_line,
        max_chars=max_chars,
        raw=raw,
        force=force,
        fields=fields,
        mode=mode,
        format=format,
        sibling=sibling,
        siblings=siblings,
        lint=lint,
        ref=ref,
    ))


@mcp.tool(annotations=_RO)
async def search_notes(
    query: str,
    folder: Annotated[str, Field(description=_VAULT_FOLDER_DESC)] = "",
    folders: Annotated[
        list[str] | None,
        Field(
            description=(
                "Multi-folder scope (XOR with folder=). Merge by score. "
                "Each entry may be vault_id:rel (same gate as folder=)."
            ),
        ),
    ] = None,
    vault: Annotated[str, Field(description=_VAULT_ARG_DESC)] = "",
    vaults: Annotated[
        list[str] | None,
        Field(
            description=(
                "Fan-out across named vaults (separate indexes); merge by score. "
                "Do not combine with vault=."
            ),
        ),
    ] = None,
    snippet_chars: Annotated[
        int,
        Field(description="Hit preview length (default 240). 0 = full chunk text."),
    ] = _DEFAULT_SEARCH_SNIPPET,
    limit: Annotated[
        int | None,
        Field(description="Max hits (default 5)."),
    ] = None,
    offset: Annotated[
        int,
        Field(description="Skip this many top hits for pagination; response carries has_more."),
    ] = 0,
    exclude: Annotated[
        list[str] | None,
        Field(
            description=(
                "Optional path globs to drop. When omitted and folder= is empty, "
                "vault search-contract defaults apply (response carries default_exclude)."
            ),
        ),
    ] = None,
    ref: Annotated[
        str,
        Field(
            description=(
                "Read-only git tip at the vault registry root. FTS-only over note "
                "bodies (no embeddings / chunk_hash). Follow up with read_note(path, ref=)."
            ),
        ),
    ] = "",
    expand: Annotated[
        bool,
        Field(description="RRF-fuse lex+vec sub-queries (+ LLM hyde if APO_QUERY_EXPAND=1). No ref="),
    ] = False,
    intent: Annotated[str, Field(description="Disambiguation context for expand=")] = "",
    explain: Annotated[
        bool,
        Field(
            description=(
                "Include per-hit fusion breakdown (fts/vec ranks, boosts) and "
                "path_context tree on every result."
            ),
        ),
    ] = False,
) -> dict:
    """Hybrid search. Hits include chunk_hash — read more via read_note(chunk_hash=).

    With ref=, FTS-only over a git tip (no embeddings); follow up with read_note(path, ref=).
    """
    return await asyncio.to_thread(
        apo_ops.search,
        query,
        folder=folder,
        folders=folders,
        vault=vault,
        vaults=vaults,
        snippet_chars=snippet_chars,
        limit=limit,
        offset=offset,
        exclude=exclude,
        ref=ref,
        expand=expand,
        intent=intent,
        explain=explain,
    )


@mcp.tool(annotations=_RO)
async def graph_neighbors(
    path: Annotated[str, Field(description=_VAULT_REL_PATH_DESC)],
    depth: Annotated[int, Field(description="Traversal hops (1–3).")] = 1,
    direction: Annotated[
        str,
        Field(description="in = backlinks, out = outlinks.", json_schema_extra={"enum": ["in", "out", "both"]}),
    ] = "both",
    limit: int = 50,
    offset: int = 0,
    vault: Annotated[str, Field(description=_VAULT_ARG_DESC)] = "",
    kinds: Annotated[
        list[str] | None,
        Field(description="Edge kinds: wikilink, md_link, related, supersedes, source, resource."),
    ] = None,
) -> dict:
    """Typed link graph from a note (wiki, markdown, frontmatter links) — index-backed."""
    return await asyncio.to_thread(
        apo_ops.graph_neighbors,
        path,
        depth=depth,
        direction=direction,
        limit=limit,
        offset=offset,
        vault=vault,
        kinds=kinds,
    )


@mcp.tool(annotations=_RO)
async def filter_notes(
    where: Annotated[
        dict | None,
        Field(
            description=(
                "Frontmatter predicate (canonical). Omit or {} = all in folder; "
                "else field→scalar or {$eq,$ne,$lt,$lte,$gt,$gte,$contains,$exists,$in,$elemMatch}. "
                "Nested keys: todos.status (any list element). "
                'List-of-dicts: {"todos": {"$elemMatch": {"status": "pending"}}} '
                "(AND on one element). "
                'Example: {"status": {"$in": ["active", "waiting"]}}.'
            ),
        ),
    ] = None,
    folder: Annotated[str, Field(description=_VAULT_FOLDER_DESC)] = "",
    limit: int = 20,
    vault: Annotated[str, Field(description=_VAULT_ARG_DESC)] = "",
    offset: int = 0,
    fields: Annotated[
        list[str] | None,
        Field(
            description=(
                "Optional frontmatter key projection. Default=full. "
                "Status sweeps: [\"status\",\"okf_type\",\"last_checked\",\"title\"]."
            ),
        ),
    ] = None,
    sort: Annotated[
        str,
        Field(
            description=(
                "Catalog sort key. Default modified (file mtime; \"mtime\" is its 0.45 name). Pass a safe frontmatter key "
                "(e.g. last_activity) for oldest/newest-by-field sweeps. "
                "Missing values sort last. Response includes has_more."
            ),
        ),
    ] = "modified",
    order: Annotated[
        Literal["asc", "desc"],
        Field(description="Sort direction (default desc — newest/largest first)."),
    ] = "desc",
    ref: Annotated[
        str,
        Field(
            description=(
                "Optional git ref (branch/bookmark/OID) at the vault root. "
                "Projects a frontmatter-only catalog from that tree (no embeddings). "
                "For jj feature WIP, pass the exported bookmark; omit to query the "
                "indexed working tree."
            ),
        ),
    ] = "",
) -> dict:
    """Frontmatter catalog (no embeddings). Prefer where=; omit where or pass {} to list."""
    old_sort = sort == "mtime"
    if old_sort and deprecations.strict_mode():
        return deprecations.refusal("filter_notes.sort_mtime")
    out = await asyncio.to_thread(
        apo_ops.filter_notes,
        where,
        folder=folder,
        limit=limit,
        vault=vault,
        offset=offset,
        fields=fields,
        # 1.0 name of the file-mtime catalog column (as on develop).
        sort="mtime" if sort == "modified" else sort,
        order=order,
        ref=ref,
    )
    if old_sort and isinstance(out, dict):
        deprecations.mark(out, "filter_notes.sort_mtime", tool="filter_notes")
    return out


@mcp.tool(annotations=_RO)
async def backlinks(
    path: Annotated[str, Field(description=_VAULT_REL_PATH_DESC)],
    limit: int = 100,
    offset: int = 0,
    vault: Annotated[str, Field(description=_VAULT_ARG_DESC)] = "",
) -> dict:
    """Inbound [[wiki-links]] to this path/stem/title. Removed in 1.0: use graph_neighbors(direction="in")."""
    if deprecations.strict_mode():
        return deprecations.refusal("mcp.backlinks")
    out = await asyncio.to_thread(apo_ops.backlinks, path, limit=limit, offset=offset, vault=vault)
    return deprecations.mark(out, "mcp.backlinks", tool="backlinks") if isinstance(out, dict) else out


@mcp.tool(annotations=_RO)
async def history(
    limit: int = 10,
    offset: Annotated[
        int,
        Field(description="Browse only: skip this many newest notes for pagination (has_more in response)."),
    ] = 0,
    folder: Annotated[str, Field(description=_VAULT_FOLDER_DESC)] = "",
    path: Annotated[
        str,
        Field(
            description=(
                _VAULT_REL_PATH_DESC
                + " When set and the vault has an active git contract + .git, returns commits. "
                "Empty → browse newest notes by mtime (optional folder=/since=/until=/preview=)."
            ),
        ),
    ] = "",
    vault: Annotated[str, Field(description=_VAULT_ARG_DESC)] = "",
    since: Annotated[
        str,
        Field(description="Browse only: mtime lower bound (YYYY-MM-DD or ISO datetime, local time for date-only)."),
    ] = "",
    until: Annotated[
        str,
        Field(description="Browse only: mtime upper bound (YYYY-MM-DD = end of that local day, or ISO datetime)."),
    ] = "",
    preview: Annotated[
        Literal["first", "last"],
        Field(
            description=(
                "Browse only: which chunk feeds first_line/chunk_hash — "
                "first (default, ord 0) or last (tail; use for session logs)."
            ),
        ),
    ] = "first",
    heading: Annotated[
        str,
        Field(
            description=(
                "Browse only: scope chunk pick to this governing heading "
                "(e.g. Session log) before applying preview=first|last."
            ),
        ),
    ] = "",
    exclude: Annotated[
        list[str] | None,
        Field(description="Browse only: path globs to drop (same rules as search_notes exclude)."),
    ] = None,
    fields: Annotated[
        list[str] | None,
        Field(
            description=(
                "Browse only: optional frontmatter key projection on each note "
                "(omit to skip frontmatter; [] = empty object)."
            ),
        ),
    ] = None,
) -> dict:
    """Browse newest notes by mtime (digest filters), or file-level git history when path= is set."""
    return await asyncio.to_thread(
        apo_ops.history,
        limit=limit,
        offset=offset,
        folder=folder,
        path=path,
        vault=vault,
        since=since,
        until=until,
        preview=preview,
        heading=heading,
        exclude=exclude,
        fields=fields,
    )


@mcp.tool(
    annotations={
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
async def vault(
    request: Annotated[VaultAction, Field(description=VAULT_ACTION_FIELD_DESC)],
) -> dict:
    """Vault registry, contracts, desk projection, KPIs, corpus lint, system/ clone, link-graph export."""
    kwargs = request.model_dump(mode="python", exclude={"action"})
    return await asyncio.to_thread(apo_ops.vault_op, request.action, **kwargs)


@mcp.tool(annotations=_MUTATE)
async def apo_admin(
    action: Annotated[
        str | None,
        Field(
            description=(
                "list | describe | invoke"
            ),
        ),
    ] = None,
    name: Annotated[
        str | None,
        Field(description="Admin capability id (required for describe / invoke)."),
    ] = None,
    parameters: Annotated[
        dict[str, Any] | None,
        Field(
            description=(
                "invoke only: nested args for the target capability (not alongside "
                "top-level invoke fields except vault)."
            ),
        ),
    ] = None,
    confirm: Annotated[
        bool,
        Field(
            description=(
                "invoke: true for delete_note, reindex(mode=rebuild or force), "
                "git_sync(run|pull|rebase|heal)."
            ),
        ),
    ] = False,
    vault: Annotated[
        str,
        Field(description="Optional vault name for invoke (overrides parameters.vault)."),
    ] = "",
) -> dict:
    """Engine admin ops: list/describe capabilities; invoke with confirm=true when destructive."""
    act = apo_admin_ops.resolve_action(action, name, parameters, confirm)
    if act == "list":
        return await asyncio.to_thread(apo_admin_ops.admin_list)
    if act == "describe":
        if not (name or "").strip():
            return _err(error="bad_request", message="name required for action=describe")
        return await asyncio.to_thread(apo_admin_ops.admin_describe, name.strip())
    if act == "invoke":
        if not (name or "").strip():
            return _err(error="bad_request", message="name required for action=invoke")
        return await asyncio.to_thread(
            apo_admin_ops.admin_invoke,
            name.strip(),
            parameters=parameters,
            confirm=confirm,
            vault=vault,
            handlers=_ADMIN_HANDLERS,
        )
    return _err(
        error="bad_action",
        message="action must be list|describe|invoke",
    )


###############################################################################
# CLI-shaped aliases — same function object as the canonical ``*_note`` tool.
###############################################################################

_ALIAS_ANNOTATIONS = {
    "write_note": _MUTATE,
    "append_note": _WRITE,
    "patch_note": _MUTATE,
    "read_note": _RO,
    "search_notes": _RO,
    "filter_notes": _RO,
}
assert set(_ALIAS_ANNOTATIONS) == set(TOOL_ALIASES.values())

for _alias, _canonical in TOOL_ALIASES.items():
    _fn = globals()[_canonical]
    mcp.tool(
        _fn,
        name=_alias,
        description=f"{(_fn.__doc__ or '').strip()} Alias of {_canonical}.",
        tags={ALIAS_TAG},
        annotations=_ALIAS_ANNOTATIONS[_canonical],
    )
del _alias, _canonical, _fn

mcp.add_middleware(AliasListingMiddleware())
# Lean published schemas (nullable optionals collapse); validation is unchanged.
from apo_engine.schema_slim import SchemaSlimMiddleware  # noqa: E402

mcp.add_middleware(SchemaSlimMiddleware())


###############################################################################
# Resources
###############################################################################


@mcp.resource("note://{vault}/{path*}", mime_type="text/markdown")
def note_resource(vault: str, path: str) -> str:
    """Raw markdown via MCP resource URI note://<vault>/<relative-path>. Prefer read_note for agents."""
    from apo_engine.note_format import is_exposed_note_rel

    if not is_exposed_note_rel(path):
        raise ValueError(f"path is not a note: {path}")
    v = _vault(vault)
    full = _safe_resolve(v, path)
    if not full.is_file():
        raise FileNotFoundError(f"note not found: {vault}/{path}")
    return full.read_text(encoding="utf-8")


@mcp.resource("apo://vaults", mime_type="application/json")
@mcp.resource("memory://vaults", mime_type="application/json")  # deprecated name; removed in 1.0
def vaults_resource() -> dict:
    """Registered vaults (roots, collections, top-level dirs) via memory://vaults."""
    return {
        "default_vault": DEFAULT_VAULT,
        "vaults": {
            name: {
                "root": str(v.root),
                "collection": v.collection,
                "ingest_dir": v.ingest_dir,
                "top_level_dirs": _top_level_dirs(v),
            }
            for name, v in VAULTS.items()
            if name in scoped_vault_ids(VAULTS.keys())
        },
    }


###############################################################################
# Entry point
###############################################################################

def _csv_env(name: str) -> list[str] | None:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return None
    return [p.strip() for p in raw.split(",") if p.strip()]


def _require_safe_http_bind(host: str, *, auth_provider: object | None) -> None:
    """Reject unauthenticated HTTP unless the bind host is explicit loopback."""
    if auth_provider is not None:
        return
    value = (host or "").strip().lower()
    if value == "localhost":
        return
    try:
        address = ipaddress.ip_address(value)
    except ValueError as exc:
        raise RuntimeError(
            "unauthenticated HTTP requires an explicit loopback bind host"
        ) from exc
    if address == ipaddress.ip_address("::1"):
        return
    if isinstance(address, ipaddress.IPv4Address) and address in ipaddress.ip_network(
        "127.0.0.0/8"
    ):
        return
    raise RuntimeError("unauthenticated HTTP requires an explicit loopback bind host")


def _start_query_embed_warm() -> threading.Thread:
    """Warm off the main thread: the Ollama preload is a blocking network call."""
    t = threading.Thread(target=_maybe_warm_query_embed, name="apo-embed-warm", daemon=True)
    t.start()
    return t


def main() -> None:
    os.environ.setdefault("APO_SURFACE", "mcp")  # deprecation counts by surface
    # Default: stdio, one subprocess per client (Claude Code, Cursor, each Hermes
    # gateway) — matches how every client's mcp_servers.apo entry launches this file
    # today. APO_MCP_TRANSPORT=http instead runs a shared, long-lived server multiple
    # clients can point at (qmd's `qmd mcp --http --daemon` pattern — avoids each
    # client cold-loading its own copy of everything process-local: the bindings
    # cache, the embed model, tool_metrics state).
    #
    # DNS-rebinding protection is FastMCP's built-in HostOriginProtection, not
    # hand-rolled here — matching qmd's own fix for the same class of bug
    # (github.com/tobi/qmd CHANGELOG #881: binding to loopback alone doesn't stop a
    # browser page from re-pointing its hostname at 127.0.0.1 and reading an
    # unauthenticated local server). BUT FastMCP ships it OFF by default
    # (`host_origin_protection=False`, its own docstring says "for compatibility") —
    # passing transport kwargs without it is silently unprotected, verified by an
    # actual hostile-Origin request getting 200 before this line was added. Explicit
    # "auto" here: validates Host always, validates Origin whenever the bound host is
    # loopback or an explicit allow-list is set — loopback is always implicitly
    # trusted underneath (FastMCP's DEFAULT_HOSTS), APO_MCP_ALLOWED_HOSTS /
    # APO_MCP_ALLOWED_ORIGINS (comma-separated) only ever *add* a non-loopback
    # client, never replace the loopback defaults.
    transport = (os.environ.get("APO_MCP_TRANSPORT") or "stdio").strip().lower()
    if transport in ("http", "streamable-http"):
        host = os.environ.get("APO_MCP_HOST", "127.0.0.1")
        _require_safe_http_bind(host, auth_provider=_AUTH_PROVIDER)
        _start_query_embed_warm()
        mcp.run(
            transport="http",
            host=host,
            port=int(os.environ.get("APO_MCP_PORT", "8878")),
            allowed_hosts=_csv_env("APO_MCP_ALLOWED_HOSTS"),
            allowed_origins=_csv_env("APO_MCP_ALLOWED_ORIGINS"),
            host_origin_protection="auto",
        )
    else:
        _start_query_embed_warm()
        mcp.run()


if __name__ == "__main__":
    main()
