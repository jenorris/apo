"""Tell the agent when a read-only call repeats one it already made (1.0 ``query`` surface).

Per session the middleware remembers ``(tool, canonical args) -> result hash`` for the
read-only tools. The session key is the caller's identity (access-token client or persona, plus
its vault-scope claims) with the client's explicit conversation id; without either, the process
(stdio and in-memory transports serve one client each). On an HTTP transport a call with
neither a conversation id nor a caller identity is never tagged: one shared server holds many
clients, and one client's call history must not show in another's replies.

When the same call comes back with the same result and nothing wrote to the vault in between (same-session writes, and index file stat for everyone else's), the reply
gains ``repeat_of: <n>`` (the earlier call's number in the session) and a short ``tip``.

It never changes ``ok`` or any other field, never touches refusals, and keeps no state across
sessions: memory is the last ``MAX_CALLS`` read-only calls per session and ``MAX_SESSIONS`` sessions.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any

from fastmcp.server.dependencies import get_access_token
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools import ToolResult
from mcp.types import TextContent

from apo_engine.caller_middleware import caller_from_token
from apo_engine.session_context import explicit_conversation_id

READ_ONLY_TOOLS = frozenset({"query", "read_note", "search_notes"})
MAX_CALLS = 64
MAX_SESSIONS = 256
TIP = "same call and result as call {n}; answer from what you have"
_VOLATILE = {"ms", "oldest_pending_s"}  # clock-derived: differ call to call at any depth
_SCOPE_CLAIMS = ("apo_vaults", "apo_default_vault", "apo_read_only_vaults")
_HTTP_TRANSPORTS = frozenset({"sse", "streamable-http", "http"})  # timing fields differ call to call


def _canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str, ensure_ascii=False)


def _stable(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _stable(v) for k, v in obj.items() if k not in _VOLATILE and not str(k).endswith("_ms")}
    if isinstance(obj, list):
        return [_stable(v) for v in obj]
    return obj


def _result_hash(reply: dict[str, Any]) -> str:
    stable = _stable(reply)
    return hashlib.blake2b(_canonical(stable).encode("utf-8"), digest_size=12).hexdigest()


def index_stamp() -> tuple:
    """Cheap fingerprint of every attached vault index (db + WAL stat); () when unknown."""
    try:
        from apo_engine import sql_read

        bindings, _ = sql_read._pick(None)
        out = []
        for name, b in sorted(bindings.items()):
            for suffix in ("", "-wal"):
                try:
                    st = Path(str(b.index) + suffix).stat()
                    out.append((name, suffix, st.st_mtime_ns, st.st_size))
                except OSError:
                    out.append((name, suffix, None, None))
        return tuple(out)
    except Exception:  # noqa: BLE001 - no vault bound yet: no stamp, never a repeat tip
        return ()


class _Session:
    __slots__ = ("calls", "n", "writes")

    def __init__(self) -> None:
        self.calls: OrderedDict[str, tuple[int, str, tuple, int]] = OrderedDict()
        self.n = 0
        self.writes = 0


class RepeatCallMiddleware(Middleware):
    def __init__(self, *, max_calls: int = MAX_CALLS, max_sessions: int = MAX_SESSIONS) -> None:
        self._max_calls = max_calls
        self._max_sessions = max_sessions
        self._sessions: OrderedDict[str, _Session] = OrderedDict()
        self._lock = threading.Lock()

    def _session_key(self, context: MiddlewareContext[Any]) -> str | None:
        """The bucket this call belongs to, or None (do not track or tag it)."""
        try:
            token = get_access_token()
        except Exception:  # noqa: BLE001 - no request context
            token = None
        caller = caller_from_token(token) or ""
        claims = (getattr(token, "claims", None) or {}) if token is not None else {}
        scope = {k: claims[k] for k in _SCOPE_CLAIMS if k in claims}
        conversation = explicit_conversation_id() or ""
        ctx = getattr(context, "fastmcp_context", None)
        transport = getattr(ctx, "transport", None) if ctx is not None else None
        if transport in _HTTP_TRANSPORTS and not caller and not conversation:
            # A shared HTTP server: nothing tells one anonymous client from the next (the
            # transport session id is not used: 2026-07-28 connections mint one per request).
            return None
        # stdio / in-memory without a conversation id: the process serves one client.
        return _canonical([caller, scope, conversation])

    def _session(self, context: MiddlewareContext[Any]) -> _Session | None:
        sid = self._session_key(context)
        if sid is None:
            return None
        with self._lock:
            s = self._sessions.get(sid)
            if s is None:
                s = self._sessions[sid] = _Session()
                while len(self._sessions) > self._max_sessions:
                    self._sessions.popitem(last=False)
            self._sessions.move_to_end(sid)
            return s

    async def on_call_tool(self, context: MiddlewareContext[Any], call_next: CallNext[Any, Any]) -> Any:
        name = str(getattr(context.message, "name", "") or "")
        sess = self._session(context)
        if sess is None:
            return await call_next(context)
        with self._lock:
            sess.n += 1
            n = sess.n
        if name not in READ_ONLY_TOOLS:
            result = await call_next(context)
            with self._lock:
                sess.writes += 1
            return result
        result = await call_next(context)
        reply = getattr(result, "structured_content", None)
        if not isinstance(result, ToolResult) or not isinstance(reply, dict) or reply.get("ok") is False:
            return result
        key = name + "\0" + _canonical(getattr(context.message, "arguments", None) or {})
        digest, stamp = _result_hash(reply), index_stamp()
        with self._lock:
            prev = sess.calls.pop(key, None)
            first = n
            repeat = None
            if prev and prev[1] == digest and prev[2] == stamp and prev[3] == sess.writes and stamp:
                repeat = prev[0]
                first = prev[0]
            sess.calls[key] = (first, digest, stamp, sess.writes)
            while len(sess.calls) > self._max_calls:
                sess.calls.popitem(last=False)
        if repeat is None:
            return result
        new = {**reply, "repeat_of": repeat, "tip": TIP.format(n=repeat)}
        content = list(result.content or [])
        for i, block in enumerate(content):
            if isinstance(block, TextContent):
                content[i] = TextContent(type="text", text=json.dumps(new, ensure_ascii=False, default=str))
                break
        return ToolResult(content=content, structured_content=new, meta=getattr(result, "meta", None))
