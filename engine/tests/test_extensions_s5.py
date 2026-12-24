"""D24 S5: history sidecars are an extension; with fewer extensions agents read less."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

from apo_engine import extensions as ex
from apo_engine import note_history, sql_read

sys.path.insert(0, str(Path(__file__).parent))
from test_mcp_schema_size import _tool_chars  # noqa: E402
from test_patch_note_schema import _list_tools_lean  # noqa: E402

# Pinned 2026-12-23 (S5): every built-in loaded is today's surface; none drops the
# extension views, rules, instruction sentence and parameter texts.
ALL_TOOLS_CHARS = 14_778
NONE_TOOLS_CHARS_CEILING = 13_700


def _with(selection: str):
    ex.reset()
    os.environ[ex.ENV] = selection
    return ex.registry()


class HistoryOffTest(unittest.TestCase):
    def setUp(self):
        self._env = mock.patch.dict(os.environ, {})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        ex.reset()

    def test_nothing_is_written_beside_notes_without_history(self):
        _with("none")
        root = Path("/nonexistent-vault")
        self.assertIsNone(note_history.stamp_after_write(root, "a.md", "before", "after"))
        self.assertEqual(note_history.sidecar_after_write(root, "a.md", "before", "after"), (None, None))
        txn = mock.Mock()
        self.assertIsNone(note_history.stage_move_sidecars(txn, root, "a.md", "b.md", overwrite=False, dst_note=False))
        self.assertEqual(txn.method_calls, [])
        self.assertIsNone(note_history.remove_with_note(root, "a.md"))
        # Core still knows the pattern: writes to sidecars stay refused with history off.
        self.assertTrue(note_history.is_sidecar("a.HISTORY.yaml"))

    def test_cause_refuses_without_history_and_absent_cause_passes(self):
        _with("none")
        self.assertEqual(note_history.cause_gate(None, "a.md"), (None, None))
        cause, bad = note_history.cause_gate("events/raid.md", "a.md")
        self.assertIsNone(cause)
        self.assertEqual((bad["error"], bad["extension"]), ("extension_disabled", "history"))

    def test_milestones_view_is_empty_without_history(self):
        _with("none")
        self.assertEqual(sql_read._fill_milestones(mock.Mock(), {}, None), 0)

    def test_sidecars_are_recognised_with_history(self):
        _with("history")
        self.assertTrue(note_history.is_sidecar("a.history.yaml"))


class AssembledTextTest(unittest.TestCase):
    def setUp(self):
        self._env = mock.patch.dict(os.environ, {})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        ex.reset()

    def test_query_description_drops_unloaded_views_and_rules(self):
        _with("none")
        bare = sql_read.tool_description(with_keys=False)
        _with("all")
        full = sql_read.tool_description(with_keys=False)
        for text in ("milestones(", "within(", "edges(", "types(", "its milestones"):
            self.assertIn(text, full)
            self.assertNotIn(text, bare)
        self.assertLess(len(bare), len(full))

    def test_param_doc_stub(self):
        _with("none")
        self.assertEqual(ex.param_doc("git", "long text"), "Needs the git extension (not loaded).")
        _with("git")
        self.assertEqual(ex.param_doc("git", "long text"), "long text")

    def test_instructions_carry_the_git_sentence_only_with_git(self):
        from apo_engine.mcp_instructions import MCP_INSTRUCTIONS

        _with("none")
        self.assertNotIn("ref=", ex.instructions(MCP_INSTRUCTIONS))
        _with("all")
        self.assertTrue(ex.instructions(MCP_INSTRUCTIONS).endswith("ref= reads a git tip; never on writes."))

    def test_schema_is_unchanged_with_all_and_smaller_with_none(self):
        sizes = {}
        for selection in ("all", "none"):
            _with(selection)
            _mod, tools = _list_tools_lean(collection=f"s5_{selection}")
            sizes[selection] = sum(_tool_chars(t) for t in tools)
            self.assertEqual(len(tools), 11, selection)  # tools are frozen whatever is loaded
        self.assertEqual(sizes["all"], ALL_TOOLS_CHARS)
        self.assertLessEqual(sizes["none"], NONE_TOOLS_CHARS_CEILING)


if __name__ == "__main__":
    unittest.main()
