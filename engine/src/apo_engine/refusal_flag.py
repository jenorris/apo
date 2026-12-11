"""Set the MCP ``isError`` flag on a refused call (``{"ok": false, ...}``).

Apo tools return a reply dict for refusals instead of raising, so the agent
gets the error code, message and recovery fields (``actual_modified``, hashes,
``did_you_mean``). The reply is unchanged; only ``isError`` is set, so hosts
and agents that look at the protocol flag see the failure too.
"""

from __future__ import annotations

from typing import Any

from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools import ToolResult


class RefusalFlagMiddleware(Middleware):
    async def on_call_tool(self, context: MiddlewareContext, call_next: CallNext[Any, Any]) -> Any:
        result = await call_next(context)
        if (
            isinstance(result, ToolResult)
            and not result.is_error
            and isinstance(result.structured_content, dict)
            and result.structured_content.get("ok") is False
        ):
            return result.model_copy(update={"is_error": True})
        return result
