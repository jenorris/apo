"""A repeated read-only call gets repeat_of + tip; nothing else in the reply changes."""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path

_SERVER = Path(__file__).resolve().parents[1] / "src" / "apo_engine" / "mcp" / "server.py"


def _server(tmp_path, monkeypatch):
    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setenv("APO_NOTES_ROOT", str(vault))
    monkeypatch.setenv("APO_INDEX", str(tmp_path / "index.db"))
    monkeypatch.setenv("APO_RUNTIME_COLLECTION", "repeat_call_test")
    spec = importlib.util.spec_from_file_location("apo_mcp_repeat_call", _SERVER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_repeat_gets_a_tip_and_a_write_resets_it(tmp_path, monkeypatch):
    mod = _server(tmp_path, monkeypatch)
    from fastmcp import Client

    async def run():
        out = []
        async with Client(mod.mcp) as c:
            await c.call_tool("write_note", {"path": "areas/r.md", "content": "# R\n"}, raise_on_error=False)
            for args in ({"path": "areas/r.md"}, {"path": "areas/r.md"}, {"path": "areas/r.md", "mode": "toc"}):
                out.append(await c.call_tool("read_note", args, raise_on_error=False))
            await c.call_tool("write_note", {"path": "areas/r.md", "content": "# R\n\nmore\n", "confirm_overwrite": True},
                              raise_on_error=False)
            out.append(await c.call_tool("read_note", {"path": "areas/r.md"}, raise_on_error=False))
            out.append(await c.call_tool("read_note", {"path": "areas/r.md"}, raise_on_error=False))
        return out

    first, again, other, after_write, after_write2 = [r.structured_content for r in asyncio.run(run())]
    assert first["ok"] and "repeat_of" not in first
    assert again["repeat_of"] == 2 and "call 2" in again["tip"]
    assert {k: v for k, v in again.items() if k not in ("repeat_of", "tip")} == first
    assert "repeat_of" not in other  # different args
    assert "repeat_of" not in after_write  # a write happened in between
    assert after_write2["repeat_of"] == 6


def test_sessions_are_isolated_and_memory_is_bounded(tmp_path, monkeypatch):
    mod = _server(tmp_path, monkeypatch)
    from fastmcp import Client

    from apo_engine.repeat_call_middleware import RepeatCallMiddleware

    mw = next(m for m in mod.mcp.middleware if isinstance(m, RepeatCallMiddleware))

    async def run():
        async with Client(mod.mcp) as a:
            await a.call_tool("write_note", {"path": "areas/s.md", "content": "# S\n"}, raise_on_error=False)
            await a.call_tool("read_note", {"path": "areas/s.md"})
            await a.call_tool("read_note", {"path": "areas/s.md", "_apo": {"conversation_id": "other"}})
            again = await a.call_tool("read_note", {"path": "areas/s.md", "_apo": {"conversation_id": "other"}})
            mine = await a.call_tool("read_note", {"path": "areas/s.md"})
            return again.structured_content, mine.structured_content

    again, mine = asyncio.run(run())
    assert again["repeat_of"] and mine["repeat_of"] and again["repeat_of"] != mine["repeat_of"]  # separate buckets
    assert len(mw._sessions) == 2 and all(len(s.calls) <= mw._max_calls for s in mw._sessions.values())


def _over_http(mod, calls, *, tokens=None):
    """Run each client's calls as a separate client on a (simulated) shared HTTP transport.

    ``tokens[i]`` is the access token client ``i`` presents (None = anonymous).
    """
    from unittest import mock

    from fastmcp import Client
    from fastmcp.server.context import _current_transport

    from apo_engine import repeat_call_middleware as rcm

    async def run():
        out = []
        for i, client_calls in enumerate(calls):
            tok = (tokens or [None] * len(calls))[i]
            reset = _current_transport.set("streamable-http")
            try:
                with mock.patch.object(rcm, "get_access_token", return_value=tok):
                    async with Client(mod.mcp) as c:
                        out.append([(await c.call_tool(t, a, raise_on_error=False)).structured_content
                                    for t, a in client_calls])
            finally:
                _current_transport.reset(reset)
        return out
    return asyncio.run(run())


def test_http_clients_without_identity_do_not_share_repeat_memory(tmp_path, monkeypatch):
    """L1: anonymous clients of one HTTP server must not see each other's call numbers."""
    mod = _server(tmp_path, monkeypatch)
    read = ("read_note", {"path": "areas/s.md"})
    a, b = _over_http(mod, [[("write_note", {"path": "areas/s.md", "content": "# S\n"}), read, read], [read]])
    assert all("repeat_of" not in r for r in a[1:]), a  # no identity at all: never tagged
    assert "repeat_of" not in b[0], b


def test_http_clients_are_keyed_by_caller_identity(tmp_path, monkeypatch):
    """L1: two token clients with the same (or no) conversation id get separate buckets."""
    from fastmcp.server.auth import AccessToken

    mod = _server(tmp_path, monkeypatch)
    alice = AccessToken(token="a", client_id="alice", scopes=[], claims={})
    bob = AccessToken(token="b", client_id="bob", scopes=[], claims={})
    read = ("read_note", {"path": "areas/s.md", "_apo": {"conversation_id": "shared"}})
    a, b = _over_http(
        mod,
        [[("write_note", {"path": "areas/s.md", "content": "# S\n"}), read, read], [read, read]],
        tokens=[alice, bob],
    )
    assert "repeat_of" not in a[1] and a[2]["repeat_of"] == 1, a
    assert "repeat_of" not in b[0], b  # bob's first read is not a repeat of alice's call
    assert b[1]["repeat_of"] == 1, b


def test_query_repeat_is_caught_while_a_vault_lags(tmp_path, monkeypatch):
    """index_lag.*.oldest_pending_s grows with the clock; it must not hide a repeated query."""
    import json
    import os
    import time

    from apo_engine import vaults

    (tmp_path / "vault").mkdir()
    cfg = tmp_path / "vaults.json"
    cfg.write_text(json.dumps({"default": "t", "vaults": {"t": {
        "root": str(tmp_path / "vault"), "index": str(tmp_path / "t.db")}}}), encoding="utf-8")
    monkeypatch.setenv("APO_VAULTS", str(cfg))
    vaults.invalidate_bindings_cache()
    (tmp_path / "srv").mkdir()
    mod = _server(tmp_path / "srv", monkeypatch)
    from fastmcp import Client

    async def run():
        async with Client(mod.mcp) as c:
            await c.call_tool("write_note", {"path": "areas/q.md", "content": "# Q\n"}, raise_on_error=False)
            from apo_engine import indexing

            _, binds = vaults.load_bindings(force=True)
            with vaults.bind(binds["t"]):
                indexing.index_vault(verbose=False)
            lag = tmp_path / "vault" / "areas" / "lagging.md"
            lag.parent.mkdir(parents=True, exist_ok=True)
            lag.write_text("# Lagging\n", encoding="utf-8")
            past = time.time() - 50
            os.utime(lag, (past, past))
            sql = {"sql": "SELECT path FROM notes ORDER BY path"}
            a = await c.call_tool("query", sql, raise_on_error=False)
            time.sleep(0.3)
            b = await c.call_tool("query", sql, raise_on_error=False)
        return a.structured_content, b.structured_content

    first, again = asyncio.run(run())
    lag = next(iter(first["index_lag"].values())) if isinstance(first.get("index_lag"), dict) else {}
    assert lag.get("oldest_pending_s"), first  # the fixture really lags
    assert again.get("repeat_of"), again
