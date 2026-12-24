"""D14: move_note rewrites the links a move would break, in one transaction."""

from __future__ import annotations

import hashlib
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from apo_engine import config, core, note_txn, ops
from apo_engine import embeddings

_DIM = 16


def _fake_embed(texts: list[str], **kwargs) -> list[list[float]]:
    out = []
    for t in texts:
        v = [0.0] * _DIM
        for tok in re.findall(r"\w+", t.lower()):
            v[int(hashlib.md5(tok.encode()).hexdigest(), 16) % _DIM] += 1.0
        n = sum(x * x for x in v) ** 0.5 or 1.0
        out.append([x / n for x in v])
    return out


class MoveLinksBase(unittest.TestCase):
    FILES: dict[str, str] = {}

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="apo-move-links-"))
        self.vault = self.tmp / "vault"
        self.vault.mkdir()
        for rel, text in self.FILES.items():
            self.put(rel, text)
        self.index = self.tmp / "index.db"
        self._patches = [
            mock.patch.object(config, "NOTES_ROOT", self.vault),
            mock.patch.object(config, "INDEX_PATH", self.index),
            mock.patch.object(config, "COLLECTION", "move_links"),
            mock.patch.object(embeddings, "embed", _fake_embed),
            mock.patch.object(embeddings, "query_embed", lambda q: _fake_embed([q])[0]),
        ]
        for p in self._patches:
            p.start()
        core.index_vault(rebuild=True, verbose=False)

    def tearDown(self):
        for p in self._patches:
            p.stop()
        core.writer_close()
        core.reader_close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def put(self, rel: str, text: str) -> None:
        p = self.vault / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def get(self, rel: str) -> str:
        return (self.vault / rel).read_text(encoding="utf-8")

    def snapshot(self) -> dict[str, bytes]:
        return {
            p.relative_to(self.vault).as_posix(): p.read_bytes()
            for p in sorted(self.vault.rglob("*"))
            if p.is_file()
        }

    def move(self, src: str, dst: str, **kw):
        return ops.move_note(src, dst, **kw)


class FolderMoveTest(MoveLinksBase):
    FILES = {
        "projects/alpha.md": "# Alpha\n\nSee [beta](../areas/beta.md) and [[areas/beta]].\n",
        "areas/beta.md": "---\ntitle: Beta Plan\n---\n# Beta\n\nBack to [alpha](../projects/alpha.md).\n",
        "inbox/gamma.md": (
            "# Gamma\n\n"
            "- name: [[beta]]\n"
            "- path: [[areas/beta|the plan]]\n"
            "- heading: [[areas/beta#Beta]]\n"
            "- embed: ![[areas/beta]]\n"
            "- md: [b](../areas/beta.md#beta)\n"
            "- title: [[Beta Plan]]\n"
            "\n```\n[[areas/beta]] in code stays\n```\n"
            "`[[areas/beta]]` inline code stays\n"
        ),
    }

    def test_folder_move_rewrites_path_links_and_keeps_names(self):
        out = self.move("areas/beta.md", "archives/2026/beta.md")
        self.assertTrue(out["ok"], out)
        alpha = self.get("projects/alpha.md")
        self.assertIn("[beta](../archives/2026/beta.md)", alpha)
        self.assertIn("[[archives/2026/beta]]", alpha)
        gamma = self.get("inbox/gamma.md")
        self.assertIn("- name: [[beta]]\n", gamma)  # still unique: left as written
        self.assertIn("- title: [[Beta Plan]]\n", gamma)
        self.assertIn("[[archives/2026/beta|the plan]]", gamma)
        self.assertIn("[[archives/2026/beta#Beta]]", gamma)
        self.assertIn("![[archives/2026/beta]]", gamma)
        self.assertIn("[b](../archives/2026/beta.md#beta)", gamma)
        self.assertIn("[[areas/beta]] in code stays", gamma)
        self.assertIn("`[[areas/beta]]` inline code stays", gamma)
        # The moved note's own relative link follows it.
        moved = self.get("archives/2026/beta.md")
        self.assertIn("[alpha](../../projects/alpha.md)", moved)
        rewritten = {r["path"]: r["links"] for r in out["links_rewritten"]}
        self.assertEqual(rewritten, {"projects/alpha.md": 2, "inbox/gamma.md": 4, "archives/2026/beta.md": 1})

    def test_rewrite_links_false_moves_only(self):
        before = self.get("projects/alpha.md")
        out = self.move("areas/beta.md", "archives/beta.md", rewrite_links=False)
        self.assertTrue(out["ok"], out)
        self.assertNotIn("links_rewritten", out)
        self.assertEqual(self.get("projects/alpha.md"), before)

    def test_no_links_no_key(self):
        self.put("loose/solo.md", "# Solo\n")
        core.index_vault(verbose=False)
        out = self.move("loose/solo.md", "loose/solo2.md")
        self.assertTrue(out["ok"], out)
        self.assertNotIn("links_rewritten", out)


class EncodedHrefTest(MoveLinksBase):
    FILES = {
        "My Notes/plan one.md": "# Plan\n",
        "r/enc.md": "# R\n\n[p](../My%20Notes/plan%20one.md) · [q](<../My Notes/plan one.md>)\n",
    }

    def test_percent_encoding_and_angle_brackets_are_kept(self):
        out = self.move("My Notes/plan one.md", "Done Notes/plan one.md")
        self.assertTrue(out["ok"], out)
        enc = self.get("r/enc.md")
        self.assertIn("[p](../Done%20Notes/plan%20one.md)", enc)
        self.assertIn("[q](<../Done Notes/plan one.md>)", enc)


class RefusalTest(MoveLinksBase):
    FILES = {"a/t.md": "# T\n", "r/ref.md": "# R\n\n[[a/t]]\n"}

    def test_unrewritable_link_refuses_the_whole_move(self):
        from apo_engine import link_rewrite

        before = self.snapshot()
        with mock.patch.object(link_rewrite, "_apply_edits", lambda text, rel, edits: (text, ["r/ref.md: nope"])):
            out = self.move("a/t.md", "b/t.md")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error"], "link_rewrite_failed")
        self.assertNotIn("rewrite_links", out["message"])  # move_note over MCP has no such parameter
        self.assertIn("r/ref.md: nope", out["problems"])  # the post-rewrite check also flags it
        self.assertEqual(self.snapshot(), before)


class RenameTest(MoveLinksBase):
    FILES = {
        "a/old-name.md": "# Old\n",
        "b/ref.md": (
            "# Ref\n\n[[old-name]] · [[old-name#Old|alias]] · ![[old-name]]\n\n"
            "| col | link |\n| --- | --- |\n| x | [[old-name\\|in table]] |\n"
        ),
        "c/taken.md": "# Taken\n",
        "c/uses-taken.md": "# Uses\n\n[[taken]]\n",
    }

    def test_rename_rewrites_bare_names_and_keeps_parts(self):
        out = self.move("a/old-name.md", "a/new-name.md")
        self.assertTrue(out["ok"], out)
        ref = self.get("b/ref.md")
        self.assertIn("[[new-name]] · [[new-name#Old|alias]] · ![[new-name]]", ref)
        self.assertIn("[[new-name\\|in table]]", ref)

    def test_rename_onto_a_taken_name_uses_full_paths(self):
        out = self.move("a/old-name.md", "a/taken.md")
        self.assertTrue(out["ok"], out)
        self.assertIn("[[a/taken]]", self.get("b/ref.md"))
        # [[taken]] meant c/taken.md and would now be ambiguous: it gets the path.
        self.assertIn("[[c/taken]]", self.get("c/uses-taken.md"))


class FieldAndYamlTest(MoveLinksBase):
    FILES = {
        "notes/target.md": "# Target\n",
        "notes/fm.md": (
            "---\ntitle: FM\nrelated:\n  - \"[[notes/target]]\"\n  - ./target.md\nsupersedes: notes/target\n---\n# FM\n"
        ),
        "catalog/item.yaml": "title: Item\nrelated: \"[[notes/target]]\"\n",
    }

    def test_link_fields_in_frontmatter_and_yaml_notes(self):
        out = self.move("notes/target.md", "done/target.md")
        self.assertTrue(out["ok"], out)
        fm = self.get("notes/fm.md")
        self.assertIn('  - "[[done/target]]"\n', fm)
        self.assertIn("  - ../done/target.md\n", fm)
        self.assertIn("supersedes: done/target\n", fm)
        self.assertIn('related: "[[done/target]]"', self.get("catalog/item.yaml"))


class StaleIndexTest(MoveLinksBase):
    FILES = {"x/t.md": "# T\n"}

    def test_referrer_written_after_indexing_is_found(self):
        self.put("y/late.md", "# Late\n\n[[x/t]]\n")  # not indexed yet
        out = self.move("x/t.md", "z/t.md")
        self.assertTrue(out["ok"], out)
        self.assertIn("[[z/t]]", self.get("y/late.md"))

    def test_no_index_falls_back_to_a_full_scan(self):
        self.put("y/ref.md", "# Ref\n\n[[x/t]]\n")
        core.writer_close()
        core.reader_close()
        self.index.unlink()
        out = self.move("x/t.md", "z/t.md")
        self.assertTrue(out["ok"], out)
        self.assertIn("[[z/t]]", self.get("y/ref.md"))


class OverwriteTest(MoveLinksBase):
    FILES = {
        "a/new.md": "# New\n",
        "a/old.md": "# Old (replaced)\n",
        "r/points-at-old.md": "# P\n\n[[a/old]]\n",
    }

    def test_links_to_the_replaced_note_are_reported(self):
        out = self.move("a/new.md", "a/old.md", overwrite=True)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["links_retargeted"][0]["path"], "r/points-at-old.md")
        self.assertIn("now point at the moved note", out["warning"])


class AtomicityTest(MoveLinksBase):
    FILES = {
        "s/src.md": "# Src\n\n[x](../t/x.md)\n",
        "t/x.md": "# X\n",
        "r/one.md": "# One\n\n[[s/src]]\n",
        "r/two.md": "# Two\n\n[[s/src]]\n",
    }

    def _no_staging_left(self):
        leftovers = [p.name for p in self.vault.rglob("*") if ".apo-txn-" in p.name]
        self.assertEqual(leftovers, [])
        self.assertEqual(list(note_txn.txn_dir().glob("*.json")) if note_txn.txn_dir().exists() else [], [])

    def test_a_failure_part_way_restores_every_file(self):
        before = self.snapshot()
        real = note_txn.NoteTxn._apply_one
        calls = {"n": 0}

        def flaky(self_, op):
            calls["n"] += 1
            if calls["n"] == 3:  # two referrers written, then the rename fails
                raise PermissionError(13, "Permission denied")
            return real(self_, op)

        with mock.patch.object(note_txn.NoteTxn, "_apply_one", flaky):
            out = self.move("s/src.md", "d/src.md")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error"], "io_error")
        self.assertEqual(self.snapshot(), before)
        self._no_staging_left()

    def test_crash_mid_apply_is_rolled_back_by_recovery(self):
        before = self.snapshot()
        txn = note_txn.NoteTxn()
        txn.write(self.vault / "r/one.md", "# One\n\n[[d/src]]\n")
        txn.write(self.vault / "r/two.md", "# Two\n\n[[d/src]]\n")
        txn.rename(self.vault / "s/src.md", self.vault / "d/src.md")
        txn._stage()
        txn._journal("applying")
        txn._apply_one(txn.ops[0])
        txn._apply_one(txn.ops[1])  # "crash" before the rename
        self.assertNotEqual(self.snapshot(), before)
        rows = note_txn.recover()
        self.assertEqual([r["action"] for r in rows], ["rolled_back"])
        self.assertEqual(self.snapshot(), before)
        self._no_staging_left()

    def test_crash_after_commit_mark_is_finished_not_undone(self):
        txn = note_txn.NoteTxn()
        txn.write(self.vault / "r/one.md", "# One\n\n[[d/src]]\n")
        txn.rename(self.vault / "s/src.md", self.vault / "d/src.md")
        txn._stage()
        txn._journal("applying")
        for op in txn.ops:
            txn._apply_one(op)
        txn._journal("committed")
        rows = note_txn.recover()
        self.assertEqual([r["action"] for r in rows], ["finished"])
        self.assertTrue((self.vault / "d/src.md").exists())
        self.assertIn("[[d/src]]", self.get("r/one.md"))
        self._no_staging_left()

    def test_recovery_skips_a_live_transaction(self):
        txn = note_txn.NoteTxn()
        txn.write(self.vault / "r/one.md", "changed\n")
        txn._stage()
        txn._journal("applying")
        fd = note_txn._lock(txn.id, blocking=True)
        try:
            self.assertEqual(note_txn.recover(), [])
            self.assertTrue(txn._journal_path().exists())
        finally:
            note_txn._unlock(txn.id, fd)
        self.assertEqual([r["action"] for r in note_txn.recover()], ["rolled_back"])

    def test_filesystem_without_hard_links_falls_back_to_copies(self):
        import errno
        import os

        before = self.snapshot()
        real_apply = note_txn.NoteTxn._apply_one
        calls = {"n": 0}

        def flaky(self_, op):
            calls["n"] += 1
            if calls["n"] == 2:
                raise PermissionError(13, "Permission denied")
            return real_apply(self_, op)

        def no_link(*_a, **_k):
            raise OSError(errno.EXDEV, "Cross-device link")

        with mock.patch.object(os, "link", no_link), mock.patch.object(note_txn.NoteTxn, "_apply_one", flaky):
            out = self.move("s/src.md", "d/src.md")
        self.assertEqual(out["error"], "io_error")
        self.assertEqual(self.snapshot(), before)  # copies restored every file
        with mock.patch.object(os, "link", no_link):
            out = self.move("s/src.md", "d/src.md")
        self.assertTrue(out["ok"], out)
        self._no_staging_left()

    def test_history_sidecar_moves_inside_the_transaction(self):
        self.put("s/src.history.yaml", "document: s/src.md\nmilestones: []\n")
        out = self.move("s/src.md", "d/src.md")
        self.assertTrue(out["ok"], out)
        self.assertFalse((self.vault / "s/src.history.yaml").exists())
        self.assertTrue((self.vault / "d/src.history.yaml").exists())
        self._no_staging_left()


class OtherVaultMoveTest(unittest.TestCase):
    """A move in a non-default vault uses that vault's ignore list and contract."""

    def test_planner_reads_the_moved_vaults_rules(self):
        from apo_engine import ops_common, vaults

        tmp = Path(tempfile.mkdtemp(prefix="apo-move-other-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        a, b = tmp / "a", tmp / "b"
        for root in (a, b):
            (root / "n").mkdir(parents=True)
            (root / "n" / "t.md").write_text("# T\n", encoding="utf-8")
        (b / "scratch").mkdir()
        (b / "scratch" / "ignored.md").write_text("# I\n\n[[n/t]]\n", encoding="utf-8")
        (b / "keep.md").write_text("# K\n\n[[n/t]]\n", encoding="utf-8")
        (b / ".indexignore").write_text("scratch/*\n", encoding="utf-8")
        ba = vaults.VaultBinding("a", a, tmp / "a.db", "a")
        bb = vaults.VaultBinding("b", b, tmp / "b.db", "b")
        with mock.patch.object(ops_common.vaults, "load_bindings", return_value=("a", {"a": ba, "b": bb})), \
                mock.patch.object(config, "NOTES_ROOT", a), mock.patch.object(config, "INDEX_PATH", tmp / "a.db"):
            out = ops.move_note("n/t.md", "m/t.md", vault="b")
        self.assertTrue(out["ok"], out)
        self.assertIn("[[m/t]]", (b / "keep.md").read_text(encoding="utf-8"))
        # b's .indexignore hides scratch/: not a note to the index, so not edited.
        self.assertIn("[[n/t]]", (b / "scratch" / "ignored.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()


class RetitleWarningIndexedTest(MoveLinksBase):
    """P2.3 with a live index: referrers come from backlinks, the retitled note is read from disk."""

    FILES = {
        "people/agent-7.md": "---\ntitle: Night Owl\n---\n# Night Owl\n",
        "r/one.md": "# One\n\n[[Night Owl]]\n",
        "r/two.md": "# Two\n\n[[night owl|the owl]] and [[Night Owl]]\n",
        "r/stem.md": "# Stem\n\n[[agent-7]]\n",
    }

    def test_indexed_retitle_counts_title_links(self):
        from apo_engine import ops_edit

        etag = ops_edit.slim(ops.read_note("people/agent-7.md"))["etag"]
        out = ops_edit.edit_note("people/agent-7.md", if_match=etag, frontmatter_patch={"title": "Day Hawk"})
        self.assertTrue(out["ok"], out)
        self.assertIn("3 link(s)", out["warning"])
