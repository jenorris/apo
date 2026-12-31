"""Published MCP toolsets: ``full`` (default) or ``core``.

``core`` lists six everyday tools plus two on-demand tools: ``more_tools`` returns a
specialized tool's schema, ``call_more`` runs it. ``call_more`` is a call path that no
host allow-list mediates, so it refuses every listed tool (``delete_note`` must reach
the host under its own name) and ``apo_admin`` is disabled under ``core``. It still runs
``move_note``, ``edit_table`` and ``edit_notes``, so it is published as destructive: a
host that prompts for destructive tools prompts for it.

Core also advertises fewer params (``CORE_HIDDEN_PARAMS``). Calls still validate on the
full function signature, so a caller that sends a hidden param works.

Select with ``--toolset core`` or ``APO_MCP_TOOLSET=core`` (argv wins). Design and bench:
docs/audits/1.0-tool-surface.md.
"""

from __future__ import annotations

import copy
import os
from typing import Any

from fastmcp.exceptions import ToolError
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.server.transforms.search import BM25SearchTransform
from mcp.types import ToolAnnotations

TOOLSETS = ("full", "core")
CORE_TOOLS = ("search_notes", "read_note", "query", "write_note", "edit_note", "delete_note")
ADMIN_ONLY = ("apo_admin",)
MORE_TOOL = "more_tools"
CALL_TOOL = "call_more"

CORE_HIDDEN_PARAMS: dict[str, tuple[str, ...]] = {
    "search_notes": ("folders", "vaults", "offset", "exclude", "ref", "explain", "snippet_chars"),
    "read_note": ("raw", "force", "fields", "sibling", "siblings", "lint", "ref", "format", "start_line", "end_line"),
}

MORE_DESC = (
    "Find a specialized Apo tool and get its schema: move_note, edit_table (table rows via SQL), "
    "edit_notes (many notes, all or nothing), "
    "vault (registry, contracts, stats). "
    "query = tool name or need. Run it with call_more. Engine admin is not on this server."
)
CALL_DESC = "Run a tool that more_tools returned: name=, arguments={...}."

# The library publishes the pair without annotations, which hosts cannot act on.
_MORE_HINTS = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
_CALL_HINTS = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=False)

CORE_INSTRUCTIONS = (
    "Apo: Markdown/YAML notes in vaults; files are the source of truth. "
    "Find: query(sql=) for lists, counts, links and history; search_notes(query=) by meaning. "
    "Read: read_note(path=) or read_note(chunk_hash=) from a search hit. "
    "Reads and writes return etag: pass it as if_match on the next write. "
    "Write: edit_note(frontmatter_patch=, edits=[{old,new}], append=); write_note creates; delete_note deletes. "
    "Other vaults: vault_id:path. Moves, tables and vault policy: more_tools."
)


def toolset_from_argv(argv: list[str]) -> tuple[str | None, list[str]]:
    """Strip ``--toolset NAME`` / ``--toolset=NAME`` from argv. Returns (name or None, rest)."""
    name: str | None = None
    rest: list[str] = []
    it = iter(argv)
    for arg in it:
        if arg == "--toolset":
            name = next(it, "")
        elif arg.startswith("--toolset="):
            name = arg.split("=", 1)[1]
        else:
            rest.append(arg)
    return name, rest


def resolve_toolset(argv_value: str | None = None) -> str:
    """argv value, else ``APO_MCP_TOOLSET``, else ``full``; refuses an unknown name."""
    raw = argv_value if argv_value is not None else os.environ.get("APO_MCP_TOOLSET", "")
    name = (raw or "full").strip().lower()
    if name not in TOOLSETS:
        raise ValueError(f"toolset must be one of {', '.join(TOOLSETS)}, not {raw!r}")
    return name


def trim_core_schema(name: str, schema: dict[str, Any]) -> dict[str, Any]:
    """The schema ``core`` advertises for tool ``name``: hidden params dropped."""
    hidden = CORE_HIDDEN_PARAMS.get(name)
    if not hidden:
        return schema
    s = copy.deepcopy(schema)
    props = s.get("properties") or {}
    for k in hidden:
        props.pop(k, None)
    return s


class CoreSchemaMiddleware(Middleware):
    """Advertise the trimmed core schemas and on-demand descriptions; guard ``call_more``."""

    async def on_call_tool(self, context: MiddlewareContext, call_next: CallNext[Any, Any]) -> Any:
        msg = context.message
        if getattr(msg, "name", "") == CALL_TOOL:
            target = str((getattr(msg, "arguments", None) or {}).get("name") or "")
            if target in CORE_TOOLS:
                # A listed tool goes through the host under its own name, so its
                # permission prompt (e.g. never auto-allow delete_note) still applies.
                raise ToolError(f"call {target} directly, not through {CALL_TOOL}")
        return await call_next(context)

    async def on_list_tools(self, context: MiddlewareContext, call_next: CallNext[Any, Any]) -> Any:
        tools = await call_next(context)
        out = []
        for t in tools:
            if t.name in CORE_HIDDEN_PARAMS and isinstance(getattr(t, "parameters", None), dict):
                t = t.model_copy(update={"parameters": trim_core_schema(t.name, t.parameters)})
            elif t.name == MORE_TOOL:
                t = t.model_copy(update={"description": MORE_DESC, "annotations": _MORE_HINTS})
            elif t.name == CALL_TOOL:
                t = t.model_copy(update={"description": CALL_DESC, "annotations": _CALL_HINTS})
            out.append(t)
        return out


def apply_toolset(mcp, toolset: str | None) -> str:
    """Configure ``mcp`` for ``toolset`` (``full`` | ``core``; None reads the env); return the name.

    Call after every tool and middleware is registered: the core schema middleware
    must sit inside ``SchemaSlimMiddleware`` (it sees pre-slim schemas).
    """
    name = resolve_toolset(toolset)
    if name == "full":
        return name
    mcp.disable(names=set(ADMIN_ONLY))
    mcp.add_transform(
        BM25SearchTransform(
            max_results=2,
            always_visible=list(CORE_TOOLS),
            search_tool_name=MORE_TOOL,
            call_tool_name=CALL_TOOL,
        )
    )
    mcp.add_middleware(CoreSchemaMiddleware())
    mcp.instructions = CORE_INSTRUCTIONS
    return name
