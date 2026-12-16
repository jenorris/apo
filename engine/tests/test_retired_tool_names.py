"""1.0 removed the CLI-shaped tool aliases; old names get a pointed refusal."""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path

import pytest
from fastmcp.exceptions import ToolError

from apo_engine.tool_aliases import RETIRED_TOOL_NAMES

_SERVER = Path(__file__).resolve().parents[1] / "src" / "apo_engine" / "mcp" / "server.py"


def _server(tmp_path, monkeypatch):
    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setenv("APO_NOTES_ROOT", str(vault))
    monkeypatch.setenv("APO_INDEX", str(tmp_path / "index.db"))
    monkeypatch.setenv("APO_RUNTIME_COLLECTION", "retired_names_test")
    spec = importlib.util.spec_from_file_location("apo_mcp_retired_names", _SERVER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_old_names_are_not_listed_and_refuse_with_the_new_name(tmp_path, monkeypatch):
    mod = _server(tmp_path, monkeypatch)
    listed = {t.name for t in asyncio.run(mod.mcp.list_tools())}
    assert not listed & set(RETIRED_TOOL_NAMES)
    assert set(RETIRED_TOOL_NAMES.values()) <= listed
    with pytest.raises(ToolError, match="use read_note"):
        asyncio.run(mod.mcp.call_tool("read", {"path": "x.md"}))


def test_hidden_045_tools_are_unlisted_but_callable(tmp_path, monkeypatch):
    from apo_engine.tool_aliases import HIDDEN_TOOLS

    from test_toolset import _load_server

    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "n.md").write_text("---\ntitle: N\n---\n\n# N\n", encoding="utf-8")
    mod = _load_server(vault, tmp_path / "index.db", "hidden_tools_test", None)

    async def go():
        from fastmcp import Client

        async with Client(mod.mcp) as c:
            listed = {t.name for t in await c.list_tools()}
            r = await c.call_tool("patch_note", {"path": "n.md", "ops": [
                {"op": "set_field", "field": "status", "value": "x"}]}, raise_on_error=False)
            return listed, r

    listed, r = asyncio.run(go())
    assert not listed & set(HIDDEN_TOOLS)
    assert set(HIDDEN_TOOLS.values()) <= listed
    assert not r.is_error
    assert "status: x" in (tmp_path / "vault" / "n.md").read_text(encoding="utf-8")
