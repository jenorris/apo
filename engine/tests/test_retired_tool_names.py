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
