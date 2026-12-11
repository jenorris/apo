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
    "append": "append_note",
    "patch": "patch_note",
    "filter": "filter_notes",
    "backlinks": "graph_neighbors",  # with direction="in"
}


class RetiredToolMiddleware(Middleware):
    """Refuse a retired tool name with the canonical one in the message."""

    async def on_call_tool(self, context: MiddlewareContext, call_next: CallNext[Any, Any]) -> Any:
        name = getattr(context.message, "name", "")
        if name in RETIRED_TOOL_NAMES:
            hint = ' with direction="in"' if name == "backlinks" else ""
            raise ToolError(f"unknown tool {name!r}: use {RETIRED_TOOL_NAMES[name]}{hint}")
        return await call_next(context)
