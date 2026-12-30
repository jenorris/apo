"""query, schema and suggestions with unindexed or many vaults; index-lag and cut-history warnings."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
from datetime import datetime, timezone

import pytest

from apo_engine import refusal_hints, sql_read, vaults

from test_sql_read_surface import _built, _note  # noqa: F401 - fixture


@pytest.fixture
def reg(_built, tmp_path, monkeypatch):  # noqa: F811
    """``use({name: indexed})`` registers copies of one small indexed vault."""
    cfg = json.loads(_built[0].read_text(encoding="utf-8"))["vaults"]["v"]

    def use(spec: dict[str, bool]):
        out = {}
        for name, indexed in spec.items():
            root, idx = tmp_path / name, tmp_path / f"{name}.db"
            shutil.copytree(cfg["root"], root, copy_function=shutil.copy2)
            if indexed:
                src, dst = sqlite3.connect(cfg["index"]), sqlite3.connect(idx)
                src.backup(dst)  # a plain copy would miss what is still in the -wal file
                src.close()
                dst.close()
            out[name] = {"root": str(root), "index": str(idx)}
        path = tmp_path / "vaults.json"
        path.write_text(json.dumps({"default": next(iter(spec)), "vaults": out}), encoding="utf-8")
        monkeypatch.setenv("APO_VAULTS", str(path))
        vaults.invalidate_bindings_cache()
        return tmp_path

    yield use
    vaults.invalidate_bindings_cache()


SQL = "SELECT DISTINCT vault FROM notes ORDER BY 1"


def test_a_vault_without_an_index_is_skipped_and_named(reg):
    reg({"a": True, "new": False})
    r = sql_read.query(SQL)
    assert r["ok"], r
    assert r["rows"] == [["a"]] and r["vaults"] == ["a"]
    assert "no index yet" in r["warning"] and "new" in r["warning"]
    # A scoped token's vault list is filled in by the middleware: the same as not choosing.
    assert sql_read.query(SQL, vaults=["a", "new"])["ok"]
    assert "status" in sql_read.schema()["frontmatter_columns"]


def test_an_empty_database_file_is_not_an_index(reg):
    root = reg({"a": True, "new": False})
    (root / "new.db").write_bytes(b"")
    assert sql_read.query(SQL)["rows"] == [["a"]]


def test_an_unindexed_vault_asked_for_by_name_is_an_error(reg):
    reg({"a": True, "new": False})
    assert sql_read.query(SQL, vaults=["new"])["error"] == "no_index"


def test_no_vault_indexed_is_an_error(reg):
    reg({"new": False})
    assert sql_read.query(SQL)["error"] == "no_index"


def test_more_vaults_than_one_query_can_attach(reg):
    names = [f"v{i:02d}" for i in range(12)]
    reg(dict.fromkeys(names, True))
    r = sql_read.query(SQL)
    assert r["ok"] is False and r["error"] == "too_many_vaults" and "vaults=" in r["message"]
    assert sql_read.query(SQL, vaults=names[:10])["rows"] == [[n] for n in names[:10]]
    s = sql_read.schema()
    assert s["ok"] and "status" in s["frontmatter_columns"] and s["vaults"] == names
    (vaults.load_bindings()[1]["v11"].resolved().root / "people/Ann.md").unlink()
    hint = refusal_hints.missing_note("nowhere/Ann.md", "v11")
    assert hint["suggestions"] and hint["suggestions"][0] == "people/Ann.md"  # v11's own index comes first


def _touch(root, rels):
    for rel in rels:
        st = (root / rel).stat()
        os.utime(root / rel, (st.st_atime, st.st_mtime + 100))


def test_the_lag_warning_checks_every_lagging_note(reg):
    root = reg({"a": True}) / "a"
    rels = sorted(p.relative_to(root).as_posix() for p in root.rglob("*.md"))
    assert len(rels) > 6
    _touch(root, rels)
    r = sql_read.query("SELECT path FROM notes")
    for rel in rels:
        assert rel in r["warning"]
    fresh = "places/A.md"
    os.utime(root / fresh, (1, 1))  # older than the index: current
    r = sql_read.query(f"SELECT path FROM notes WHERE path='{fresh}'")
    assert r["rows"] == [[fresh]] and "not in these rows" in r["warning"]  # over 5 behind: not compared
    r = sql_read.query("SELECT count(*) FROM notes")
    assert f"and {len(rels) - 1 - 5} more" in r["warning"]


@pytest.mark.extensions("history")
def test_changes_a_capped_summary_leaves_out_stay_queryable(reg):
    from apo_engine.ext.history import history_sidecar as hs

    root = reg({"a": True}) / "a"
    at = datetime(2026, 11, 5, 12, tzinfo=timezone.utc)
    parts = [f"field_{i:02d}: {'old' * 5} {i} {hs.ARROW} {'new' * 5} {i}" for i in range(12)]
    doc, _ = hs.stamp(hs.empty("places/A.md"), author="t", parts=parts, now=at)
    doc, how = hs.stamp(doc, author="t", parts=[f"field_11: {'new' * 5} 11 {hs.ARROW} final"], now=at)
    assert how == "coalesced"
    m = doc["milestones"][0]
    assert len(m["summary"]) <= hs.SUMMARY_MAX and m["summary"].endswith("more)") and m["summary_more"]
    text = hs.dump(doc)
    assert hs.load(text, document="places/A.md")["milestones"] == doc["milestones"]
    assert hs.check_sidecar(text, rel="places/A.history.yaml", vault_root=root) == []
    (root / "places/A.history.yaml").write_text(text, encoding="utf-8")

    r = sql_read.query("SELECT field, old_value, new_value FROM milestones WHERE path='places/A.md' ORDER BY field")
    assert [x[0] for x in r["rows"]] == [f"field_{i:02d}" for i in range(12)]
    assert r["rows"][11] == ["field_11", "old" * 5 + " 11", "final"]  # folded across the cut
    assert not any("more)" in x[2] for x in r["rows"])
    assert "incomplete" not in r.get("warning", "")
    r = sql_read.query("SELECT value FROM fields_at WHERE as_of='2026-11-01' AND path='places/A.md' AND field='field_11'")
    assert r["rows"] == [["old" * 5 + " 11"]]


@pytest.mark.extensions("history")
def test_history_cut_by_an_older_engine_is_reported(reg):
    root = reg({"a": True}) / "a"
    (root / "places/A.history.yaml").write_text(
        'history_version: "0.2"\ndocument: "places/A.md"\nmilestones:\n  - id: "x"\n    source: "apo"\n    version: 1\n'
        '    date: "2026-11-05T12:00:00+00:00"\n    author: "t"\n    summary: "status: a → b (+3 more)"\n', encoding="utf-8")
    r = sql_read.query("SELECT path, new_value FROM milestones WHERE path='places/A.md'")
    assert r["rows"] == [["places/A.md", "b"]]
    assert "history is incomplete for places/A.md" in r["warning"]
    r = sql_read.query("SELECT path FROM milestones WHERE path='people/Ann.md'")
    assert "warning" not in r
