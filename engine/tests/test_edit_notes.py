"""P2.5: edit_notes — many edit_note changes, all or nothing, in one NoteTxn."""

from __future__ import annotations

from unittest import mock

import pytest

from apo_engine import config, note_txn, ops, ops_edit, ops_edit_batch, ops_guard

_NOTE = "---\ntitle: N{i}\nstatus: open\n---\n\n# N{i}\n\nBody {i}.\n\n## Log\n\n- one\n"


@pytest.fixture
def vault(tmp_path, monkeypatch):
    root = tmp_path / "vault"
    (root / "n").mkdir(parents=True)
    monkeypatch.setattr(config, "NOTES_ROOT", root)
    monkeypatch.setattr(config, "INDEX_PATH", tmp_path / "index.db")
    monkeypatch.setattr(config, "COLLECTION", "edit_notes_test")
    monkeypatch.setattr(config, "OKF_CONTRACT", "")
    monkeypatch.setattr(config, "OKF_ENFORCEMENT", "off")
    ops_guard._recent_touches.clear()
    for i in range(40):
        (root / f"n/{i:02d}.md").write_text(_NOTE.format(i=i), encoding="utf-8")
    return root


def _etag(path: str) -> str:
    return ops_edit.slim(ops.read_note(path))["etag"]


def _snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _items(n: int) -> list[dict]:
    return [
        {"path": f"n/{i:02d}.md", "if_match": _etag(f"n/{i:02d}.md"),
         "frontmatter_patch": {"status": "done"}, "edits": [{"old": "- one", "new": f"- uno {i}"}],
         "append": "- two", "heading": "Log"}
        for i in range(n)
    ]


def _no_txn_left(root):
    assert [p.name for p in root.rglob("*") if ".apo-txn-" in p.name] == []
    d = note_txn.txn_dir()
    assert (list(d.glob("*.json")) if d.exists() else []) == []


def test_thirty_items_commit_together(vault):
    out = ops_edit_batch.edit_notes(_items(30))
    assert out["ok"], out
    assert out["written"] == 30 and len(out["results"]) == 30
    for i, row in enumerate(out["results"]):
        t = (vault / f"n/{i:02d}.md").read_text(encoding="utf-8")
        assert "status: done" in t and f"- uno {i}\n- two" in t
        assert row["etag"] == _etag(row["path"])
    assert "status: open" in (vault / "n/35.md").read_text(encoding="utf-8")
    _no_txn_left(vault)


def test_one_stale_etag_writes_nothing(vault):
    items = _items(30)
    items[15]["if_match"] = repr(float(items[15]["if_match"]) - 10)
    before = _snapshot(vault)
    out = ops_edit_batch.edit_notes(items)
    assert not out["ok"] and out["error"] == "batch_failed"
    assert [(f["index"], f["path"], f["error"]) for f in out["failed"]] == [(15, "n/15.md", "stale_write")]
    assert _snapshot(vault) == before


def test_an_item_that_cannot_apply_writes_nothing(vault):
    items = _items(5)
    items[3]["edits"] = [{"old": "no such text", "new": "x"}]
    before = _snapshot(vault)
    out = ops_edit_batch.edit_notes(items)
    assert not out["ok"]
    assert out["failed"][0]["index"] == 3 and out["failed"][0]["error"] == "edit_not_found"
    assert _snapshot(vault) == before


def test_shape_errors_are_listed_before_any_lock(vault):
    items = _items(3)
    items.append({"path": "n/00.md", "if_match": items[0]["if_match"], "append": "x"})  # duplicate path
    items.append({"path": "n/05.md", "append": "x"})  # no if_match
    items.append({"path": "n/06.md", "if_match": _etag("n/06.md"), "bogus": 1})
    out = ops_edit_batch.edit_notes(items)
    assert [(f["index"], f["error"]) for f in out["failed"]] == [
        (3, "duplicate_path"), (4, "precondition_required"), (5, "bad_request")]
    assert ops_edit_batch.edit_notes([])["error"] == "bad_request"
    too_many = [{"path": "n/00.md", "if_match": "1", "append": "x"}] * (ops_edit_batch.MAX_ITEMS + 1)
    assert "max" in ops_edit_batch.edit_notes(too_many)["message"]


def test_a_failure_while_applying_rolls_every_note_back(vault):
    before = _snapshot(vault)
    real = note_txn.NoteTxn._apply_one
    calls = {"n": 0}

    def flaky(self_, op):
        calls["n"] += 1
        if calls["n"] == 12:
            raise PermissionError(13, "Permission denied")
        return real(self_, op)

    with mock.patch.object(note_txn.NoteTxn, "_apply_one", flaky):
        out = ops_edit_batch.edit_notes(_items(20))
    assert not out["ok"] and out["error"] == "io_error"
    assert _snapshot(vault) == before
    _no_txn_left(vault)


def test_crash_mid_commit_is_rolled_back_by_recovery(vault):
    before = _snapshot(vault)
    real = note_txn.NoteTxn._apply_one
    calls = {"n": 0}

    def flaky(self_, op):
        calls["n"] += 1
        if calls["n"] == 8:
            raise OSError(5, "Input/output error")
        return real(self_, op)

    def no_rollback(self_):  # the process "dies" before it can undo anything
        raise OSError(5, "Input/output error")

    with mock.patch.object(note_txn.NoteTxn, "_apply_one", flaky), \
            mock.patch.object(note_txn.NoteTxn, "_rollback", no_rollback):
        out = ops_edit_batch.edit_notes(_items(10))
    assert not out["ok"] and out["error"] == "txn_incomplete"
    assert _snapshot(vault) != before  # seven notes changed, journal kept
    rows = note_txn.recover()
    assert [r["action"] for r in rows] == ["rolled_back"]
    assert _snapshot(vault) == before
    _no_txn_left(vault)


def test_unchanged_item_is_a_noop_and_keeps_its_etag(vault):
    tag = _etag("n/01.md")
    out = ops_edit_batch.edit_notes([
        {"path": "n/01.md", "if_match": tag, "frontmatter_patch": {"status": "open"}},
        {"path": "n/02.md", "if_match": _etag("n/02.md"), "append": "more"},
    ])
    assert out["ok"], out
    assert out["written"] == 1
    assert out["results"][0] == {"path": "n/01.md", "etag": tag, "noop": True}


@pytest.mark.parametrize("change", [
    {"frontmatter_patch": {"status": "done", "tags": ["a"]}},
    {"edits": [{"old": "Body 7.", "new": "Body seven."}], "append": "Tail prose."},
    {"append": "- zero", "heading": "Log", "position": "start"},
    {"append": "More log.", "heading": "Log"},
    {"edits": [{"after": "- one", "new": "- one and a half"}]},
])
def test_same_bytes_as_edit_note(vault, change):
    for name in ("a", "b"):
        (vault / f"{name}.md").write_text(_NOTE.format(i=7), encoding="utf-8")
    one = ops_edit.edit_note("a.md", if_match=_etag("a.md"), **change)
    assert one["ok"], one
    out = ops_edit_batch.edit_notes([{"path": "b.md", "if_match": _etag("b.md"), **change}])
    assert out["ok"], out
    assert (vault / "b.md").read_text(encoding="utf-8") == (vault / "a.md").read_text(encoding="utf-8")
