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
                             edits=[{"old": "- one", "new": "- uno"}], append="more prose", heading="Log")
    assert out["ok"], out
    t = _text(vault, "vex.md")
    assert "- uno" in t and t.rstrip().endswith("more prose") and "harbour" in t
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


def test_append_list_item_joins_list_in_date_order(vault):
    (vault / "log.md").write_text("---\ntitle: L\n---\n\n# L\n\n## Log\n\n- 2026-12-01 one\n- 2026-12-03 three\n\nafter\n",
                                  encoding="utf-8")
    out = ops_edit.edit_note("log.md", if_match=_etag("log.md"), append="- 2026-12-02 two", heading="Log")
    assert out["ok"], out
    assert "- 2026-12-01 one\n- 2026-12-02 two\n- 2026-12-03 three" in _text(vault, "log.md")
    assert "detail" in out


def test_edits_all_and_heading_scope_and_start_position(vault):
    (vault / "s.md").write_text("---\ntitle: S\n---\n\n# S\n\nx x\n\n## A\n\nx here\n\n## B\n\nx there\n", encoding="utf-8")
    out = ops_edit.edit_note("s.md", if_match=_etag("s.md"), edits=[{"old": "x", "new": "y"}], heading="B")
    assert out["ok"], out
    t = _text(vault, "s.md")
    assert "y there" in t and "x here" in t and "x x" in t
    out = ops_edit.edit_note("s.md", if_match=_etag("s.md"), edits=[{"old": "x", "new": "z", "all": True}])
    assert out["ok"], out
    assert "z z" in _text(vault, "s.md") and "z here" in _text(vault, "s.md")
    out = ops_edit.edit_note("s.md", if_match=_etag("s.md"), append="first!", heading="A", position="start")
    assert out["ok"], out
    assert "## A\n\nfirst!\n\nz here" in _text(vault, "s.md")


def test_after_inserts_and_renumbers(vault):
    (vault / "steps.md").write_text("---\ntitle: S\n---\n\n## Steps\n\n1. Load\n2. Set\n3. Render\n", encoding="utf-8")
    out = ops_edit.edit_note("steps.md", if_match=_etag("steps.md"), edits=[{"after": "2. Set", "new": "3. Upscale"}])
    assert out["ok"], out
    assert "1. Load\n2. Set\n3. Upscale\n4. Render" in _text(vault, "steps.md")


# ---------------------------------------------------------------- title change warning (P2.3)

def _owl(vault):
    (vault / "people").mkdir(exist_ok=True)
    (vault / "people/agent-7.md").write_text("---\ntitle: Night Owl\n---\n\n# Night Owl\n", encoding="utf-8")
    for i in range(3):
        (vault / f"ref{i}.md").write_text(f"# R{i}\n\nSee [[Night Owl]].\n", encoding="utf-8")
    (vault / "by-stem.md").write_text("# S\n\n[[agent-7]] and [[people/agent-7]]\n", encoding="utf-8")


def test_retitle_warns_about_links_by_the_old_title(vault):
    _owl(vault)
    out = ops_edit.edit_note("people/agent-7.md", if_match=_etag("people/agent-7.md"),
                             frontmatter_patch={"title": "Day Hawk"})
    assert out["ok"], out
    assert "3 link(s)" in out["warning"] and "'Night Owl'" in out["warning"]
    assert "move_note" in out["tip"]


def test_retitle_when_the_stem_still_matches_has_no_warning(vault):
    (vault / "ref.md").write_text("# R\n\n[[Vex]] and [[vex]]\n", encoding="utf-8")
    out = ops_edit.edit_note("vex.md", if_match=_etag("vex.md"), frontmatter_patch={"title": "Vex the Spy"})
    assert out["ok"], out
    assert "title changed" not in out.get("warning", "") and "tip" not in out


def test_write_note_overwrite_retitle_warns(vault):
    _owl(vault)
    out = ops_edit.write_note("people/agent-7.md", "# Hawk\n", frontmatter={"title": "Day Hawk"},
                              expected_modified=float(_etag("people/agent-7.md")))
    assert out["ok"], out
    assert "3 link(s)" in out["warning"]


def test_frontmatter_edit_without_retitle_has_no_warning(vault):
    _owl(vault)
    out = ops_edit.edit_note("people/agent-7.md", if_match=_etag("people/agent-7.md"),
                             frontmatter_patch={"status": "active"})
    assert out["ok"], out
    assert "title changed" not in out.get("warning", "")
