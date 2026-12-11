"""1.0: a refused call ({ok: false}) sets MCP isError; the reply is unchanged."""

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
    monkeypatch.setenv("APO_RUNTIME_COLLECTION", "refusal_flag_test")
    spec = importlib.util.spec_from_file_location("apo_mcp_refusal_flag", _SERVER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod



def test_refusal_sets_is_error_and_keeps_the_reply(tmp_path, monkeypatch):
    mod = _server(tmp_path, monkeypatch)
    from fastmcp import Client

    async def run():
        async with Client(mod.mcp) as c:
            await c.call_tool("write_note", {"path": "areas/flag.md", "content": "# F\n"}, raise_on_error=False)
            bad = await c.call_tool("write_note", {"path": "areas/flag.md", "content": "# F\n\nx\n"},
                                    raise_on_error=False)
            good = await c.call_tool("read_note", {"path": "areas/flag.md"}, raise_on_error=False)
            return bad, good

    bad, good = asyncio.run(run())
    assert bad.is_error is True
    assert bad.structured_content["error"] == "overwrite_unconfirmed"
    assert "actual_modified" in bad.structured_content
    assert good.is_error is False
    assert good.structured_content["ok"] is True
