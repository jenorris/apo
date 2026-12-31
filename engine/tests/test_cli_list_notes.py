"""`apo ls` against the real `query`: its SQL runs, and long fields come back whole."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
from pathlib import Path

import pytest

_ENGINE = Path(__file__).resolve().parents[1]
LONG = "é\"\\ 'x' 日本🙂 " * 900  # over 13,000 characters, with JSON escapes and non-ASCII text


def _note(root: Path, rel: str, **fm) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    head = "".join(f"{k}: {json.dumps(v, ensure_ascii=False)}\n" for k, v in fm.items())
    p.write_text(f"---\n{head}---\n# {p.stem}\n", encoding="utf-8")


@pytest.fixture
def cli(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(_ENGINE / "benchmarks" / "sql_bakeoff"))
    import harness

    from apo_engine import core, embeddings, indexing, sql_read, vaults

    vault = tmp_path / "v"
    _note(vault, "loras/a.md", title="A", activation="<lora:a:1.0>", description=LONG, tags=["x", "y"])
    _note(vault, "loras/b.md", title="B", activation="<lora:b:0.7>", weight=0.7)
    _note(vault, "loras/sub/c.md", title="C", tags=[f"tag {i:04d}" for i in range(700)])
    _note(vault, "loras/edge.md", title="E", description="z" * 1980)  # near the cut once it is JSON
    _note(vault, "other/d.md", title="D", activation="no")
    cfg = tmp_path / "vaults.json"
    cfg.write_text(json.dumps({"default": "v", "vaults": {"v": {"root": str(vault), "index": str(tmp_path / "v.db")}}}),
                   encoding="utf-8")
    monkeypatch.setenv("APO_VAULTS", str(cfg))
    monkeypatch.setenv("APO_EMBED_BACKEND", "none")
    monkeypatch.setattr(embeddings, "embed", harness.fake_embed)
    monkeypatch.setattr(embeddings, "query_embed", lambda q: harness.fake_embed([q])[0])
    for b in vaults.load_bindings(force=True)[1].values():
        with vaults.bind(b), contextlib.redirect_stdout(io.StringIO()):
            indexing.index_vault(verbose=False)
    spec = importlib.util.spec_from_file_location("apo_cli_list_notes", _ENGINE.parent / "cli" / "apo.py")
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, mod)  # its dataclasses look the module up
    spec.loader.exec_module(mod)

    def call(tool, args):
        assert tool == "query"
        out = sql_read.query(args["sql"], vaults=args["vaults"], limit=args["limit"])
        assert out["ok"], out
        assert "cells_cut" not in out
        return out

    monkeypatch.setattr(mod, "apo_call", call)
    yield mod.Ops(mod.Scope("v", ["."]))
    core.writer_close()
    core.reader_close()
    vaults.invalidate_bindings_cache()


def test_lists_a_folder_with_and_without_fields(cli):
    assert "4 note(s) in loras/." in cli.list_notes("loras")
    out = cli.list_notes("loras", fields=["activation", "weight"])
    assert "- a.md: <lora:a:1.0>\n" in out  # one value: no field name
    assert "- b.md · activation: <lora:b:0.7> · weight: 0.7" in out
    assert "d.md" not in out


def test_long_values_come_back_whole(cli):
    out = cli.list_notes("loras", fields=["description", "tags", "activation"])
    assert f"- a.md · description: {LONG} · tags: x, y · activation: <lora:a:1.0>" in out
    assert "- c.md: " + ", ".join(f"tag {i:04d}" for i in range(700)) in out
    assert "z" * 1980 in out


def test_the_filter_sees_the_end_of_a_long_value(cli):
    out = cli.list_notes("loras", "0699", ["tags"])
    assert "1 note(s)" in out and "c.md" in out


def test_pieces_split_across_pages_are_joined(cli, monkeypatch):
    orig = cli.list_notes.__globals__["apo_call"]
    pages = []

    def small_pages(tool, args):
        out = orig(tool, {**args, "sql": args["sql"].replace("LIMIT 1000 ", "LIMIT 3 ")})
        pages.append(len(out["rows"]))
        # the CLI pages while the engine says there is more
        return {**out, "truncated": "more"} if len(out["rows"]) == 3 else out

    monkeypatch.setitem(cli.list_notes.__globals__, "apo_call", small_pages)
    out = cli.list_notes("loras", fields=["description"])
    assert len(pages) > 2 and "4 note(s)" in out and LONG in out


def test_any_frontmatter_key_can_be_listed(cli, tmp_path):
    from apo_engine import indexing, vaults

    keys = ["Due Date", "fällig", "it's; fts", 'a"b', "c\\d", "n.m"]
    p = tmp_path / "v/odd/k.md"
    p.parent.mkdir()
    head = "".join(f"{json.dumps(k, ensure_ascii=False)}: value{i}\n" for i, k in enumerate(keys))
    p.write_text(f"---\n{head}---\n# k\n", encoding="utf-8")
    for b in vaults.load_bindings()[1].values():
        with vaults.bind(b), contextlib.redirect_stdout(io.StringIO()):
            indexing.index_vault(verbose=False)
    out = cli.list_notes("odd", fields=keys)
    for i, k in enumerate(keys):
        assert f"{k}: value{i}" in out


def test_every_value_type_comes_back(cli, tmp_path):
    from apo_engine import indexing, vaults

    fields = {"t": True, "f": False, "n": 3, "x": 1.5, "s": "12", "l": [1, "ü"], "m": {"a": [True]},
              "pi": 3.141592653589793, "big": 12345678901234567890}
    _note(tmp_path / "v", "odd/t.md", **fields, none=None)
    for b in vaults.load_bindings()[1].values():
        with vaults.bind(b), contextlib.redirect_stdout(io.StringIO()):
            indexing.index_vault(verbose=False)
    out = cli.list_notes("odd", fields=[*fields, "none", "absent"])
    assert "t: True · f: False · n: 3 · x: 1.5 · s: 12 · l: 1, ü · m: {'a': [True]}" in out
    assert "pi: 3.141592653589793 · big: 12345678901234567890" in out  # digit for digit
    assert "none" not in out and "absent" not in out
