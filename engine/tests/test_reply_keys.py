"""F12: retired reply keys never come back (reply_keys owns the 1.0 names)."""

from __future__ import annotations

import ast
import json
from pathlib import Path

from apo_engine import reply_keys

ENGINE = Path(__file__).resolve().parents[1]
FIXTURE = ENGINE / "tests" / "fixtures" / "reply_shapes.json"
# Modules that build MCP/CLI replies.
REPLY_MODULES = [
    *sorted((ENGINE / "src" / "apo_engine").glob("ops_*.py")),
    ENGINE / "src" / "apo_engine" / "mcp" / "server.py",
    ENGINE / "src" / "apo_engine" / "ext" / "telemetry" / "telemetry_ops.py",
    ENGINE / "src" / "apo_engine" / "cli_ops.py",
]


def test_golden_reply_shapes_carry_no_retired_key() -> None:
    shapes = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert reply_keys.retired_keys_in(shapes) == []


def _emitted_keys(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            for k in node.keys:
                if isinstance(k, ast.Constant) and isinstance(k.value, str):
                    yield k.value, k.lineno
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store):
            if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
                yield node.slice.value, node.lineno
        elif isinstance(node, ast.Call) and getattr(node.func, "id", None) == "_err":
            for kw in node.keywords:
                if kw.arg:
                    yield kw.arg, node.lineno


def test_reply_modules_do_not_emit_retired_keys() -> None:
    hits = []
    for path in REPLY_MODULES:
        for key, line in _emitted_keys(ast.parse(path.read_text(encoding="utf-8"))):
            if key in reply_keys.RETIRED:
                hits.append(f"{path.name}:{line}: {key} -> {reply_keys.RETIRED[key]}")
    assert hits == []


def test_retired_keys_in_walks_nested_replies() -> None:
    reply = {"ok": True, "results": [{"path": "a.md", "mtime": 1.0}], "file_bytes": 3}
    assert reply_keys.retired_keys_in(reply) == ["results[].mtime", "file_bytes"]
