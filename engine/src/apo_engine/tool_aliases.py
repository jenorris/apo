"""Retired CLI-shaped tool names (``read``, ``search``, …), removed in 1.0.

0.4x registered each ``*_note`` tool under its CLI verb as a hidden alias. 1.0
removed them. A call to an old name is refused with the tool to use instead,
rather than the transport's bare "unknown tool".
"""

from __future__ import annotations

from typing import Any

from fastmcp.exceptions import ToolError
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext

# retired name -> tool to call instead
RETIRED_TOOL_NAMES: dict[str, str] = {
    "read": "read_note",
    "search": "search_notes",
    "write": "write_note",
    "append": "edit_note",
    "patch": "edit_note",
    "filter": "query",
    "backlinks": "query",
}

# 0.45 tools removed in 1.0 (SQL reads, universal writes): refused with the replacement.
RETIRED_TOOL_NAMES.update({
    "append_note": "edit_note",
    "patch_note": "edit_note",
    "patch_table": "edit_table",
    "filter_notes": "query",
    "graph_neighbors": "query",
    "history": "query",
})
_HINTS = {
    "append": " (append=)", "append_note": " (append=)",
    "patch": " (frontmatter_patch=, edits=[{old,new}])", "patch_note": " (frontmatter_patch=, edits=[{old,new}])",
    "patch_table": " (sql='UPDATE t SET … WHERE …')",
    "filter": " (SELECT … FROM notes WHERE …)", "filter_notes": " (SELECT … FROM notes WHERE …)",
    "backlinks": " (SELECT source FROM links WHERE target_name='…')",
    "graph_neighbors": " (SELECT … FROM links WHERE source_name='…' OR target_name='…')",
    "history": " (notes ORDER BY modified DESC; milestones for past values)",
}


class RetiredToolMiddleware(Middleware):
    """Refuse a retired tool name with the canonical one in the message."""

    async def on_call_tool(self, context: MiddlewareContext, call_next: CallNext[Any, Any]) -> Any:
        name = getattr(context.message, "name", "")
        if name in RETIRED_TOOL_NAMES:
            hint = _HINTS.get(name, "")
            raise ToolError(f"unknown tool {name!r}: use {RETIRED_TOOL_NAMES[name]}{hint}")
        return await call_next(context)
