"""1.0 removed the CLI-shaped tool aliases; old names get a pointed refusal."""

from __future__ import annotations

import ast
import asyncio
import importlib.util
import re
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


@pytest.mark.parametrize("old, new", [
    ("patch_note", "edit_note"), ("append_note", "edit_note"), ("patch_table", "edit_table"),
    ("filter_notes", "query"), ("graph_neighbors", "query"), ("history", "query"),
])
def test_045_tools_refuse_with_the_10_replacement(tmp_path, monkeypatch, old, new):
    mod = _server(tmp_path, monkeypatch)
    with pytest.raises(ToolError, match=f"use {new} "):
        asyncio.run(mod.mcp.call_tool(old, {}))


# --- no text the engine sends points at a tool that is gone -------------------------------------

_SRC = _SERVER.parents[1]
_GONE = re.compile(r"\b(?:patch_notes?|append_note|patch_table|filter_notes|graph_neighbors)\b|\bhistory\(")


def _runtime_strings(path: Path):
    """Every string in ``path`` that is not a docstring."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = {
        id(n.body[0].value)
        for n in ast.walk(tree)
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        and n.body and isinstance(n.body[0], ast.Expr)
    }
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs:
            yield n.lineno, n.value


def test_no_engine_string_names_a_removed_tool():
    """Messages, hints, tips and the generated desk policy; ``tool_aliases`` is the refusal map."""
    found = [
        f"{p.relative_to(_SRC)}:{line}: {text.strip()[:100]}"
        for p in sorted(_SRC.rglob("*.py")) if p.name != "tool_aliases.py"
        for line, text in _runtime_strings(p) if _GONE.search(text)
    ]
    assert found == []


@pytest.mark.parametrize("mode", ["full", "index"])
def test_desk_projection_names_only_live_tools(tmp_path, monkeypatch, mode):
    mod = _server(tmp_path, monkeypatch)
    listed = {t.name for t in asyncio.run(mod.mcp.list_tools())}
    out = asyncio.run(mod.mcp.call_tool("vault", {"request": {"action": "project", "mode": mode}}))
    body = out.structured_content["body"]
    assert "edit_note" in body and "if_match" in body
    called = set(re.findall(r"`([a-z]+_[a-z]+|query|vault)\(", body))
    assert called and called <= listed, called - listed
    assert not _GONE.search(body) and "expected_modified" not in body
