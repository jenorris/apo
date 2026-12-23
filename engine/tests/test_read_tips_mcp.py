"""MCP reads carry hints[] (D25); the history hint's suggested_op is a query that runs as written."""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import io
import json
import re
import sys
from pathlib import Path

import pytest

_ENGINE = Path(__file__).resolve().parents[1]
_SIDECAR = (
    'history_version: "0.2"\ndocument: {doc}\nmilestones:\n'
    '- {{id: apo-1, source: apo, version: 1, date: "2026-11-01T10:00:00+00:00", author: t, '
    'summary: "status: new → open"}}\n'
)


def _living(root: Path, rel: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("---\ntitle: A\nstatus: open\n---\n# A\n\ntext\n", encoding="utf-8")
    p.with_suffix(".history.yaml").write_text(_SIDECAR.format(doc=json.dumps(rel)), encoding="utf-8")


@pytest.fixture
def call(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(_ENGINE / "benchmarks" / "sql_bakeoff"))
    import harness

    from apo_engine import core, embeddings, indexing, vaults

    main, other = tmp_path / "main", tmp_path / "other"
    _living(main, "notes/o'a.md")
    _living(other, "n/b.md")
    (main / "notes/plain.md").write_text("# P\n", encoding="utf-8")
    (main / "notes/big.md").write_text(
        "# B\n\n" + "".join(f"## s{i}\n\n" + "word " * 120 + "\n\n" for i in range(80)), encoding="utf-8")
    cfg = tmp_path / "vaults.json"
    cfg.write_text(json.dumps({"default": "main", "vaults": {
        n: {"root": str(r), "index": str(tmp_path / f"{n}.db")} for n, r in (("main", main), ("other", other))}}),
        encoding="utf-8")
    monkeypatch.setenv("APO_VAULTS", str(cfg))
    monkeypatch.setenv("APO_EMBED_BACKEND", "none")
    monkeypatch.delenv("APO_SURFACE", raising=False)
    monkeypatch.setattr(embeddings, "embed", embeddings.embed)
    monkeypatch.setattr(embeddings, "query_embed", embeddings.query_embed)
    harness._fake(embeddings)
    for b in vaults.load_bindings(force=True)[1].values():
        with vaults.bind(b), contextlib.redirect_stdout(io.StringIO()):
            indexing.index_vault(verbose=False)
    spec = importlib.util.spec_from_file_location("apo_mcp_read_tips", _ENGINE / "src/apo_engine/mcp/server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    yield lambda tool, args: asyncio.run(mod.mcp.call_tool(tool, args)).structured_content
    core.writer_close()
    core.reader_close()
    vaults.invalidate_bindings_cache()
    sys.modules.pop("harness", None)


@pytest.mark.parametrize("args", [
    {"path": "notes/o'a.md"}, {"path": "other:n/b.md"}, {"path": "n/b.md", "vault": "other"},
])
def test_history_tip_is_a_query_that_runs(call, args):
    reply = call("read_note", args)
    assert "tip" not in reply
    hint = next(h for h in reply["hints"] if h["code"] == "history.recorded")
    assert hint["why"].startswith("1 past change(s)") and hint["source"] == "history"
    op = hint["suggested_op"]
    assert op["tool"] == "query"
    query = {k: v for k, v in op.items() if k != "tool"}
    out = call("query", query)
    assert out["ok"], out
    assert [r[1:] for r in out["rows"]] == [["status", "new", "open"]]


def test_a_shortened_read_says_how_to_get_the_rest(call):
    out = call("read_note", {"path": "notes/big.md"})
    assert out["preview_truncated"] and any("force=true" in h["why"] for h in out["hints"])


def test_a_plain_read_has_no_tip_and_no_hashes(call):
    out = call("read_note", {"path": "notes/plain.md"})
    assert not {"tip", "hints", "body_hash", "content_hash", "modified"} & set(out)
