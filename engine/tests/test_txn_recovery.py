"""Crash recovery keeps what changed after the crash (txn_recovery)."""

from __future__ import annotations

import threading

import pytest

from apo_engine import config, note_txn, ops
from apo_engine.atomic_io import note_write_lock


@pytest.fixture
def root(tmp_path, monkeypatch):
    r = tmp_path / "vault"
    r.mkdir()
    monkeypatch.setattr(config, "NOTES_ROOT", r)
    monkeypatch.setattr(config, "INDEX_PATH", tmp_path / "index.db")
    monkeypatch.setattr(config, "COLLECTION", "txn_recovery_test")
    for n in ("a", "b", "c"):
        (r / f"{n}.md").write_text(f"{n} before\n", encoding="utf-8")
    return r


def _text(p):
    return p.read_text(encoding="utf-8")


def _crash(txn: note_txn.NoteTxn, applied: int) -> None:
    """Stage ``txn``, apply its first ops, and stop there: a journal with no process holding its lock."""
    txn._stage()
    txn._journal("applying")
    for op in txn.ops[:applied]:
        txn._apply_one(op)


def _txn(root) -> note_txn.NoteTxn:
    txn = note_txn.NoteTxn()
    txn.write(root / "a.md", "a during\n")
    txn.write(root / "b.md", "b during\n")
    return txn


def test_untouched_files_roll_back(root):
    _crash(_txn(root), applied=1)
    rows = note_txn.recover()
    assert [r["action"] for r in rows] == ["rolled_back"] and "kept" not in rows[0]
    assert (_text(root / "a.md"), _text(root / "b.md")) == ("a before\n", "b before\n")


@pytest.mark.parametrize("edited", ["a.md", "b.md"])  # the applied op's file, the unapplied one's
def test_an_edit_after_the_crash_is_kept(root, edited):
    _crash(_txn(root), applied=1)
    (root / edited).write_text("my later edit\n", encoding="utf-8")
    rows = note_txn.recover()
    assert rows[0]["kept"] == [str(root / edited)]
    assert _text(root / edited) == "my later edit\n"
    other = "b.md" if edited == "a.md" else "a.md"
    assert _text(root / other) == f"{other[0]} before\n"
    # The applied op's old bytes are saved. The unapplied one was edited in place: nothing was replaced.
    saved = list((note_txn.txn_dir() / "kept").glob(f"*-{edited}"))
    assert [_text(p) for p in saved] == (["a before\n"] if edited == "a.md" else [])
    assert not list(root.glob("*apo-txn*")) and note_txn.recover() == []


def test_a_renamed_note_edited_after_the_crash_goes_back_with_its_edit(root):
    txn = note_txn.NoteTxn()
    txn.rename(root / "a.md", root / "moved.md")
    _crash(txn, applied=1)
    (root / "moved.md").write_text("my later edit\n", encoding="utf-8")
    note_txn.recover()
    assert _text(root / "a.md") == "my later edit\n" and not (root / "moved.md").exists()


def test_recovery_waits_for_a_writer_holding_the_note(root):
    _crash(_txn(root), applied=1)
    done = threading.Event()
    t = threading.Thread(target=lambda: (note_txn.recover(), done.set()))
    with note_write_lock(root / "a.md"):
        t.start()
        assert not done.wait(0.3)
        assert _text(root / "a.md") == "a during\n"
    t.join(10)
    assert done.is_set() and _text(root / "a.md") == "a before\n"


def test_the_next_move_says_what_recovery_kept(root):
    _crash(_txn(root), applied=1)
    (root / "a.md").write_text("my later edit\n", encoding="utf-8")
    out = ops.move_note("c.md", "d.md")
    assert out["ok"], out
    assert out["recovered_txns"] == 1 and "a.md changed after it and was kept" in out["warning"]
    assert _text(root / "a.md") == "my later edit\n"
