"""1.0 write front door: edit_note / edit_table (ops_edit) and the set_field type fix."""

from __future__ import annotations

import pytest

from apo_engine import config, ops, ops_edit, ops_guard

_NOTE = (
    "---\ntitle: Vex\nstatus: dead\nlevel: 5\nratio: 0.5\nactive: true\ntags:\n- spy\nmeta:\n  a: 1\n  b: 2\n---\n\n"
    "# Vex\n\nVex was found in the harbour.\n\n## Log\n\n- one\n"
)
_TABLE = (
    "---\ntitle: Loot\n---\n\n# Loot\n\n| Item | Owner | Qty |\n|---|---|---|\n"
    "| Rope | Sefa | 1 |\n| Dagger | Vex | 2 |\n| Potion | Aria | 4 |\n"
)


@pytest.fixture
def vault(tmp_path, monkeypatch):
    root = tmp_path / "vault"
    root.mkdir()
    monkeypatch.setattr(config, "NOTES_ROOT", root)
    monkeypatch.setattr(config, "INDEX_PATH", tmp_path / "index.db")
    monkeypatch.setattr(config, "COLLECTION", "edit_tools_test")
    monkeypatch.setattr(config, "OKF_CONTRACT", "")
    monkeypatch.setattr(config, "OKF_ENFORCEMENT", "off")
    ops_guard._recent_touches.clear()
    (root / "vex.md").write_text(_NOTE, encoding="utf-8")
    (root / "loot.md").write_text(_TABLE, encoding="utf-8")
    return root


def _etag(path: str) -> str:
    return ops_edit.slim(ops.read_note(path))["etag"]


def _text(root, name):
    return (root / name).read_text(encoding="utf-8")


def test_read_reply_is_slim_with_etag(vault):
    r = ops_edit.slim(ops.read_note("vex.md"))
    assert r["etag"] and "modified" not in r
    for k in ("frontmatter_hash", "body_hash", "content_hash"):
        assert k not in r


def test_merge_patch_sets_deletes_nests_and_keeps_types(vault):
    out = ops_edit.edit_note("vex.md", if_match=_etag("vex.md"),
                             frontmatter_patch={"level": 6, "tags": None, "meta": {"b": None, "c": 3},
                                                "status": "alive"})
    assert out["ok"], out
    t = _text(vault, "vex.md")
    assert "level: 6\n" in t and "tags:" not in t and "status: alive" in t
    assert "  a: 1" in t and "  c: 3" in t and "  b: 2" not in t


@pytest.mark.parametrize("field, sent, expect", [
    ("level", "6", "level: 6\n"),
    ("ratio", "0.75", "ratio: 0.75\n"),
    ("active", "false", "active: false\n"),
    ("status", "7", "status: '7'\n"),  # a string field stays a string
])
def test_set_field_keeps_existing_scalar_type(vault, field, sent, expect):
    out = ops.patch_note("vex.md", [{"op": "set_field", "field": field, "value": sent}])
    assert out["ok"], out
    assert expect in _text(vault, "vex.md")


def test_edits_and_append_in_one_call(vault):
    out = ops_edit.edit_note("vex.md", if_match=_etag("vex.md"),
                             edits=[{"old": "harbour", "new": "harbor"}], append="- two", heading="Log")
    assert out["ok"], out
    t = _text(vault, "vex.md")
    assert "found in the harbor." in t and t.rstrip().endswith("- two")
    assert out["etag"] == _etag("vex.md")


def test_edit_old_must_match_exactly_once(vault):
    bad = ops_edit.edit_note("vex.md", if_match=_etag("vex.md"), edits=[{"old": "Vex", "new": "X"}])
    assert bad["error"] == "edit_not_unique"
    gone = ops_edit.edit_note("vex.md", if_match=_etag("vex.md"), edits=[{"old": "nope", "new": "X"}])
    assert gone["error"] == "edit_not_found"
    assert _text(vault, "vex.md") == _NOTE


def test_if_match_required_and_stale_refused(vault):
    assert ops_edit.edit_note("vex.md", frontmatter_patch={"level": 1})["error"] == "precondition_required"
    assert ops_edit.edit_note("vex.md", if_match="nope", frontmatter_patch={"level": 1})["error"] == "bad_etag"
    old = _etag("vex.md")
    assert ops_edit.edit_note("vex.md", if_match=old, frontmatter_patch={"level": 1})["ok"]
    stale = ops_edit.edit_note("vex.md", if_match=old, frontmatter_patch={"level": 2})
    assert stale["ok"] is False and stale["error"] == "stale_write"


@pytest.mark.parametrize("sql, rows", [
    ("UPDATE t SET Qty='3' WHERE Item='Rope'", ["| Rope | Sefa | 3 |", "| Dagger | Vex | 2 |"]),
    ("UPDATE t SET Owner='Sefa', Qty=2 WHERE Item='Potion'", ["| Potion | Sefa | 2 |"]),
    ("UPDATE t SET Qty=Qty+1 WHERE Owner LIKE 's%'", ["| Rope | Sefa | 2 |"]),
    ("INSERT INTO t VALUES ('Lantern','Aria',1)", ["| Lantern | Aria | 1 |"]),
    ("INSERT INTO t (Item, Qty) VALUES ('Map', 1)", ["| Map |  | 1 |"]),
    ("DELETE FROM t WHERE Item='Dagger'", ["| Rope | Sefa | 1 |", "| Potion | Aria | 4 |"]),
])
def test_edit_table_sql(vault, sql, rows):
    out = ops_edit.edit_table("loot.md", sql, if_match=_etag("loot.md"))
    assert out["ok"], out
    t = _text(vault, "loot.md")
    for r in rows:
        assert r in t, t
    if sql.startswith("DELETE"):
        assert "Dagger" not in t


@pytest.mark.parametrize("sql, err", [
    ("SELECT * FROM t", "bad_sql"),
    ("DROP TABLE t", "bad_sql"),
    ("UPDATE t SET Qty=1; DELETE FROM t", "bad_sql"),
    ("UPDATE t SET Nope=1", "bad_sql"),
    ("INSERT INTO t SELECT * FROM sqlite_master", "not_allowed"),
])
def test_edit_table_refuses(vault, sql, err):
    out = ops_edit.edit_table("loot.md", sql, if_match=_etag("loot.md"))
    assert out["ok"] is False and out["error"] == err, out
    assert _text(vault, "loot.md") == _TABLE


def test_edit_table_no_change_keeps_etag_and_file(vault):
    e = _etag("loot.md")
    out = ops_edit.edit_table("loot.md", "UPDATE t SET Qty='9' WHERE Item='Nope'", if_match=e)
    assert out == {"ok": True, "path": "loot.md", "rows_changed": 0, "etag": e, "columns": ["Item", "Owner", "Qty"]}
    assert _text(vault, "loot.md") == _TABLE
