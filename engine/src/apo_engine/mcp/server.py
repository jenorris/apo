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
from apo_engine import ops as apo_ops
from apo_engine import vaults as apo_vaults
from apo_engine.tool_aliases import RetiredToolMiddleware
from apo_engine import extensions as apo_extensions
from apo_engine.mcp_instructions import MCP_INSTRUCTIONS as _MCP_INSTRUCTIONS
from apo_engine.mcp_action_schemas import (
    VAULT_ACTION_FIELD_DESC,
    VaultAction,
)
from apo_engine import note_history as history_stamp, ops_edit, ops_edit_batch, sql_read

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
    coll = apo_config.env_renamed("APO_RUNTIME_COLLECTION", "APO_COLLECTION")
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


def _pick_renamed(
    overrides: dict,
    canonical: str,
    old: str,
    default: str | None = None,
) -> str | None:
    """Read ``canonical`` from runtime overrides, then the environment (``old``: pre-1.0 name)."""
    if str(overrides.get(old) or "").strip():
        raise VaultError(f"runtime config: {old} was renamed {canonical} in Apo 1.0")
    new = str(overrides.get(canonical) or "").strip()
    return new or apo_config.env_renamed(canonical, old, default or "") or default


def _load_deferred(collection: str) -> set[str]:
    return index_deferred.load_index_queue(collection)


def _load_vaults() -> None:
    """(Re)build the vault registry from the discovery env (APO_VAULTS_ROOT /
    APO_VAULT_PATHS, APO_VAULTS, or single-root env).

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
            coll = _pick_renamed(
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
# Cursor, each Hermes gateway) -> no provider, byte-identical to no auth= kwarg.
# The auth extension builds the provider from env (D24). Set but with no
# extension to honor it, the server refuses to start rather than run open.
_AUTH_PROVIDER = apo_extensions.auth_provider()
if _AUTH_PROVIDER is None and (os.environ.get("APO_MCP_AUTH") or "").strip():
    raise SystemExit(
        f"apo-mcp: APO_MCP_AUTH={os.environ['APO_MCP_AUTH']!r} is set but no loaded extension "
        f"provides auth (APO_EXTENSIONS={apo_extensions.registry().selection}); refusing to start unauthenticated"
    )
# Server instructions: core text plus each loaded extension's fragment (D24).
mcp = FastMCP("Apo", instructions=apo_extensions.instructions(_MCP_INSTRUCTIONS), auth=_AUTH_PROVIDER)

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
# --toolset core|full (else APO_MCP_TOOLSET); applied after every tool is registered.
from apo_engine.toolset import apply_toolset, toolset_from_argv  # noqa: E402

_TOOLSET_ARG, _sys.argv[:] = toolset_from_argv(_sys.argv)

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
    coll = apo_config.env_renamed("APO_RUNTIME_COLLECTION", "APO_COLLECTION") or key or "default"
    return key, Path(root_s).expanduser() if root_s else None, coll


from apo_engine.session_context_middleware import SessionContextMiddleware  # noqa: E402
from apo_engine.caller_middleware import CallerIdentityMiddleware  # noqa: E402

mcp.add_middleware(SessionContextMiddleware())
# Binds the token's client / persona as the history milestone author (D6).
mcp.add_middleware(CallerIdentityMiddleware())
# "observe" slot: extensions that watch calls (telemetry's tool metrics) sit
# outside validation, so schema rejects are recorded with their error shape.
for _mw in apo_extensions.mcp_middleware("observe", vault_resolver=_metrics_vault_for_args):
    mcp.add_middleware(_mw)
# Between metrics and validation: metrics records the arguments the agent sent
# (so coercions are counted); validation sees the coerced ones.
from apo_engine.arg_coercion_middleware import ArgCoercionMiddleware  # noqa: E402

mcp.add_middleware(ArgCoercionMiddleware())
mcp.add_middleware(AgentValidationMiddleware())
# Innermost: runs after validation sees the caller's original args; enforces
# a token client's vault scope (no-op for unscoped callers).
from apo_engine.vault_scope import VaultScopeMiddleware, scoped_vault_ids  # noqa: E402

def _scope_known_vaults() -> set[str]:
    # The ops registry auto-refreshes (vaults.load_bindings TTL) while VAULTS changes
    # only at startup / reload_config: spot prefixes against both.
    known = set(VAULTS)
    try:
        known |= set(apo_vaults.load_bindings()[1])
    except Exception:  # noqa: BLE001 - a bad registry must not open the gate; prefixes still count
        pass
    return known


mcp.add_middleware(VaultScopeMiddleware(_scope_known_vaults))

# Extensions finish setup on the built server: the auth extension serves
# /admin/clients on token-auth instances (issue / rescope / rotate / revoke).
apo_extensions.mcp_setup(mcp, vault_names=lambda: VAULTS.keys())

# Index backend connects lazily per vault (registry loaded above).


###############################################################################
# Admin ops (invoked via apo_admin — not top-level MCP tools)
###############################################################################


def _reload_config_sync() -> dict:
    _load_vaults()
    from apo_engine import ops_search

    ops_search._reset_search_fanout_pool()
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
    path: str, vault: str = "", expected_modified: float | None = None
) -> dict:
    return apo_ops.delete_note(path, vault=vault, expected_modified=expected_modified)


def _status_sync() -> dict:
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

    return {
        "ok": True,
        "version": apo_version,
        "default_vault": DEFAULT_VAULT,
        "vaults": vaults,
        "watcher": apo_ops.watcher_status(),
        "index_visibility": apo_ops.index_visibility(),
        "runtime_file": str(_runtime_config_path()),
        "extensions": apo_extensions.registry().status(),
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


def _reindex_admin(params: dict[str, Any], *, vault: str = "") -> dict:
    """Delegates the actual mechanic to ``ops.reindex`` (shared with ``apo-engine index``);
    this wrapper only keeps the server's per-process ``VAULTS[...].deferred`` bookkeeping
    (used by ``status``) in sync with whichever queue got signaled/drained."""
    mode = str(params.get("mode") or "flush").strip().lower()
    v_name = vault or str(params.get("vault") or "")
    if mode not in ("flush", "rebuild"):
        return _err(error="bad_request", message="mode must be flush or rebuild")
    force = _admin_flag(params.get("force"), "force")
    wait = _admin_flag(params.get("wait"), "wait")
    timeout = _admin_number(params.get("timeout"), "timeout", 30.0)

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


def _admin_flag(value: Any, name: str) -> bool:
    from apo_engine.apo_admin import flag

    return flag(value, name)


def _admin_number(value: Any, name: str, default: float) -> float:
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number, got {value!r}") from None


def _okf_types_admin(params: dict[str, Any], *, vault: str = "") -> dict:
    handler = apo_extensions.admin_handler("okf_types")
    if handler is None:
        return apo_extensions.disabled("admin", "okf_types")
    return handler(params, vault=vault)


def _status_admin(_params: dict[str, Any], *, vault: str = "") -> dict:
    del vault
    return _status_sync()


def _lint_fix_admin(params: dict[str, Any], *, vault: str = "") -> dict:
    v = vault or str(params.get("vault") or "")
    return apo_ops.vault_op("lint", vault=v, folder=str(params.get("folder") or ""), fix=True, confirm=True,
                            limit=int(_admin_number(params.get("limit"), "limit", 50)), _route="admin")


def _vault_clone_admin(params: dict[str, Any], *, vault: str = "") -> dict:
    v = vault or str(params.get("vault") or "")
    return apo_ops.vault_op("clone", vault=v, to=str(params.get("to") or ""),
                            dry_run=_admin_flag(params.get("dry_run"), "dry_run"), confirm=True, _route="admin")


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
    return apo_ops.place_note(src, dst, overwrite=_admin_flag(params.get("overwrite"), "overwrite"),
                              fields=fields if isinstance(fields, dict) else None,
                              vault=vault or str(params.get("vault") or ""),
                              allow_cross_vault=":" in src and not os.path.isabs(src))


def _index_health_admin(params: dict[str, Any], *, vault: str = "") -> dict:
    return apo_ops.index_health(vault=vault or str(params.get("vault") or ""))


def _reload_config_admin(_params: dict[str, Any], *, vault: str = "") -> dict:
    del vault
    return _reload_config_sync()


_ADMIN_HANDLERS: dict[str, apo_admin_ops.AdminHandler] = {
    "reload_config": _reload_config_admin,
    "status": _status_admin,
    "lint_fix": _lint_fix_admin,
    "vault_clone": _vault_clone_admin,
    "import_note": _import_note_admin,
    "okf_types": _okf_types_admin,
    "index_health": _index_health_admin,
    "reindex": _reindex_admin,
    "git_sync": _git_sync_admin,
    "list_refs": _list_refs_admin,
}


###############################################################################
# Tools — writing (delegate to ops)
###############################################################################




_VAULT_REL_PATH_DESC = "Vault-relative path, or vault_id:rel (work:areas/x.md)."

_VAULT_FOLDER_DESC = "Folder scope; may be vault_id:rel."

_VAULT_ARG_DESC = "Vault id; omit when the path carries vault_id: or for the default vault."

_READ_NOTE_PATH_DESC = _VAULT_REL_PATH_DESC + " XOR with chunk_hash."
_READ_NOTE_CHUNK_HASH_DESC = "Section anchor from search_notes hits (XOR with path)."
_READ_NOTE_FORCE_DESC = "Return the full body or section past the preview threshold."
_READ_NOTE_FIELDS_DESC = "Optional frontmatter projection; [] omits frontmatter key."
_READ_NOTE_REF_DESC = apo_extensions.param_doc("git", (
    "Path mode only: read a git blob at this ref (branch/bookmark/OID) "
    "from the vault root repo. Read-only; not compatible with chunk_hash=. "
    "For jj WIP preview, pass the exported feature bookmark."
))


_IF_MATCH_DESC = "etag from read_note or the last write (If-Match). Required to change an existing note."
_HIT_DROP = ("modified", "content_hash", "bytes", "section_bytes")  # search hits: read_note gives the etag

_CAUSE_DESC = apo_extensions.param_doc(
    "history", "Path of the note this change comes from (request, event); vault:path if elsewhere."
)



def _hinted(tool: str, *, capped: bool = True):
    """Every tool's reply goes through hints.finalize (D25): tip/flaws/suggestions become hints[]."""
    import functools

    from apo_engine import hints as apo_hints

    def deco(fn):
        @functools.wraps(fn)
        async def wrapper(*args, **kwargs):
            return apo_hints.finalize(await fn(*args, **kwargs), tool=tool, capped=capped)

        return wrapper

    return deco


async def _with_cause(cause: str | None, fn, *args, **kwargs):
    """Run ``fn`` in a thread with the milestone cause bound (to_thread copies the context)."""
    with history_stamp.stamp_context(cause=cause):
        return await asyncio.to_thread(fn, *args, **kwargs)


@mcp.tool(annotations=_MUTATE)
@_hinted('write_note')
async def write_note(
    path: Annotated[str, Field(description=_VAULT_REL_PATH_DESC)],
    content: Annotated[str | None, Field(description="Markdown body (no --- fence).")] = None,
    frontmatter: Annotated[dict | None, Field(description="Properties object; Apo writes the YAML fence.")] = None,
    if_match: Annotated[str | None, Field(description="To overwrite: etag from a read of the whole note, or the last write.")] = None,
    vault: Annotated[str, Field(description=_VAULT_ARG_DESC)] = "",
    cause: Annotated[str | None, Field(description=_CAUSE_DESC)] = None,
) -> dict:
    """Create a note, or replace a whole note (with if_match). Edits: edit_note."""
    cause, bad = history_stamp.cause_gate(cause, path, vault)
    if bad:
        return bad
    return await _with_cause(
        cause, ops_edit.write_note, path, content, frontmatter=frontmatter, if_match=if_match, vault=vault,
    )


@mcp.tool(annotations=_MUTATE)
@_hinted('edit_note')
async def edit_note(
    path: Annotated[str, Field(description=_VAULT_REL_PATH_DESC)],
    if_match: Annotated[str, Field(description=_IF_MATCH_DESC)],
    frontmatter_patch: Annotated[
        dict | None,
        Field(description="JSON Merge Patch (RFC 7386): set keys, null deletes, lists replaced whole, types kept."),
    ] = None,
    edits: Annotated[
        list[dict[str, Any]] | None,
        Field(description="Body edits: [{old, new, all?}] replace (old matches once unless all); [{after, new}] inserts after a line."),
    ] = None,
    append: Annotated[
        str | None, Field(description="Text to add; a list item under heading joins that list in order."),
    ] = None,
    heading: Annotated[str | None, Field(description="Section that scopes append and edits.")] = None,
    position: Annotated[Literal["start", "end"] | None, Field(description="append at start or end (default).")] = None,
    vault: Annotated[str, Field(description=_VAULT_ARG_DESC)] = "",
    cause: Annotated[str | None, Field(description=_CAUSE_DESC)] = None,
) -> dict:
    """Edit one note: frontmatter_patch, edits and/or append in one call. Returns the new etag."""
    cause, bad = history_stamp.cause_gate(cause, path, vault)
    if bad:
        return bad
    return await _with_cause(
        cause, ops_edit.edit_note, path, if_match=if_match, frontmatter_patch=frontmatter_patch, edits=edits,
        append=append, heading=heading, position=position, vault=vault,
    )


@mcp.tool(annotations=_MUTATE)
@_hinted('edit_table')
async def edit_table(
    path: Annotated[str, Field(description=_VAULT_REL_PATH_DESC)],
    sql: Annotated[
        str,
        Field(description="One UPDATE / INSERT / DELETE on table t (columns = header cells), e.g. "
                          "UPDATE t SET Qty='3' WHERE Item='Rope'."),
    ],
    if_match: Annotated[str, Field(description=_IF_MATCH_DESC)],
    heading: Annotated[str | None, Field(description="Section holding the table, when the note has several.")] = None,
    vault: Annotated[str, Field(description=_VAULT_ARG_DESC)] = "",
    cause: Annotated[str | None, Field(description=_CAUSE_DESC)] = None,
) -> dict:
    """Edit a note's markdown table with one SQL statement. Returns rows_changed and the new etag."""
    cause, bad = history_stamp.cause_gate(cause, path, vault)
    if bad:
        return bad
    return await _with_cause(cause, ops_edit.edit_table, path, sql, if_match=if_match, heading=heading, vault=vault)


@mcp.tool(annotations=_MUTATE)
@_hinted('edit_notes')
async def edit_notes(
    items: Annotated[
        list[dict[str, Any]],
        Field(description="Up to 500 edit_note calls: [{path, if_match, frontmatter_patch?, edits?, append?, "
                          "heading?, position?}]. One vault."),
    ],
    vault: Annotated[str, Field(description=_VAULT_ARG_DESC)] = "",
    cause: Annotated[str | None, Field(description=_CAUSE_DESC)] = None,
) -> dict:
    """Edit many notes all-or-nothing: every if_match is checked first; any failure writes nothing."""
    first = items[0].get("path", "") if items and isinstance(items[0], dict) else ""
    cause, bad = history_stamp.cause_gate(cause, str(first), vault)
    if bad:
        return bad
    return await _with_cause(cause, ops_edit_batch.edit_notes, items, vault=vault)


# Destructive: overwrite=true replaces the note at dst (and its history sidecar)
# with no proof the caller read it.
@mcp.tool(annotations=_MUTATE)
@_hinted('move_note')
async def move_note(
    src: str,
    dst: Annotated[str, Field(description="New path, same vault.")],
    if_match: Annotated[str | None, Field(description="src etag.")] = None,
    overwrite: Annotated[bool, Field(description="Replace a note at dst.")] = False,
    vault: Annotated[str, Field(description=_VAULT_ARG_DESC)] = "",
    cause: Annotated[str | None, Field(description=_CAUSE_DESC)] = None,
) -> dict:
    """Move or rename a note in its vault; links to it are rewritten."""
    try:
        em = ops_edit._parse_etag(if_match)
    except ValueError as e:
        return {"ok": False, "error": "bad_etag", "message": str(e)}
    cause, bad = history_stamp.cause_gate(cause, src, vault)
    if bad:
        return bad
    r = await _with_cause(
        cause, apo_ops.move_note, src, dst, overwrite=overwrite, expected_modified=em, vault=vault,
    )
    # Without if_match nothing shows the caller has read the note.
    return ops_edit.slim_edit(r, partial=not if_match or ops_edit.is_partial(if_match))


@mcp.tool(annotations=_MUTATE)
@_hinted('delete_note')
async def delete_note(
    path: str,
    if_match: Annotated[str | None, Field(description="etag from read_note.")] = None,
    vault: Annotated[str, Field(description=_VAULT_ARG_DESC)] = "",
) -> dict:
    """Delete a note."""
    try:
        em = ops_edit._parse_etag(if_match)
    except ValueError as e:
        return {"ok": False, "error": "bad_etag", "message": str(e)}
    return ops_edit.slim_edit(
        await asyncio.to_thread(_delete_note_sync, path, vault=vault, expected_modified=em), partial=True)


###############################################################################
# Tools — reading & search (delegate to ops)
###############################################################################


@mcp.tool(annotations=_RO)
@_hinted('read_note')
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
                "Default returns the body, with frontmatter as a separate key."
            ),
        ),
    ] = False,
    mode: Annotated[
        str,
        Field(
            description="Path mode: auto = body; size hint; toc = outline, no body; section.",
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
            description=apo_extensions.param_doc("lint", (
                "Path mode: when true, attach corpus hints[] for this note "
                "(links/usage/format). Default off."
            )),
        ),
    ] = False,
    ref: Annotated[str, Field(description=_READ_NOTE_REF_DESC)] = "",
) -> dict:
    """Read by path or search hit chunk_hash. Reply carries etag for edits."""
    r = await asyncio.to_thread(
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
    )
    return ops_edit.slim(r, keep_tip=True)


@mcp.tool(annotations=_RO)
@_hinted('search_notes')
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
            description=apo_extensions.param_doc("git", (
                "Read-only git tip at the vault registry root. FTS-only over note "
                "bodies (no embeddings / chunk_hash). Follow up with read_note(path, ref=)."
            )),
        ),
    ] = "",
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
    out = await asyncio.to_thread(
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
        explain=explain,
    )
    if isinstance(out, dict) and isinstance(out.get("results"), list) and not explain:
        out["results"] = [{k: v for k, v in h.items() if k not in _HIT_DROP} if isinstance(h, dict) else h
                          for h in out["results"]]
    return out





@mcp.tool(annotations=_RO, description=sql_read.tool_description())
@_hinted('query')
async def query(
    sql: Annotated[str, Field(description="One SELECT (or WITH … SELECT).")],
    vaults: Annotated[list[str] | None, Field(description="Vault ids; default all you may read.")] = None,
    limit: Annotated[int, Field(description="Row cap (max 1000).")] = sql_read.ROW_CAP,
) -> dict:
    return await asyncio.to_thread(sql_read.query, sql, vaults=vaults, limit=limit)


@mcp.tool(
    annotations={
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
@_hinted('vault', capped=False)
async def vault(
    request: Annotated[VaultAction, Field(description=VAULT_ACTION_FIELD_DESC)],
) -> dict:
    """Vault registry, contracts, desk projection, KPIs, corpus lint, link-graph export. Read-only."""
    kwargs = request.model_dump(mode="python", exclude={"action"})
    return await asyncio.to_thread(apo_ops.vault_op, request.action, **kwargs)


@mcp.tool(annotations=_MUTATE)
@_hinted('apo_admin', capped=False)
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
                "invoke: true for lint_fix, import_note, vault_clone (not dry_run), "
                "reindex(rebuild or force), git_sync(run|pull|rebase|heal)."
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
        error="bad_request",
        message="action must be list|describe|invoke",
    )


mcp.add_middleware(RetiredToolMiddleware())
# Lean published schemas (nullable optionals collapse); validation is unchanged.
from apo_engine.schema_slim import SchemaSlimMiddleware  # noqa: E402

mcp.add_middleware(SchemaSlimMiddleware())
# {ok: false} replies also set the MCP isError flag (1.0).
from apo_engine.refusal_flag import RefusalFlagMiddleware  # noqa: E402

mcp.add_middleware(RefusalFlagMiddleware())
# Same read-only call, same result, nothing written since: say so (repeat_of + tip).
from apo_engine.repeat_call_middleware import RepeatCallMiddleware  # noqa: E402

mcp.add_middleware(RepeatCallMiddleware())
# Innermost list middleware (sees pre-slim schemas): published toolset, full by default.
APO_MCP_TOOLSET = apply_toolset(mcp, _TOOLSET_ARG)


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
def vaults_resource() -> dict:
    """Registered vaults (roots, collections, top-level dirs)."""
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
