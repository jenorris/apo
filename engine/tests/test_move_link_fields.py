"""move_note edits exactly the link that names the moved note, in frontmatter and through symlinks."""

from __future__ import annotations

import os
import unittest

from apo_engine import config, index_db

from test_move_links import MoveLinksBase

KEEP = """---
title: The Harrow survey
okf_type: Place
summary: Harrow, seen from Harrow Keep
related:
  - Harrow Keep  # not Harrow
  - "[[Harrow]]"
supersedes: "[[Harrow Keep]]"
---
# Survey

See [[Harrow]] and [[Harrow Keep]].
"""


class LinkFieldMoveTest(MoveLinksBase):
    FILES = {
        "places/Harrow.md": "# Harrow\n",
        "places/Harrow Keep.md": "# Harrow Keep\n",
        "notes/survey.md": KEEP,
        "notes/plain.md": "---\nrelated: [/places/Harrow.md, /places/Harrow Keep.md, Harrow, 'Harrow']\nstatus: open\n---\n# Plain\n",
        "notes/block.md": "---\nrelated:\n- /places/Harrow.md\n- /places/Harrow Keep.md\n---\n# Block\n",
    }

    def test_only_the_moved_notes_links_change(self):
        out = self.move("places/Harrow.md", "places/Saltmarsh.md")
        self.assertTrue(out["ok"], out)
        text = self.get("notes/survey.md")
        self.assertEqual(text, KEEP.replace("[[Harrow]]", "[[Saltmarsh]]"))

    def test_unquoted_inline_and_block_lists_are_rewritten(self):
        out = self.move("places/Harrow.md", "places/Saltmarsh.md")
        self.assertTrue(out["ok"], out)
        self.assertIn("related: [/places/Saltmarsh.md, /places/Harrow Keep.md, Saltmarsh, 'Saltmarsh']\nstatus: open\n",
                      self.get("notes/plain.md"))
        self.assertIn("- /places/Saltmarsh.md\n- /places/Harrow Keep.md\n", self.get("notes/block.md"))


class SymlinkedReferrerTest(MoveLinksBase):
    FILES = {"a/Harrow.md": "# Harrow\n", "a/log.md": "# Log\n\nSee [[Harrow]].\n"}

    def setUp(self):
        super().setUp()
        (self.vault / "b").mkdir()
        os.symlink("../a/log.md", self.vault / "b/log.md")
        from apo_engine import core

        core.index_vault(rebuild=True, verbose=False)

    def test_a_symlinked_referrer_is_edited_once_and_stays_a_link(self):
        out = self.move("a/Harrow.md", "a/Saltmarsh.md")
        self.assertTrue(out["ok"], out)
        self.assertEqual(self.get("a/log.md"), "# Log\n\nSee [[Saltmarsh]].\n")
        self.assertTrue((self.vault / "b/log.md").is_symlink())


class HiddenFolderTest(MoveLinksBase):
    FILES = {
        "Harrow.md": "# Harrow\n",
        ".obsidian/log.md": "See [[Harrow]].\n",
        ".trash/Harrow.md": "# Old Harrow\n",
        "sub/.hidden/x.md": "See [[Harrow]].\n",
        "sub/.x.md": "See [[Harrow]].\n",
        "log.md": "See [[Harrow]].\n",
    }

    def test_hidden_folders_are_not_notes(self):
        root = self.vault.resolve()
        got = {p.relative_to(root).as_posix() for p in index_db._iter_notes(root, [])}
        self.assertEqual(got, {"Harrow.md", "log.md"})

    def test_hidden_notes_do_not_block_a_move_or_change(self):
        self.assertEqual(config.NOTES_ROOT, self.vault)
        before = self.snapshot()
        out = self.move("Harrow.md", "Saltmarsh.md")
        self.assertTrue(out["ok"], out)
        after = self.snapshot()
        self.assertEqual(self.get("log.md"), "See [[Saltmarsh]].\n")
        for rel in before:
            if any(part.startswith(".") for part in rel.split("/")):
                self.assertEqual(after[rel], before[rel])


if __name__ == "__main__":
    unittest.main()
