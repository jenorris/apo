"""Regression tests for the 2026-12 security review of the P0-P3 integration branch.

Each test names the finding it pins (H2, M2, L2, L3, L7; H1, L4-L6 and M1 live
next to the scoped-persona and auth tests, L1 next to the repeat-call tests).
Case-alias tests assert the refusal on the other-case spelling on every
filesystem, so they also run (and mean something) on case-sensitive Linux CI.
"""
from __future__ import annotations

import pytest

from apo_engine import config, ops, ops_edit, ops_guard

SIDE = ("history_version: '0.2'\ndocument: n/a.md\nmilestones:\n- id: m1\n  source: apo\n  version: 1\n"
        "  date: '2026-12-01T10:00:00-05:00'\n  author: real-author\n  reviewer: ''\n  summary: 'status: open'\n"
        "  git_anchor: null\n")
FORGED = SIDE.replace("real-author", "someone-else")
NOTE = "---\ntitle: N\nstatus: open\n---\n\n# N\n\nBody.\n\n## Log\n\n- one\n"


@pytest.fixture
def vault(tmp_path, monkeypatch):
    root = tmp_path / "vault"
    (root / "n").mkdir(parents=True)
    monkeypatch.setattr(config, "NOTES_ROOT", root)
    monkeypatch.setattr(config, "INDEX_PATH", tmp_path / "index.db")
    monkeypatch.setattr(config, "COLLECTION", "sec_review_test")
    monkeypatch.setattr(config, "OKF_CONTRACT", "")
    monkeypatch.setattr(config, "OKF_ENFORCEMENT", "off")
    ops_guard._recent_touches.clear()
    (root / "n/a.md").write_text(NOTE, encoding="utf-8")
    (root / "n/a.history.yaml").write_text(SIDE, encoding="utf-8")
    return root


def _case_insensitive_fs(root) -> bool:
    return (root / "N" / "A.MD").exists()


# ---------------------------------------------------------------- H2: case aliases of protected paths


@pytest.mark.parametrize("alias", ["n/a.history.yaml", "n/a.HISTORY.yaml", "n/a.History.Yaml", "N/A.history.YAML"])
def test_h2_sidecar_case_alias_write_is_refused(vault, alias):
    r = ops_edit.write_note(alias, FORGED, expected_modified=(vault / "n/a.history.yaml").stat().st_mtime)
    assert not r.get("ok") and r.get("error") == "engine_managed", r
    assert "someone-else" not in (vault / "n/a.history.yaml").read_text(encoding="utf-8")


@pytest.mark.parametrize("alias", ["system/contracts/git-contract.yaml", "System/Contracts/git-contract.yaml",
                                   "SYSTEM/contracts/Git-Contract.YAML"])
def test_h2_contract_case_alias_write_is_refused(vault, alias):
    (vault / "system/contracts").mkdir(parents=True)
    (vault / "system/contracts/git-contract.yaml").write_text("sync: off\n", encoding="utf-8")
    r = ops_edit.write_note(alias, "sync: on\n",
                            expected_modified=(vault / "system/contracts/git-contract.yaml").stat().st_mtime)
    assert not r.get("ok") and r.get("error") == "protected_control_plane", r
    assert (vault / "system/contracts/git-contract.yaml").read_text(encoding="utf-8") == "sync: off\n"


def test_h2_case_aliases_share_one_lock_stripe(tmp_path):
    from apo_engine import atomic_io

    assert atomic_io._stripe_for(tmp_path / "n/a.md") == atomic_io._stripe_for(tmp_path / "N/A.MD")


# ---------------------------------------------------------------- L3: one note, two spellings in edit_notes


def _etag(p):
    return ops_edit.slim(ops.read_note(p))["etag"]


@pytest.mark.parametrize("alias", ["./n/a.md", "n/./a.md", "n//a.md", "n/../n/a.md", "N/A.md", "link.md"])
def test_l3_batch_refuses_two_spellings_of_one_note(vault, alias):
    from apo_engine import ops_edit_batch

    (vault / "link.md").symlink_to(vault / "n/a.md")
    if alias == "N/A.md" and not _case_insensitive_fs(vault):
        pytest.skip("case-sensitive filesystem: N/A.md is another file")
    et = _etag("n/a.md")
    out = ops_edit_batch.edit_notes([
        {"path": "n/a.md", "if_match": et, "frontmatter_patch": {"status": "done"}},
        {"path": alias, "if_match": et, "append": "- two", "heading": "Log"},
    ])
    assert not out["ok"] and "duplicate_path" in str(out), out
    assert (vault / "n/a.md").read_text(encoding="utf-8") == NOTE


def test_l3_batch_reports_and_stamps_the_resolved_path(vault):
    from apo_engine import ops_edit_batch

    out = ops_edit_batch.edit_notes([{"path": "./n//a.md", "if_match": _etag("n/a.md"), "append": "- two",
                                      "heading": "Log"}])
    assert out["ok"], out
    assert out["results"][0]["path"] == "n/a.md"
    assert "- two" in (vault / "n/a.md").read_text(encoding="utf-8")
    assert sorted(p.name for p in (vault / "n").iterdir()) == ["a.history.yaml", "a.md"]


# ---------------------------------------------------------------- L2: cause checks run on the resolved file


@pytest.mark.parametrize("target,link", [(".env", "leak.md"), ("n/a.history.yaml", "hist.md"),
                                         ("secret.txt", "plain.md"), (".git/config", "cfg")])
def test_l2_cause_symlink_to_non_note_is_refused(vault, target, link):
    from apo_engine.ext.history import history_stamp

    t = vault / target
    t.parent.mkdir(parents=True, exist_ok=True)
    if not t.exists():
        t.write_text("SECRET=1\n", encoding="utf-8")
    (vault / link).symlink_to(t)
    with pytest.raises(history_stamp.CauseError):
        history_stamp.resolve_cause(vault, link)


def test_l2_cause_sidecar_case_alias_is_refused(vault):
    from apo_engine.ext.history import history_stamp

    with pytest.raises(history_stamp.CauseError, match="sidecar"):
        history_stamp.resolve_cause(vault, "n/a.HISTORY.yaml")


def test_l2_cause_symlink_to_a_note_resolves_to_the_note(vault):
    from apo_engine.ext.history import history_stamp

    (vault / "alias.md").symlink_to(vault / "n/a.md")
    assert history_stamp.resolve_cause(vault, "alias.md") == "n/a.md"
    assert history_stamp.resolve_cause(vault, "[[n/a]]") == "n/a.md"


# ---------------------------------------------------------------- M2 / L7: query-time milestones fill


def _ms_side(doc: str, author: str) -> str:
    return SIDE.replace("n/a.md", doc).replace("real-author", author)


def _milestone_authors(root, deadline=None) -> set[str]:
    import sqlite3

    from apo_engine import sql_read, vaults

    db = sqlite3.connect(":memory:")
    db.execute("CREATE TEMP TABLE milestones (path, vault, id, version, date, author, source, summary, title, "
               "field, old_value, new_value, change, cause)")
    b = vaults.VaultBinding(name="v", root=root, index=root.parent / "index.db", collection="sec_review_test")
    sql_read._SIDECAR_CACHE.clear()
    sql_read._fill_milestones(db, {"v": b}, deadline)
    return {a for (a,) in db.execute("SELECT DISTINCT author FROM temp.milestones")}


def test_m2_milestones_walk_honours_ignore_dot_dirs_and_symlinks(vault, tmp_path):
    (vault / ".indexignore").write_text("drafts/*\n", encoding="utf-8")
    for rel, who in [("drafts/d.history.yaml", "ignored-dir"), (".private/p.history.yaml", "dot-dir"),
                     ("n/.hidden/h.history.yaml", "nested-dot-dir")]:
        (vault / rel).parent.mkdir(parents=True, exist_ok=True)
        (vault / rel).write_text(_ms_side(rel.replace(".history.yaml", ".md"), who), encoding="utf-8")
    outside = tmp_path / "outside.history.yaml"
    outside.write_text(_ms_side("x.md", "outside-vault"), encoding="utf-8")
    (vault / "n/out.history.yaml").symlink_to(outside)
    (vault / "n/twin.history.yaml").symlink_to(vault / "n/a.history.yaml")
    assert _milestone_authors(vault) == {"real-author"}


def test_l7_milestones_fill_stops_at_the_deadline(vault):
    from apo_engine import sql_read

    with pytest.raises(sql_read._FillTimeout):
        _milestone_authors(vault, deadline=0.0)
