"""move_note and delete_note are top-level MCP tools (0.45)."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from apo_engine import config, ops
from test_patch_note_schema import _list_tools_lean


class MoveDeleteToolsTest(unittest.TestCase):
    def test_registered_with_the_right_annotations(self):
        _mod, tools = _list_tools_lean(collection="move_delete_tools")
        by = {t.name: t for t in tools}
        # overwrite=true replaces dst unseen, so move_note is destructive too.
        self.assertTrue(by["move_note"].annotations.destructiveHint)
        self.assertTrue(by["delete_note"].annotations.destructiveHint)
        self.assertEqual(set(by["move_note"].parameters["required"]), {"src", "dst"})

    def test_ops_the_tools_call(self):
        tmp = Path(tempfile.mkdtemp())
        vault = tmp / "vault"
        (vault / "areas").mkdir(parents=True)
        (vault / "areas" / "a.md").write_text("# A\n", encoding="utf-8")
        try:
            with mock.patch.object(config, "NOTES_ROOT", vault), mock.patch.object(config, "INDEX_PATH", tmp / "i.db"):
                mv = ops.move_note("areas/a.md", "areas/b.md")
                self.assertTrue(mv["ok"], mv)
                stale = ops.delete_note("areas/b.md", expected_modified=1.0)
                self.assertFalse(stale["ok"], stale)
                rm = ops.delete_note("areas/b.md")
                self.assertTrue(rm["ok"], rm)
                self.assertFalse((vault / "areas" / "b.md").exists())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
