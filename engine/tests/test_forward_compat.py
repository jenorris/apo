"""0.45.2 forward compatibility: the 1.0 names work on 0.45 (forward_compat).

A caller written for 1.0 (expected_modified, reply ``modified``/``bytes``,
``sort="modified"``) must work against this engine, and every 1.0 removal that
had no 0.45 warning (D11, D12) is now counted so the soak gate can see it.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastmcp import Client

from apo_engine import config, deprecations, forward_compat, ops
from apo_engine.patch_ops import ReplaceSectionOp

_SERVER = Path(__file__).resolve().parents[1] / "src" / "apo_engine" / "mcp" / "server.py"
_COLLECTION = "forward_compat_test"
_NOTE = "---\ntitle: N\nstatus: active\n---\n\n# N\n\n## Log\n\n- one\n"


# --------------------------------------------------------------------------- #
# Unit: guard folding, reply twins, patch-op scan
# --------------------------------------------------------------------------- #
def test_resolve_guard_takes_either_name(monkeypatch):
    monkeypatch.delenv("APO_STRICT_DEPRECATIONS", raising=False)
    assert forward_compat.resolve_guard(None, None) == (None, None, False)
    assert forward_compat.resolve_guard(None, 5.0) == (5.0, None, False)
    assert forward_compat.resolve_guard(5.0, None) == (5.0, None, True)
    assert forward_compat.resolve_guard(5.0, 5.0) == (5.0, None, False)
    value, refused, _old = forward_compat.resolve_guard(5.0, 6.0)
    assert value is None and refused["error"] == "bad_request"


def test_resolve_guard_refuses_old_name_under_strict(monkeypatch):
    monkeypatch.setenv("APO_STRICT_DEPRECATIONS", "1")
    _value, refused, old = forward_compat.resolve_guard(5.0, None)
    assert old and refused["error"] == "deprecated"
    assert refused["deprecated"] == ["write_guard.expected_mtime"]
    assert forward_compat.resolve_guard(None, 5.0) == (5.0, None, False)


def test_reply_twins_sit_next_to_the_old_key():
    out = {"ok": True, "mtime": 12.5, "size": 40, "content": "x", "actual_mtime": 3}
    forward_compat.add_reply_twins(out)
    assert list(out) == ["ok", "mtime", "modified", "size", "bytes", "content", "actual_mtime", "actual_modified"]
    assert out["modified"] == 12.5 and out["bytes"] == 40 and out["actual_modified"] == 3.0


def test_reply_twins_leave_iso_strings_and_existing_keys():
    out = {"modified": "2026-12-13T00:00:00Z", "mtime": 1.0, "file_bytes": 7, "size": 9}
    forward_compat.add_reply_twins(out)
    assert out["modified"] == "2026-12-13T00:00:00Z"  # never overwritten
    assert out["bytes"] == 7  # first source wins
    iso_only = {"git_tip_mtime": "2026-12-13", "size": True}
    assert forward_compat.add_reply_twins(dict(iso_only)) == iso_only


def test_patch_op_codes_cover_models_and_dicts():
    ops_ = [
        {"op": "append", "text": "x"},
        ReplaceSectionOp.model_validate({"op": "replace_section", "target": "Log", "text": "y"}),
        {"op": "set_field", "field": "a", "value": 1},
    ]
    assert forward_compat.patch_op_codes(ops_) == ["patch_note.append_ops", "patch_note.target_alias"]
    assert forward_compat.patch_op_codes([{"op": "set_field", "field": "a", "value": 1}]) == []
    assert forward_compat.patch_op_codes(None) == []


def test_every_code_is_documented():
    for code in (
        "write_guard.expected_mtime",
        "mcp.backlinks",
        "patch_note.append_ops",
        "patch_note.target_alias",
        "filter_notes.sort_mtime",
    ):
        assert code in deprecations.CODES


# --------------------------------------------------------------------------- #
# End to end over the real MCP server
# --------------------------------------------------------------------------- #
@pytest.fixture
def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    root = tmp_path / "vault"
    (root / "areas").mkdir(parents=True)
    monkeypatch.setattr(config, "NOTES_ROOT", root)
    monkeypatch.setattr(config, "INDEX_PATH", tmp_path / "index.db")
    monkeypatch.setattr(config, "COLLECTION", _COLLECTION)
    monkeypatch.setattr(config, "OKF_CONTRACT", "")
    monkeypatch.setattr(config, "OKF_ENFORCEMENT", "off")
    ops._recent_touches.clear()
    monkeypatch.setenv("APO_NOTES_ROOT", str(root))
    monkeypatch.setenv("APO_INDEX", str(tmp_path / "index.db"))
    monkeypatch.setenv("APO_COLLECTION", _COLLECTION)
    monkeypatch.delenv("APO_STRICT_DEPRECATIONS", raising=False)
    monkeypatch.delenv("APO_MCP_LEAN", raising=False)
    spec = importlib.util.spec_from_file_location("apo_mcp_forward_compat", _SERVER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.vault_root = root
    return mod


def _seed(root: Path, rel: str, text: str = _NOTE) -> float:
    full = root / rel
    full.write_text(text, encoding="utf-8")
    old = time.time() - 100
    os.utime(full, (old, old))
    return full.stat().st_mtime


def _call(mod, tool: str, args: dict):
    async def run():
        async with Client(mod.mcp) as client:
            return await client.call_tool(tool, args, raise_on_error=False)

    return asyncio.run(run())


def _payload(result) -> dict:
    if result.structured_content is not None:
        return result.structured_content
    return json.loads(result.content[0].text)


def _list(mod):
    async def run():
        async with Client(mod.mcp) as client:
            return await client.list_tools()

    return {t.name: t for t in asyncio.run(run())}


def test_published_schema_has_the_1_0_guard_only(server):
    tools = _list(server)
    for name in ("write_note", "append_note", "patch_note", "move_note", "delete_note", "patch_table"):
        props = tools[name].inputSchema["properties"]
        assert "expected_modified" in props, name
        assert "expected_mtime" not in props, name
    assert tools["filter_notes"].inputSchema["properties"]["sort"]["default"] == "modified"


def test_read_then_write_with_1_0_names(server):
    _seed(server.vault_root, "areas/n.md")
    read = _payload(_call(server, "read_note", {"path": "areas/n.md"}))
    assert read["modified"] == read["mtime"] and read["bytes"] == read["size"]
    out = _payload(
        _call(server, "write_note", {"path": "areas/n.md", "content": "# N2\n", "expected_modified": read["modified"]})
    )
    assert out["ok"] is True, out
    assert out["modified"] == out["mtime"]
    assert "deprecated" not in out


def test_stale_write_names_actual_modified(server):
    _seed(server.vault_root, "areas/n.md")
    out = _payload(_call(server, "write_note", {"path": "areas/n.md", "content": "x\n", "expected_modified": 1.0}))
    assert out["ok"] is False and out["error"] == "stale_write", out
    assert out["actual_modified"] == out["actual_mtime"]
    assert out["expected_modified"] == 1.0


def test_old_guard_name_still_works_and_is_counted(server):
    mtime = _seed(server.vault_root, "areas/n.md")
    out = _payload(_call(server, "append_note", {"path": "areas/n.md", "text": "- two", "expected_mtime": mtime}))
    assert out["ok"] is True, out
    assert out["deprecated"] == ["write_guard.expected_mtime"]


def test_conflicting_guards_are_refused(server):
    mtime = _seed(server.vault_root, "areas/n.md")
    out = _payload(
        _call(
            server,
            "patch_note",
            {
                "path": "areas/n.md",
                "ops": [{"op": "set_field", "field": "status", "value": "done"}],
                "expected_mtime": mtime,
                "expected_modified": mtime + 1,
            },
        )
    )
    assert out["ok"] is False and out["error"] == "bad_request"


def test_old_guard_refused_under_strict(server, monkeypatch):
    mtime = _seed(server.vault_root, "areas/n.md")
    monkeypatch.setenv("APO_STRICT_DEPRECATIONS", "1")
    out = _payload(_call(server, "delete_note", {"path": "areas/n.md", "expected_mtime": mtime}))
    assert out["error"] == "deprecated"
    assert (server.vault_root / "areas/n.md").exists()
    ok = _payload(_call(server, "delete_note", {"path": "areas/n.md", "expected_modified": mtime}))
    assert ok["ok"] is True, ok


def test_filter_sort_modified_and_mtime(server):
    _seed(server.vault_root, "areas/a.md")
    new = _payload(_call(server, "filter_notes", {"folder": "areas", "sort": "modified"}))
    assert new["ok"] is True and "deprecated" not in new
    old = _payload(_call(server, "filter_notes", {"folder": "areas", "sort": "mtime"}))
    assert old["deprecated"] == ["filter_notes.sort_mtime"]
    assert [n["path"] for n in new["notes"]] == [n["path"] for n in old["notes"]]


def test_backlinks_and_append_ops_are_counted(server):
    _seed(server.vault_root, "areas/n.md")
    bl = _payload(_call(server, "backlinks", {"path": "areas/n.md"}))
    assert bl["deprecated"] == ["mcp.backlinks"]
    out = _payload(
        _call(server, "patch_note", {"path": "areas/n.md", "ops": [{"op": "append", "heading": "Log", "text": "- two"}]})
    )
    assert out["ok"] is True, out
    assert "patch_note.append_ops" in out["deprecated"]
    tgt = _payload(
        _call(
            server,
            "patch_note",
            {"path": "areas/n.md", "ops": [{"op": "replace_section", "target": "Log", "text": "- three"}]},
        )
    )
    assert "patch_note.target_alias" in tgt["deprecated"], tgt


def test_removed_surface_refused_under_strict(server, monkeypatch):
    _seed(server.vault_root, "areas/n.md")
    monkeypatch.setenv("APO_STRICT_DEPRECATIONS", "1")
    assert _payload(_call(server, "backlinks", {"path": "areas/n.md"}))["error"] == "deprecated"
    assert _payload(_call(server, "filter_notes", {"sort": "mtime"}))["error"] == "deprecated"
    before = (server.vault_root / "areas/n.md").read_text(encoding="utf-8")
    out = _payload(
        _call(server, "patch_note", {"path": "areas/n.md", "ops": [{"op": "append_eof", "text": "- z"}]})
    )
    assert out["error"] == "deprecated"
    assert (server.vault_root / "areas/n.md").read_text(encoding="utf-8") == before


# --------------------------------------------------------------------------- #
# apo-local
# --------------------------------------------------------------------------- #
def _apo_local(tmp_path: Path, root: Path, *argv: str) -> tuple[int, dict]:
    env = {
        **os.environ,
        "APO_NOTES_ROOT": str(root),
        "APO_INDEX": str(tmp_path / "index.db"),
        "APO_COLLECTION": _COLLECTION,
    }
    env.pop("APO_STRICT_DEPRECATIONS", None)
    proc = subprocess.run(
        [sys.executable, "-m", "apo_engine.cli_ops", *argv],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )
    start = proc.stdout.find("{")
    return proc.returncode, json.loads(proc.stdout[start:]) if start >= 0 else {}


def test_apo_local_expected_modified(tmp_path):
    root = tmp_path / "vault"
    (root / "areas").mkdir(parents=True)
    mtime = _seed(root, "areas/n.md")
    code, out = _apo_local(
        tmp_path, root, "write", "areas/n.md", "--content", "# N3\n", "--expected-modified", repr(mtime), "--no-diff"
    )
    assert code == 0 and out["ok"] is True, out
    assert out["modified"] == out["mtime"]
    code, out = _apo_local(
        tmp_path, root, "append", "areas/n.md", "- x", "--expected-mtime", repr(out["mtime"]), "--no-diff"
    )
    assert code == 0 and out["deprecated"] == ["write_guard.expected_mtime"], out
