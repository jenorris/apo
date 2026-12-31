"""FastMCP middleware: enforce a client's vault scope server-side.

A bearer client whose tokens-file entry lists ``vaults`` (see
:class:`apo_engine.ext.auth.mcp_auth.StaticBearerTokenVerifier`), or an OIDC persona
whose ``mcp-auth.json`` entry does (see
:class:`apo_engine.ext.auth.mcp_auth.PersonaGoogleTokenVerifier`), can only touch those
vaults, whatever its prompt says. Both verifiers set the same access-token
claims (``apo_vaults``, ``apo_default_vault``, ``apo_read_only_vaults``), and
this middleware reads only those claims, so tokens and personas are enforced
identically:

- every vault a request names — ``vault=``, ``vaults=[]``, a ``<vault_id>:``
  prefix on ``path`` / ``folder`` / ``folders``, the ``vault`` tool's nested
  ``request`` (``vault`` / ``vaults`` / ``to``), ``note://<vault>/…`` resources
  — must be in scope, else the call fails with ``vault_out_of_scope``. Any
  prefix-shaped head counts, registered or not: ops resolve prefixes against
  their own auto-refreshing registry, which can know a vault this process's
  list does not yet;
- a request that names no vault gets the client's ``default_vault`` (or, for
  multi-vault ``vault`` actions, its whole scope) instead of the server default;
- a mutating tool (``write_note``, ``edit_note``, ``edit_table``,
  ``move_note``, ``delete_note``) whose target vault — named, prefixed or the
  injected default — is in ``read_only_vaults`` fails with ``read_only_vault``
  before any ops code runs; reads of that vault still work. When every
  in-scope vault is read-only the mutating tools are hidden from ``tools/list``;
- ``ref=`` (git tip reads on ``read_note`` / ``search_notes``) is refused: git
  reads resolve paths from the repository's top level, which can hold other
  vaults when vault roots share one repository;
- ``apo_admin`` and any tool this middleware doesn't know are refused, and
  hidden from ``tools/list`` (``read_only_vault`` when the admin target is a
  read-only vault, else ``vault_out_of_scope``);
- the core toolset's ``more_tools`` / ``call_more`` pass, and the tool ``call_more``
  runs is checked by every rule above;
- ``apo://vaults`` lists only in-scope vaults, and the ``query`` tool's
  description lists only in-scope frontmatter keys.

Unscoped callers (no token, or a token without ``vaults``) pass through
untouched, so stdio, the loopback instance and existing clients are unaffected.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from fastmcp.exceptions import ResourceError, ToolError
from fastmcp.server.dependencies import get_access_token
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext

from apo_engine.path_ref import looks_like_vault_prefix


# Tools that take a top-level ``vault=`` (and maybe ``vaults=``/prefixed paths).
VAULT_ARG_TOOLS = frozenset({
    "write_note", "edit_note", "edit_notes", "edit_table", "read_note", "search_notes", "move_note", "delete_note",
})
# Tools that take ``vaults=[...]`` (default: every vault the token may read).
MULTI_VAULT_TOOLS = frozenset({"query"})
# ``vault`` tool actions whose request takes ``vaults=[...]`` rather than one vault.
MULTI_VAULT_ACTIONS = frozenset({"list", "merge", "project", "query", "schema"})
# ``src``/``dst``: ``move_note`` takes both at top level; each may carry a prefix.
PREFIXABLE_ARGS = ("path", "folder", "src", "dst")
DENIED_TOOLS = frozenset({"apo_admin"})
# The core toolset's on-demand pair (toolset.py). Neither touches a vault itself:
# ``more_tools`` searches the tool list this middleware filters, and ``call_more`` runs its
# target through the whole middleware chain, so the target call is checked here like a
# direct one. test_toolset pins that.
PROXY_TOOLS = frozenset({"more_tools", "call_more"})
# Tools that change files (``_MUTATE`` in mcp/server.py, apo_admin aside).
# test_vault_scope keeps this in step with the server's annotations.
MUTATING_TOOLS = frozenset({"write_note", "edit_note", "edit_notes", "edit_table", "move_note", "delete_note"})


@dataclass(frozen=True)
class Scope:
    vaults: list[str]
    default: str
    read_only: frozenset[str]


def _names(raw: Any) -> list[str]:
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple)):
        return []
    return [v.strip() for v in raw if isinstance(v, str) and v.strip()]


def _scope() -> Scope | None:
    token = get_access_token()
    claims = (token.claims or {}) if token is not None else {}
    vaults = _names(claims.get("apo_vaults"))
    if not vaults:
        return None
    default = claims.get("apo_default_vault")
    default = default.strip() if isinstance(default, str) and default.strip() in vaults else vaults[0]
    return Scope(vaults, default, frozenset(_names(claims.get("apo_read_only_vaults"))) & set(vaults))


class VaultScopeMiddleware(Middleware):
    def __init__(self, known_vaults: Callable[[], Iterable[str]]):
        # Callable so registry reloads are seen; used to spot "<vault>:" prefixes.
        self._known_vaults = known_vaults

    # -- helpers -------------------------------------------------------------

    def _prefixed_vault(self, value: Any) -> str | None:
        """The vault a ``<vault>:rel`` value names, registered or not.

        Ops resolve prefixes against their own registry (``vaults.load_bindings``,
        TTL-refreshed), which can know a vault this process's list does not yet.
        So every head that ops would treat as a prefix attempt counts as named here,
        and ``_deny`` refuses it unless it is in scope.
        """
        if not isinstance(value, str) or ":" not in value:
            return None
        head = value.strip().split(":", 1)[0].strip()
        if looks_like_vault_prefix(value) or head in set(self._known_vaults()):
            return head or None
        return None

    @staticmethod
    def _refuse_read_only(tool: str, targets: Iterable[str], scope: Scope) -> None:
        bad = sorted({t for t in targets if t in scope.read_only})
        if bad:
            raise ToolError(
                f"read_only_vault: {tool} cannot change {', '.join(bad)}; "
                "this client may read that vault but not write it"
            )

    @staticmethod
    def _deny(names: Iterable[str], allowed: list[str]) -> None:
        bad = sorted({n for n in names if n and n not in allowed})
        if bad:
            raise ToolError(
                f"vault_out_of_scope: this client may only use {', '.join(allowed)}; "
                f"refused {', '.join(bad)}"
            )

    def _referenced(self, args: dict[str, Any]) -> set[str]:
        named: set[str] = set()
        if isinstance(args.get("vault"), str) and args["vault"].strip():
            named.add(args["vault"].strip())
        for key in ("vaults", "to"):
            val = args.get(key)
            if isinstance(val, str) and val.strip():
                named.add(val.strip())
            elif isinstance(val, list):
                named.update(v.strip() for v in val if isinstance(v, str) and v.strip())
        for key in PREFIXABLE_ARGS:
            if (v := self._prefixed_vault(args.get(key))) is not None:
                named.add(v)
        for op in args.get("ops") or []:
            if not isinstance(op, dict):
                continue
            for key in ("src", "dst", "path", "to"):
                raw = op.get(key)
                if not isinstance(raw, str) or not raw.strip():
                    continue
                if (v := self._prefixed_vault(raw)) is not None:
                    named.add(v)
        for item in args.get("items") or []:  # edit_notes: each item's path may carry a prefix
            if isinstance(item, dict) and (v := self._prefixed_vault(item.get("path"))) is not None:
                named.add(v)
        for f in args.get("folders") or []:
            if (v := self._prefixed_vault(f)) is not None:
                named.add(v)
        return named

    # -- hooks ---------------------------------------------------------------

    async def on_call_tool(self, context: MiddlewareContext, call_next: CallNext[Any, Any]) -> Any:
        scope = _scope()
        if scope is None:
            return await call_next(context)
        allowed, default = scope.vaults, scope.default
        name = context.message.name
        args = dict(context.message.arguments or {})

        if name in PROXY_TOOLS:
            return await call_next(context)

        if name in DENIED_TOOLS:
            params = args.get("parameters") if isinstance(args.get("parameters"), dict) else {}
            target = next(
                (v.strip() for v in (args.get("vault"), params.get("vault")) if isinstance(v, str) and v.strip()),
                default,
            )
            if target in scope.read_only:
                raise ToolError(f"read_only_vault: {name} is not available on read-only vault {target}")
            raise ToolError(f"vault_out_of_scope: {name} is not available to vault-scoped clients")

        if name == "vault":
            request = dict(args.get("request") or {})
            named = self._referenced(request)
            self._deny(named, allowed)
            action = str(request.get("action") or "list").strip().lower()
            # The published vault tool is read-only; clone and lint fix=true live
            # behind apo_admin. Refuse them here too in case a variant ever leaks.
            if action == "clone" or request.get("fix"):
                self._refuse_read_only(f"vault {action}", named or {default}, scope)
            if not named:
                if action in MULTI_VAULT_ACTIONS or action in ("contracts", "describe"):
                    request["vaults"] = list(allowed)
                else:
                    request["vault"] = default
            args["request"] = request
        elif name in MULTI_VAULT_TOOLS:
            named = self._referenced(args)
            self._deny(named, allowed)
            if not named:
                args["vaults"] = list(allowed)
        elif name in VAULT_ARG_TOOLS:
            named = self._referenced(args)
            self._deny(named, allowed)
            if isinstance(args.get("ref"), str) and args["ref"].strip():
                # git_catalog reads <commit>:<path> from the repository's top level,
                # so when vault roots share one repo a git tip holds other vaults' files.
                raise ToolError(
                    "vault_out_of_scope: ref= (git tip reads) is not available to vault-scoped "
                    "clients; a git tip can hold files outside this client's vaults"
                )
            targets = set(named) or {default}
            if name == "edit_notes" and any(
                isinstance(i, dict) and self._prefixed_vault(i.get("path")) is None for i in args.get("items") or []
            ):
                # Unprefixed items resolve against vault=: pin it to the scope default, never the server's.
                targets.add(args.get("vault") or default)
                if not args.get("vault"):
                    args["vault"] = default
            if name in MUTATING_TOOLS:
                self._refuse_read_only(name, targets, scope)
            if not named:
                args["vault"] = default
        else:
            raise ToolError(f"vault_out_of_scope: {name} is not available to vault-scoped clients")

        message = context.message.model_copy(update={"arguments": args})
        return await call_next(context.copy(message=message))

    async def on_list_tools(self, context: MiddlewareContext, call_next: CallNext[Any, Any]) -> Any:
        tools = await call_next(context)
        scope = _scope()
        if scope is None:
            return tools
        all_read_only = set(scope.vaults) <= scope.read_only
        return [
            _scoped_tool(t, scope) for t in tools
            if (t.name in VAULT_ARG_TOOLS or t.name in MULTI_VAULT_TOOLS or t.name in PROXY_TOOLS
                or t.name == "vault")
            and not (all_read_only and t.name in MUTATING_TOOLS)
        ]

    async def on_read_resource(self, context: MiddlewareContext, call_next: CallNext[Any, Any]) -> Any:
        scope = _scope()
        if scope is None:
            return await call_next(context)
        allowed = scope.vaults
        uri = str(context.message.uri)
        if uri.startswith("note://"):
            vault = uri[len("note://"):].split("/", 1)[0]
            if vault not in allowed:
                raise ResourceError(f"vault_out_of_scope: {vault}")
            return await call_next(context)
        if uri == "apo://vaults":
            return await call_next(context)  # filtered by the resource itself
        raise ResourceError(f"vault_out_of_scope: {uri} is not available to vault-scoped clients")


def _scoped_tool(tool: Any, scope: Scope) -> Any:
    """``tool`` as a scoped client may see it.

    The ``query`` description built at import lists frontmatter keys from every vault;
    a scoped client gets one built from its own vaults' indexes (keyless if that fails).
    """
    if tool.name != "query":
        return tool
    return tool.model_copy(update={"description": _scoped_query_description(tuple(scope.vaults))})


_DESC_TTL = 60.0
_desc_cache: dict[tuple[str, ...], tuple[float, str]] = {}


def _scoped_query_description(vaults: tuple[str, ...]) -> str:
    """Cached per scope: clients list tools often, and building it opens the indexes."""
    import time

    from apo_engine import sql_read

    now = time.monotonic()
    hit = _desc_cache.get(vaults)
    if hit is not None and now - hit[0] < _DESC_TTL:
        return hit[1]
    try:
        desc = sql_read.tool_description(vaults=list(vaults))
    except Exception:  # noqa: BLE001 - never fall back to the all-vault description
        desc = sql_read.tool_description(with_keys=False)
    if len(_desc_cache) > 256:
        _desc_cache.clear()
    _desc_cache[vaults] = (now, desc)
    return desc


def scoped_vault_ids(all_ids: Iterable[str]) -> list[str]:
    """For resources: the caller's in-scope subset of ``all_ids`` (all when unscoped)."""
    scope = _scope()
    ids = list(all_ids)
    return ids if scope is None else [v for v in ids if v in scope.vaults]
