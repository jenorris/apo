"""Published MCP toolsets: ``full`` (default) or ``core``.

``core`` lists seven everyday tools plus two on-demand tools: ``more_tools`` returns a
specialized tool's schema, ``call_more`` runs it. ``call_more`` is a call path that no
host allow-list mediates, so it refuses every listed tool (``delete_note`` must reach
the host under its own name) and ``apo_admin`` is disabled under ``core``.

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

TOOLSETS = ("full", "core")
CORE_TOOLS = (
    "search_notes", "read_note", "filter_notes", "write_note", "append_note", "patch_note", "delete_note",
)
ADMIN_ONLY = ("apo_admin",)
MORE_TOOL = "more_tools"
CALL_TOOL = "call_more"

_HASHES = ("expected_frontmatter_hash", "expected_body_hash", "expected_content_hash")
CORE_HIDDEN_PARAMS: dict[str, tuple[str, ...]] = {
    "search_notes": ("folders", "vaults", "offset", "exclude", "ref", "expand", "intent", "explain", "snippet_chars"),
    "read_note": ("raw", "force", "fields", "sibling", "siblings", "lint", "ref", "format", "start_line", "end_line"),
    "filter_notes": ("ref", "order", "offset"),
    "write_note": ("sections", *_HASHES),
    "append_note": ("position", "create", *_HASHES),
    "patch_note": ("dry_run", "verbose", "strict", *_HASHES),
}
CORE_PATCH_OPS = frozenset({"set_field", "delete_field", "replace_text", "replace_section", "add_item", "insert_after"})
CORE_PATCH_OPS_DESC = (
    "Ops: set_field(field,value); delete_field(field); replace_text(find,replace,count=1|all,heading?); "
    "replace_section(heading,text); add_item(heading,item): list item or table row, date order kept; "
    "insert_after(after=line,text)."
)
_OP_HIDDEN_KEYS = ("scope", "body_only")

MORE_DESC = (
    "Find a specialized Apo tool and get its schema: move_note, patch_table (table cells), "
    "graph_neighbors (backlinks: notes that link to a note), history (recent notes, git log), "
    "vault (registry, contracts, stats). "
    "query = tool name or need. Run it with call_more. Engine admin is not on this server."
)
CALL_DESC = "Run a tool that more_tools returned: name=, arguments={...}."

CORE_INSTRUCTIONS = (
    "Apo: Markdown/YAML notes in vaults; files are the source of truth. "
    "Find: search_notes(query, folder=) by meaning; filter_notes(where=) by frontmatter. "
    "Read: read_note(path=), or read_note(chunk_hash=) from a search hit; mode=toc lists headings. "
    "Write: append_note(text=) adds prose; patch_note(ops=[…]) edits fields, sections, text and list items; "
    "write_note(content=, frontmatter=) writes a whole note; delete_note(path=) deletes one. "
    "Reads and writes return modified: pass it as expected_modified on the next write to that path. "
    "Ops that replace text need the exact heading, as read_note or a search hit gives it. "
    "Other vaults: vault_id:path. Moves, tables, links, history and vault policy: more_tools."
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
    """The schema ``core`` advertises for tool ``name``: hidden params dropped, fewer patch ops."""
    hidden = CORE_HIDDEN_PARAMS.get(name)
    if not hidden:
        return schema
    s = copy.deepcopy(schema)
    props = s.get("properties") or {}
    for k in hidden:
        props.pop(k, None)
    if name == "patch_note" and isinstance(props.get("ops"), dict):
        ops = props["ops"]
        defs = s.get("$defs") or {}

        def _resolve(v: dict[str, Any]) -> dict[str, Any]:
            ref = v.get("$ref", "")
            return defs.get(ref.rsplit("/", 1)[-1], {}) if ref.startswith("#/$defs/") else v

        def _op(v: dict[str, Any]) -> str:
            return ((_resolve(v).get("properties") or {}).get("op") or {}).get("const", "")

        items = ops.get("items") or {}
        kept = [_resolve(v) for v in (items.get("oneOf") or []) if _op(v) in CORE_PATCH_OPS]
        for v in kept:
            for k in _OP_HIDDEN_KEYS:
                (v.get("properties") or {}).pop(k, None)
        items.pop("discriminator", None)
        items["oneOf"] = kept
        ops["items"] = items
        ops["description"] = CORE_PATCH_OPS_DESC
        s.pop("$defs", None)  # the kept variants are inlined; patch_note has no other refs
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
                t = t.model_copy(update={"description": MORE_DESC})
            elif t.name == CALL_TOOL:
                t = t.model_copy(update={"description": CALL_DESC})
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
