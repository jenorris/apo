"""Apo admin meta-tool — list / describe / invoke engine ops.

Replaces top-level admin MCP tools. Destructive capabilities require
``confirm=true`` on ``invoke``.
"""

from __future__ import annotations

from typing import Any, Callable

AdminHandler = Callable[..., dict[str, Any]]

_ADMIN_CATALOG: dict[str, dict[str, Any]] = {
    "reload_config": {
        "description": (
            "Reload the vault discovery registry (APO_VAULTS_ROOT / APO_VAULT_PATHS / APO_VAULTS) + runtime JSON overrides into the MCP process and nudge "
            "the watcher (wake-registry) to hot-add newly registered vaults. Removals "
            "or root/index path changes still require a watcher restart."
        ),
        "read_only": False,
        "destructive": False,
        "confirm_policy": None,
        "parameters": {},
    },
    "status": {
        "description": (
            "Vault roots, index health, deferred queues, watcher state — diagnose "
            "before retrying failures."
        ),
        "read_only": True,
        "destructive": False,
        "confirm_policy": None,
        "parameters": {},
    },
    "lint_fix": {
        "description": (
            "Apply every write-time auto-fix to a vault's notes in place (whitespace, block "
            "spacing, wikilink .md, table pipes, YAML quoting). Each note is rewritten under "
            "its note lock (busy notes are skipped and listed); no index enqueue, and a "
            "git-synced vault commits and pushes."
        ),
        "read_only": False,
        "destructive": True,
        "confirm_policy": "always",
        "parameters": {"vault": "vault name (default registry default)", "folder": "limit to a folder"},
    },
    "vault_clone": {
        "description": "Copy one vault's system/ control files (contracts, config) into another vault.",
        "read_only": False,
        "destructive": True,
        "confirm_policy": "unless dry_run",
        "parameters": {"vault": "source vault", "to": "destination vault (required)", "dry_run": "bool"},
    },
    "import_note": {
        "description": (
            "Copy a note into a vault from a host file (absolute path under the allowed "
            "roots) or from another vault (vault_id:path). Never moves; in-vault moves use move_note."
        ),
        "read_only": False,
        "destructive": False,
        "confirm_policy": "always",
        "parameters": {
            "src": "absolute host .md path, or other_vault:path (required)",
            "dst": "vault-relative destination (required)",
            "overwrite": "bool",
            "fields": "frontmatter fields to merge (host copies)",
        },
    },
    "okf_types": {
        "description": (
            "Change the vault's OKF type registry: list | add_type (class, history_fields, "
            "field_types, dated_lists) | rename_type (contract keys and every note's type, one "
            "transaction) | add_rule (soft folder rule for a registered type). Validated and "
            "dry-run first; hard/exempt rules, computed fields and other contracts stay host-only."
        ),
        "read_only": False,
        "destructive": False,
        "confirm_policy": "unless dry_run or op=list",
        "parameters": {
            "op": "list | add_type | rename_type | add_rule",
            "type": "type name (add_type, rename_type, add_rule)",
            "to": "new name (rename_type)",
            "class": "living | record (add_type)",
            "history_fields": "fields whose change stamps a milestone (add_type, class living)",
            "field_types": "{field: number|text|list} (add_type)",
            "dated_lists": "oldest_first | newest_first (add_type)",
            "match": "vault-relative glob (add_rule)",
            "required_fields": "fields notes under the rule must carry (add_rule)",
            "dry_run": "bool: return the diff and dry-run report without writing",
        },
    },
    "index_health": {
        "description": (
            "Per-vault index diagnostics: db/WAL file sizes on disk, row counts across "
            "files/chunks/vec_chunks/chunks_fts/backlinks, vec_chunks/chunks_fts orphan "
            "rows with no matching chunks.id (vec0-rollback bug class), per-source "
            "backlinks blowup (unbounded-growth bug class), embed-quarantine count, and "
            "computed flags. Read-only."
        ),
        "read_only": True,
        "destructive": False,
        "confirm_policy": None,
        "parameters": {
            "vault": "vault name (empty = every registered vault)",
        },
    },
    "reindex": {
        "description": (
            "Index maintenance: mode=flush wakes deferred queue (empty vault = all vaults); "
            "mode=rebuild signals full rebuild (single vault) when a watcher is live, or runs "
            "it inline when no watcher is running (no concurrent-writer risk). force=true "
            "re-embeds all. wait=true blocks (up to timeout seconds) for a watcher-signaled "
            "rebuild to finish."
        ),
        "read_only": False,
        "destructive": False,
        "confirm_policy": "mode=rebuild",
        "parameters": {
            "mode": "flush | rebuild (default flush)",
            "force": "bool — rebuild only; re-embed all chunks (default false)",
            "vault": "vault name (empty = all vaults for flush only)",
            "wait": "bool — rebuild only; block until a watcher-signaled rebuild completes (default false)",
            "timeout": "seconds — max time to wait when wait=true (default 30)",
        },
    },
    "git_sync": {
        "description": (
            "Git contract sync: status, commit+push (run), ff-only pull, rebase "
            "local commits onto the remote tip when pull can't fast-forward, or "
            "clear_block, or heal a blocked vault now (fetch, fast-forward or rebase, "
            "push; the watcher also does this on a backoff). Opt-in via sync.enabled."
        ),
        "read_only": False,
        "destructive": False,
        "confirm_policy": "action=run|pull|rebase|heal",
        "parameters": {
            "action": "status | run | pull | rebase | clear_block | heal (default status)",
            "message": "commit subject for action=run (optional)",
            "vault": "vault name (default registry default)",
        },
    },
    "list_refs": {
        "description": (
            "List reachable git refs (branches / jj bookmarks, optional tags) at the "
            "vault registry root for search_notes/read_note ref= discovery. Read-only."
        ),
        "read_only": True,
        "destructive": False,
        "confirm_policy": None,
        "parameters": {
            "kind": "heads | tags | all (default heads)",
            "vault": "vault name (default registry default)",
        },
    },
}

ADMIN_NAMES = frozenset(_ADMIN_CATALOG)


def _err(**kw: Any) -> dict[str, Any]:
    return {"ok": False, **kw}


def flag(value: Any, name: str = "flag") -> bool:
    """Parse an admin boolean parameter. ``bool("false")`` is True, so strings are read."""
    if value is None or isinstance(value, bool):
        return bool(value)
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("", "0", "false", "no", "off"):
        return False
    raise ValueError(f"{name} must be true or false, got {value!r}")


def _capability_summary(name: str, meta: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": name,
        "description": meta["description"],
        "read_only": meta["read_only"],
        "destructive": meta.get("destructive", False),
        "confirm_policy": meta.get("confirm_policy"),
    }


def _needs_confirm(name: str, parameters: dict[str, Any]) -> bool:
    if name in ("lint_fix", "import_note"):
        return True
    if name == "vault_clone":
        return not flag(parameters.get("dry_run"), "dry_run")
    if name == "reindex":
        mode = str(parameters.get("mode") or "flush").strip().lower()
        # mode=rebuild can run inline (a direct index.db write from this process)
        # when no watcher is live, not just when force=true — gate on the mode
        # itself rather than only on force, so an unattended agent can't trigger
        # an unconfirmed direct write via the no-watcher path.
        if mode == "rebuild" or flag(parameters.get("force"), "force"):
            return True
    if name == "okf_types":
        op = str(parameters.get("op") or "list").strip().lower()
        return op != "list" and not flag(parameters.get("dry_run"), "dry_run")
    if name == "git_sync":
        action = str(parameters.get("action") or "status").strip().lower()
        return action in ("run", "pull", "rebase", "heal")
    return False


def resolve_action(
    action: str | None,
    name: str | None,
    parameters: dict[str, Any] | None,
    confirm: bool,
) -> str:
    """Infer list|describe|invoke when the MCP caller omits ``action``.

    A nullable MCP default distinguishes omission from an explicit action.
    A caller that supplies ``name`` plus ``parameters`` and/or ``confirm``
    (e.g. ``name="lint_fix", parameters={...}, confirm=true``) clearly
    intends to invoke that capability, not list the catalog — so that
    combination infers ``invoke``. An explicit ``action`` always wins, and
    every other omitted-action shape (including no arguments at all) keeps
    the documented default of ``list``.
    """
    explicit = (action or "").strip().lower()
    if explicit:
        return explicit
    if (name or "").strip() and (parameters is not None or confirm):
        return "invoke"
    return "list"


def admin_list() -> dict[str, Any]:
    return {
        "ok": True,
        "action": "list",
        "capabilities": [
            _capability_summary(name, meta)
            for name, meta in sorted(_ADMIN_CATALOG.items())
        ],
        "usage": (
            "apo_admin(action=describe, name=…) for parameter schemas; "
            "apo_admin(action=invoke, name=…, parameters={…}, confirm=true) when "
            "confirm_policy applies."
        ),
    }


def admin_describe(name: str) -> dict[str, Any]:
    key = (name or "").strip()
    meta = _ADMIN_CATALOG.get(key)
    if meta is None:
        return _err(
            error="bad_name",
            message=f"unknown admin capability {key!r}; use action=list",
            available=sorted(_ADMIN_CATALOG),
        )
    out = _capability_summary(key, meta)
    out.update(
        {
            "ok": True,
            "action": "describe",
            "parameters": meta.get("parameters") or {},
        }
    )
    if meta.get("confirm_policy"):
        out["confirm"] = (
            f"Pass confirm=true on invoke when confirm_policy is {meta['confirm_policy']!r}."
        )
    return out


def admin_invoke(
    name: str,
    *,
    parameters: dict[str, Any] | None = None,
    confirm: bool = False,
    vault: str = "",
    handlers: dict[str, AdminHandler],
) -> dict[str, Any]:
    key = (name or "").strip()
    if key not in ADMIN_NAMES:
        return _err(
            error="bad_name",
            message=f"unknown admin capability {key!r}; use action=list",
            available=sorted(_ADMIN_CATALOG),
        )
    handler = handlers.get(key)
    if handler is None:
        return _err(error="internal", message=f"no handler registered for {key!r}")

    params = dict(parameters or {})
    if _needs_confirm(key, params) and not confirm:
        policy = _ADMIN_CATALOG[key].get("confirm_policy") or "always"
        return _err(
            error="confirm_required",
            message=(
                f"Pass confirm=true to invoke {key!r} "
                f"(confirm_policy={policy!r})."
            ),
            capability=key,
            confirm_policy=policy,
        )

    try:
        result = handler(params, vault=vault)
    except (TypeError, ValueError) as e:  # e.g. limit="abc", force="maybe"
        return _err(error="bad_parameters", message=str(e), capability=key)
    if isinstance(result, dict):
        out = dict(result)
        out.setdefault("ok", True)
        out["admin_capability"] = key
        return out
    return {"ok": True, "admin_capability": key, "result": result}
