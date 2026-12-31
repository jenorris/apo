"""An etag from a read that showed part of a note edits it but never replaces it whole (#171)."""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path

import pytest
from fastmcp import Client

from apo_engine import config, core, embeddings, ops, ops_edit, ops_guard

_SERVER = Path(__file__).resolve().parents[1] / "src" / "apo_engine" / "mcp" / "server.py"

FM = "---\ntitle: Log\nstatus: open\n---\n\n"
BODY = "# Log\n\nintro\n\n## A\n\nfact a\n\n## B\n\nfact b\n\n| Item | Qty |\n|---|---|\n| Rope | 1 |\n"
NEW = "# Log\n\nshort\n"

PARTIAL_READS = [
    {"heading": "A"},
    {"mode": "toc"},
    {"max_chars": 10},
    {"start_line": 1, "end_line": 3},
    {"raw": True, "max_chars": 10},
    {"fields": ["title"]},  # write_note would drop the hidden status
    {"fields": []},
]
WHOLE_READS = [{}, {"force": True}, {"raw": True}, {"max_chars": 100_000}, {"fields": ["title", "status"]},
               {"heading": "Log"}, {"start_line": 1, "end_line": 1000}]


@pytest.fixture
def vault(tmp_path, monkeypatch):
    root = tmp_path / "vault"
    root.mkdir()
    monkeypatch.setattr(config, "NOTES_ROOT", root)
    monkeypatch.setattr(config, "INDEX_PATH", tmp_path / "index.db")
    monkeypatch.setattr(config, "COLLECTION", "partial_etag_test")
    ops_guard._recent_touches.clear()
    (root / "n.md").write_text(FM + BODY, encoding="utf-8")
    return root


@pytest.fixture
def call(vault):
    """Run (tool, args) steps on one real server; a callable step gets the replies so far."""
    spec = importlib.util.spec_from_file_location("apo_mcp_partial_etag", _SERVER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    def run(*steps):
        async def go():
            out = []
            async with Client(mod.mcp) as c:
                for step in steps:
                    tool, args = step(out) if callable(step) else step
                    out.append((await c.call_tool(tool, args, raise_on_error=False)).structured_content)
            return out

        return asyncio.run(go())

    return run


def _replace(replies, path="n.md"):
    return "write_note", {"path": path, "content": NEW, "if_match": replies[-1]["etag"]}


@pytest.mark.parametrize("args", PARTIAL_READS, ids=str)
def test_partial_read_etag_cannot_replace_the_note(vault, call, args):
    read, wrote = call(("read_note", {"path": "n.md", **args}), _replace)
    assert read["ok"] and read["etag"].endswith("-partial") and "partial_read" not in read
    assert wrote["ok"] is False and wrote["error"] == "partial_read", wrote
    assert "force=true" in wrote["message"] and "actual_modified" not in wrote
    assert (vault / "n.md").read_text(encoding="utf-8") == FM + BODY


@pytest.mark.parametrize("args", WHOLE_READS, ids=str)
def test_whole_read_etag_replaces_the_note(vault, call, args):
    read, wrote = call(("read_note", {"path": "n.md", **args}), _replace)
    assert float(read["etag"]) and wrote["ok"], (read, wrote)
    assert "short" in (vault / "n.md").read_text(encoding="utf-8")


def test_the_refusal_says_how_to_go_on(call):
    *_, wrote = call(("read_note", {"path": "n.md", "heading": "A"}), _replace,
                     ("read_note", {"path": "n.md", "force": True}), _replace)
    assert wrote["ok"], wrote


@pytest.mark.parametrize("tool, args", [
    ("edit_note", {"path": "n.md", "heading": "A", "append": "more"}),
    ("edit_note", {"path": "n.md", "frontmatter_patch": {"status": "open"}}),  # nothing to change
    ("edit_table", {"path": "n.md", "sql": "UPDATE t SET Qty='2' WHERE Item='Rope'"}),
    ("edit_table", {"path": "n.md", "sql": "UPDATE t SET Qty='2' WHERE Item='none'"}),
], ids=["edit", "noop", "table", "table-noop"])
def test_an_edit_takes_a_partial_etag_and_returns_one(call, tool, args):
    _, edited, wrote = call(("read_note", {"path": "n.md", "heading": "A"}),
                            lambda r: (tool, {**args, "if_match": r[-1]["etag"]}), _replace)
    assert edited["ok"] and edited["etag"].endswith("-partial"), edited
    assert wrote["error"] == "partial_read"


def test_an_edit_after_a_whole_read_keeps_a_whole_etag(call):
    _, edited, wrote = call(("read_note", {"path": "n.md"}),
                            lambda r: ("edit_note", {"path": "n.md", "append": "x", "if_match": r[-1]["etag"]}),
                            _replace)
    assert edited["ok"] and wrote["ok"], (edited, wrote)


def test_edit_notes_keeps_each_items_mark(vault, call):
    (vault / "m.md").write_text(FM + BODY, encoding="utf-8")
    *_, out = call(("read_note", {"path": "n.md", "heading": "A"}), ("read_note", {"path": "m.md"}),
                   lambda r: ("edit_notes", {"items": [{"path": "n.md", "append": "x", "if_match": r[0]["etag"]},
                                                       {"path": "m.md", "append": "x", "if_match": r[1]["etag"]}]}))
    assert out["ok"], out
    assert [r["etag"].endswith("-partial") for r in out["results"]] == [True, False]


@pytest.mark.parametrize("read_args, partial", [(None, True), ({"heading": "A"}, True), ({}, False)])
def test_move_does_not_turn_an_unread_note_into_a_read_one(call, read_args, partial):
    def move(r):
        return "move_note", {"src": "n.md", "dst": "z.md", **({"if_match": r[-1]["etag"]} if r else {})}

    steps = [("read_note", {"path": "n.md", **read_args})] if read_args is not None else []
    *_, moved, wrote = call(*steps, move, lambda r: _replace(r, "z.md"))
    assert moved["ok"] and moved["etag"].endswith("-partial") is partial, moved
    assert wrote["ok"] is not partial, wrote


def test_delete_takes_a_partial_etag(vault, call):
    _, out = call(("read_note", {"path": "n.md", "mode": "toc"}),
                  lambda r: ("delete_note", {"path": "n.md", "if_match": r[-1]["etag"]}))
    assert out["ok"] and not (vault / "n.md").exists(), out


def test_stale_edit_offers_a_retry_value_that_cannot_replace_the_note(vault, call):
    def stale(r):
        return "edit_note", {"path": "n.md", "append": "x", "if_match": "1.0"}

    bad, wrote, retried = call(
        stale,
        lambda r: ("write_note", {"path": "n.md", "content": NEW, "if_match": r[0]["actual_modified"]}),
        lambda r: ("edit_note", {"path": "n.md", "append": "x", "if_match": r[0]["actual_modified"]}))
    assert bad["error"] == "stale_write" and wrote["error"] == "partial_read" and retried["ok"], (bad, wrote, retried)


def test_a_partial_etag_is_still_checked_for_staleness(call):
    out, = call(("edit_note", {"path": "n.md", "append": "x", "if_match": "1.0-partial"}))
    assert out["error"] == "stale_write"


@pytest.mark.parametrize("text, partial", [(FM + BODY, True), ("# Solo\n\nonly section\n", False)])
def test_chunk_read(vault, monkeypatch, text, partial):
    (vault / "n.md").write_text(text, encoding="utf-8")
    monkeypatch.setattr(embeddings, "embed", lambda texts, **k: [[1.0] + [0.0] * 15 for _ in texts])
    core.index_vault(rebuild=True, verbose=False)
    toc = ops.read_note("n.md", mode="toc")["toc"]
    read = ops_edit.slim(ops.read_note(chunk_hash=toc[0]["chunk_hash"]))
    assert read["ok"] and read["etag"].endswith("-partial") is partial, read
