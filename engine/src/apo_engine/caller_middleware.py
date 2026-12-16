"""FastMCP middleware: bind the caller's identity for history milestones (D6, S4a).

Once per ``tools/call``, read the verified access token and bind the name a
milestone's ``author`` records (``history_stamp.stamp_context``):

- a persona with a ``history_name`` in ``mcp-auth.json``: that alias, so the
  email is not written into sidecars (which are often committed to git);
- other personas: ``<persona>:<email>``;
- a static bearer token: its client name.

No token (stdio, the loopback instance) binds nothing, so ``author()`` falls back
to ``APO_SURFACE`` (``mcp``) as before. The binding is a ContextVar reset when the
call returns: concurrent requests never see each other's caller.
"""

from __future__ import annotations

from typing import Any

from fastmcp.server.dependencies import get_access_token
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext

from apo_engine.history_stamp import stamp_context


def caller_from_token(token: Any) -> str | None:
    """The milestone author for a verified access token, or None (no identity)."""
    if token is None:
        return None
    claims = getattr(token, "claims", None) or {}
    alias = str(claims.get("apo_history_name") or "").strip()
    if alias:
        return alias
    persona = str(claims.get("persona") or "").strip()
    if persona:
        email = str(claims.get("email") or "").strip().lower()
        return f"{persona}:{email}" if email else persona
    name = str(getattr(token, "client_id", "") or "").strip()
    return name or None


def request_caller() -> str | None:
    try:
        return caller_from_token(get_access_token())
    except Exception:  # noqa: BLE001 - no request context (direct calls, tests)
        return None


class CallerIdentityMiddleware(Middleware):
    async def on_call_tool(self, context: MiddlewareContext, call_next: CallNext[Any, Any]) -> Any:
        caller = request_caller()
        if caller is None:
            return await call_next(context)
        with stamp_context(caller=caller):
            return await call_next(context)
