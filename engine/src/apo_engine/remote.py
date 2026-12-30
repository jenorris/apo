"""`apo-engine call|tools`: raw MCP over HTTP to a running server (stdlib only).

Replaces the Go client ``apo-remote`` (D22). Talks to whichever server
``--server-url`` / ``$APO_MCP_URL`` names, with no local vault access, so it
works against a containerized engine too.

- ``tools`` prints one ``name  first-line-of-description`` row per tool.
- ``call <tool> [--args '<json>']`` prints the result as indented JSON (the
  structured result when the server sends one, else the text content, parsed
  as JSON when it is JSON). ``--args`` omitted: a JSON object on stdin, else
  ``{}``. Exits 1 when the server marks the result ``isError``.

Global flags, before or after the verb's own: ``--server-url URL`` (default
``$APO_MCP_URL`` or :data:`DEFAULT_SERVER_URL`), ``--bearer-token TOK``
(default ``$APO_MCP_TOKEN``). The pre-1.0 names ``--server`` / ``APO_SERVER_URL``
and ``--token`` / ``APO_TOKEN`` are refused with the new name.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any

DEFAULT_SERVER_URL = "http://127.0.0.1:8878/mcp"
_PROTOCOL_VERSION = "2025-03-26"
_TIMEOUT_S = 120
_RENAMED_FLAGS = {"--server": "--server-url", "--token": "--bearer-token"}
_RENAMED_ENV = {"APO_SERVER_URL": "APO_MCP_URL", "APO_TOKEN": "APO_MCP_TOKEN"}


class RemoteError(Exception):
    """A usage, transport or protocol failure; printed as ``apo-engine: <message>``."""


def _env(canonical: str, fallback: str) -> str:
    for old, new in _RENAMED_ENV.items():
        if new == canonical and (os.environ.get(old) or "").strip():
            raise RemoteError(f"{old} was renamed {canonical} in Apo 1.0; rename it in your environment")
    return (os.environ.get(canonical) or "").strip() or fallback


def _split_args(argv: list[str], value_flags: set[str]) -> tuple[str, str, list[str], dict[str, str]]:
    """Return (server_url, token, positionals, verb flags) from ``argv``."""
    server_url = _env("APO_MCP_URL", DEFAULT_SERVER_URL)
    token = _env("APO_MCP_TOKEN", "")
    positionals: list[str] = []
    flags: dict[str, str] = {}
    i = 0
    while i < len(argv):
        tok = argv[i]
        head, eq, val = tok.partition("=") if tok.startswith("--") else (tok, "", "")
        if head in _RENAMED_FLAGS:
            raise RemoteError(f"{head} was renamed {_RENAMED_FLAGS[head]} in Apo 1.0")
        name = head[2:] if head.startswith("--") else ""
        if head in ("--server-url", "--bearer-token") or name in value_flags:
            if not eq:
                if i + 1 >= len(argv) or argv[i + 1].startswith("--"):
                    raise RemoteError(f"{head} requires a value")
                i += 1
                val = argv[i]
            if not val:
                raise RemoteError(f"{head} requires a non-empty value")
            if head == "--server-url":
                server_url = val
            elif head == "--bearer-token":
                token = val
            else:
                flags[name] = val
        elif head.startswith("--"):
            raise RemoteError(f"unknown flag {head}")
        else:
            positionals.append(tok)
        i += 1
    return server_url, token, positionals, flags


def sse_payload(body: str) -> str:
    """The last event's data in an event stream ("" when there is none).

    Lines end only at LF, CRLF or CR (the event-stream format). ``str.splitlines`` also
    breaks at U+2028, U+2029 and U+0085, which JSON may carry unescaped inside a string.
    """
    last = ""
    for event in body.replace("\r\n", "\n").replace("\r", "\n").split("\n\n"):
        data = "\n".join(ln[5:].strip(" ") for ln in event.split("\n") if ln.startswith("data:"))
        last = data or last
    return last


class _Session:
    """One streamable-HTTP MCP session: initialize once, then requests."""

    def __init__(self, url: str, token: str) -> None:
        self.url = url
        self.token = token
        self.session_id: str | None = None
        self._next_id = 0

    def _post(self, payload: dict[str, Any]) -> dict[str, Any] | None:
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        req = urllib.request.Request(self.url, data=json.dumps(payload).encode(), headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=_TIMEOUT_S) as resp:
                self.session_id = resp.headers.get("Mcp-Session-Id") or self.session_id
                body = resp.read().decode("utf-8", "replace")
                if "event-stream" in (resp.headers.get("Content-Type") or ""):
                    body = sse_payload(body)
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace").strip()[:300]
            raise RemoteError(f"{self.url}: HTTP {e.code} {e.reason}" + (f": {detail}" if detail else "")) from e
        except (urllib.error.URLError, OSError) as e:
            raise RemoteError(f"cannot reach the Apo engine at {self.url}: {e}") from e
        if not body.strip():
            return None
        try:
            return json.loads(body)
        except json.JSONDecodeError as e:
            raise RemoteError(f"{self.url}: unreadable response: {body[:300]}") from e

    def request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self._next_id += 1
        reply = self._post({"jsonrpc": "2.0", "id": self._next_id, "method": method, "params": params})
        if not reply:
            raise RemoteError(f"{method}: empty response")
        if "error" in reply:
            err = reply["error"]
            raise RemoteError(str(err.get("message") or err) if isinstance(err, dict) else str(err))
        return reply.get("result") or {}

    def open(self) -> _Session:
        self.request(
            "initialize",
            {
                "protocolVersion": _PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "apo-engine", "version": _version()},
            },
        )
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return self


def _version() -> str:
    try:
        from importlib.metadata import version

        return version("apo-engine")
    except Exception:  # noqa: BLE001 - version is informational only
        return "unknown"


def _result_value(result: dict[str, Any]) -> Any:
    """Structured content when present, else the text content (parsed as JSON when it is)."""
    if result.get("structuredContent") is not None:
        return result["structuredContent"]
    text = "".join(c.get("text", "") for c in result.get("content") or [] if c.get("type") == "text")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def cmd_tools(argv: list[str], out=sys.stdout) -> int:
    url, token, positionals, _ = _split_args(argv, set())
    if positionals:
        raise RemoteError(f"unexpected argument {positionals[0]!r} for tools")
    sess = _Session(url, token).open()
    tools: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        result = sess.request("tools/list", {"cursor": cursor} if cursor else {})
        tools.extend(result.get("tools") or [])
        cursor = result.get("nextCursor")
        if not cursor:
            break
    for t in tools:
        desc = (t.get("description") or "").split("\n", 1)[0]
        out.write(f"{t.get('name', ''):<18} {desc}\n")
    return 0


def cmd_call(argv: list[str], out=sys.stdout, stdin=sys.stdin) -> int:
    url, token, positionals, flags = _split_args(argv, {"args"})
    if not positionals:
        raise RemoteError("usage: apo-engine call <tool> [--args '<json>']")
    if len(positionals) > 1:
        raise RemoteError(f"unexpected argument {positionals[1]!r} for call")
    raw = flags.get("args", "")
    if not raw and stdin is not None and not stdin.isatty():
        raw = stdin.read().strip()
    try:
        tool_args = json.loads(raw or "{}")
    except json.JSONDecodeError as e:
        raise RemoteError(f"--args is not a JSON object: {e}") from e
    if not isinstance(tool_args, dict):
        raise RemoteError("--args is not a JSON object")
    result = _Session(url, token).open().request("tools/call", {"name": positionals[0], "arguments": tool_args})
    out.write(json.dumps(_result_value(result), indent=2, ensure_ascii=False) + "\n")
    return 1 if result.get("isError") else 0


def main(argv: list[str]) -> int:
    """Run ``call`` or ``tools`` (``argv[0]``); print errors as ``apo-engine: …``."""
    verb, rest = argv[0], argv[1:]
    try:
        return cmd_tools(rest) if verb == "tools" else cmd_call(rest)
    except RemoteError as e:
        print(f"apo-engine: {e}", file=sys.stderr)
        return 1
