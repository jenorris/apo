"""Bounded note-lock waits, the all-notes lock, locked bulk rewrites, and git-sync gating."""

from __future__ import annotations

import errno
import os
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from apo_engine import atomic_io, note_txn
from apo_engine.ext.git import git_sync
from apo_engine.atomic_io import NoteLockTimeout, all_notes_lock, note_write_lock, rewrite_note_locked

from test_git_sync import _VaultRepoCase, _git


class _Holder:
    """Hold note locks in another thread (a different flock descriptor) until released."""

    def __init__(self, *paths: Path, everything: bool = False):
        self.paths, self.everything = paths, everything
        self.ready, self.release = threading.Event(), threading.Event()
        self.t = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        ctx = all_notes_lock() if self.everything else note_write_lock(*self.paths)
        with ctx:
            self.ready.set()
            self.release.wait(10)

    def __enter__(self):
        self.t.start()
        self.ready.wait(5)
        return self

    def __exit__(self, *exc):
        self.release.set()
        self.t.join(5)


class LockWaitTest(unittest.TestCase):
    def setUp(self):
        import tempfile

        self.dir = Path(tempfile.mkdtemp(prefix="apo-lockwait-"))
        self.note = (self.dir / "n.md").resolve()
        self.note.write_text("old\n", encoding="utf-8")

    def test_timeout_raises_and_releases_everything(self):
        other = (self.dir / "other.md").resolve()
        with _Holder(self.note):
            t0 = time.monotonic()
            with self.assertRaises(NoteLockTimeout):
                with note_write_lock(other, self.note, timeout=0.2):
                    pass
            self.assertLess(time.monotonic() - t0, 2.0)
        # Nothing stays held by the timed-out attempt.
        with note_write_lock(other, self.note, timeout=0.5):
            pass

    def test_wait_succeeds_when_the_holder_finishes(self):
        h = _Holder(self.note).__enter__()
        threading.Timer(0.15, h.release.set).start()
        with note_write_lock(self.note, timeout=5):
            pass
        h.__exit__(None, None, None)

    def test_all_notes_lock_leaves_room_under_a_low_fd_limit(self):
        real, opened = os.open, []

        def counting(*a, **k):
            opened.append(real(*a, **k))
            return opened[-1]

        with mock.patch.object(atomic_io.os, "open", counting):
            with all_notes_lock(timeout=1):
                pass
        self.assertLessEqual(len(opened), 64)  # launchd's default limit is 256 files per process

    def test_running_out_of_files_is_a_lock_failure_and_leaks_nothing(self):
        real, opened = os.open, []

        def limited(*a, **k):
            if len(opened) >= 10:
                raise OSError(errno.EMFILE, "Too many open files")
            opened.append(real(*a, **k))
            return opened[-1]

        with mock.patch.object(atomic_io.os, "open", limited):
            with self.assertRaises(NoteLockTimeout):  # what git sync answers "busy" to
                with all_notes_lock(timeout=1):
                    pass
        for fd in opened:
            with self.assertRaises(OSError):
                os.fstat(fd)

    def test_all_notes_lock_waits_for_a_note_write(self):
        with _Holder(self.note):
            with self.assertRaises(NoteLockTimeout):
                with all_notes_lock(timeout=0.2):
                    pass
        with all_notes_lock(timeout=1):
            with note_write_lock(self.note, timeout=0.1):  # re-entrant in this thread
                pass

    def test_note_write_waits_for_all_notes_lock(self):
        with _Holder(everything=True):
            with self.assertRaises(NoteLockTimeout):
                with note_write_lock(self.note, timeout=0.2):
                    pass

    def test_rewrite_recomputes_on_a_changed_note(self):
        seen = "old\n"
        self.note.write_text("old\nagent line\n", encoding="utf-8")  # changed after the bulk read
        out = rewrite_note_locked(self.note, seen, "OLD\n", lambda fresh: fresh.upper())
        self.assertEqual(out, "written")
        self.assertEqual(self.note.read_text(encoding="utf-8"), "OLD\nAGENT LINE\n")

    def test_rewrite_reports_busy_and_leaves_the_note(self):
        with _Holder(self.note):
            out = rewrite_note_locked(self.note, "old\n", "new\n", lambda f: f, timeout=0.1)
        self.assertEqual(out, "busy")
        self.assertEqual(self.note.read_text(encoding="utf-8"), "old\n")

    def test_rewrite_of_a_deleted_note_is_unchanged(self):
        self.note.unlink()
        self.assertEqual(rewrite_note_locked(self.note, "old\n", "new\n", lambda f: f), "unchanged")
        self.assertFalse(self.note.exists())


class LintFixBusyTest(unittest.TestCase):
    def test_busy_note_is_skipped_and_listed(self):
        import tempfile

        from apo_engine.ext.lint.note_lint import lint_folder

        root = Path(tempfile.mkdtemp(prefix="apo-lintbusy-")).resolve()
        # Paths share 64 lock stripes: in 1 folder of 64, holding a.md would make b.md busy too.
        while atomic_io._stripe_for(root / "a.md") == atomic_io._stripe_for(root / "b.md"):
            root = Path(tempfile.mkdtemp(prefix="apo-lintbusy-")).resolve()
        (root / "a.md").write_text("# A\n\ntrailing   \n", encoding="utf-8")
        (root / "b.md").write_text("# B\n\ntrailing   \n", encoding="utf-8")
        with mock.patch.object(atomic_io, "BULK_LOCK_WAIT_S", 0.1), _Holder(root / "a.md"):
            out = lint_folder(root, fix=True, vault_name="t", include_links=False)
        self.assertEqual(out.get("skipped_busy"), ["a.md"])
        self.assertIn("trailing   ", (root / "a.md").read_text(encoding="utf-8"))
        self.assertNotIn("trailing   ", (root / "b.md").read_text(encoding="utf-8"))


class GitSyncGateTest(_VaultRepoCase):
    def setUp(self):
        super().setUp()
        _git(self.vault, "add", "-A")
        _git(self.vault, "commit", "-m", "contract")

    def test_engine_staging_files_are_never_committed(self):
        (self.vault / "note.md").write_text("# N\n\nv2\n", encoding="utf-8")
        (self.vault / ".note.md.apo-txn-0123abcd.bak").write_text("old", encoding="utf-8")
        (self.vault / ".note.md.0123456789abcdef.tmp").write_text("tmp", encoding="utf-8")
        out = git_sync.commit_and_push(self.vault)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["paths"], ["note.md"])
        self.assertTrue(git_sync.is_engine_staging("a/.x.md.apo-txn-ff.new"))
        self.assertFalse(git_sync.is_engine_staging("a/x.md"))

    def test_commit_rolls_back_a_crashed_move_first(self):
        (self.vault / "other.md").write_text("# O\n\n[[note]]\n", encoding="utf-8")
        _git(self.vault, "add", "other.md")
        _git(self.vault, "commit", "-m", "other")
        txn = note_txn.NoteTxn()
        txn.write(self.vault / "other.md", "# O\n\n[[moved]]\n")
        txn.rename(self.vault / "note.md", self.vault / "moved.md")
        txn._stage()
        txn._journal("applying")
        txn._apply_one(txn.ops[0])  # "crash" after the referrer, before the rename
        out = git_sync.commit_and_push(self.vault)
        self.assertTrue(out["ok"], out)
        self.assertFalse(out["committed"])  # recovery restored the tree: nothing to commit
        self.assertIn("[[note]]", (self.vault / "other.md").read_text(encoding="utf-8"))
        self.assertEqual([p for p in self.vault.iterdir() if ".apo-txn-" in p.name], [])

    def test_busy_note_writes_make_sync_retry_not_block(self):
        (self.vault / "note.md").write_text("# N\n\nv2\n", encoding="utf-8")
        with mock.patch.object(atomic_io, "SYNC_LOCK_WAIT_S", 0.1), _Holder((self.vault / "note.md").resolve()):
            out = git_sync.commit_and_push(self.vault)
            pull = git_sync.pull_ff_only(self.vault)
        self.assertEqual(out["error"], "busy")
        self.assertEqual(pull["error"], "busy")
        self.assertFalse(git_sync.is_blocked(self.vault))
        self.assertTrue(git_sync.commit_and_push(self.vault)["committed"])


if __name__ == "__main__":
    unittest.main()
