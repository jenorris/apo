"""0.45 deprecation plumbing: reply codes, recorded counts, strict rehearsal."""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from apo_engine import config, deprecations, ops


class DeprecationsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.vault = self.tmp / "vault"
        (self.vault / "areas").mkdir(parents=True)
        (self.vault / "areas" / "n.md").write_text("# N\n\n## Log\n\n- a\n", encoding="utf-8")
        self._patches = [
            mock.patch.object(config, "NOTES_ROOT", self.vault),
            mock.patch.object(config, "INDEX_PATH", self.tmp / "index.db"),
            mock.patch.object(config, "COLLECTION", "deprecations_test"),
        ]
        for p in self._patches:
            p.start()
        ops._recent_touches.clear()

    def tearDown(self):
        for p in self._patches:
            p.stop()
        os.environ.pop("APO_STRICT_DEPRECATIONS", None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_blind_overwrite_is_refused_with_the_current_mtime(self):
        out = ops.write_note("areas/n.md", "# N\n\nreplaced\n")
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["error"], "overwrite_unconfirmed")
        self.assertNotIn("deprecated", out)
        self.assertIn("content_hash", out)
        self.assertNotIn("replaced", (self.vault / "areas" / "n.md").read_text())
        retry = ops.write_note("areas/n.md", "# N\n\nreplaced\n", expected_mtime=out["actual_mtime"])
        self.assertTrue(retry["ok"], retry)

    def test_guarded_write_has_no_code(self):
        mt = ops.read_note("areas/n.md")["mtime"]
        out = ops.write_note("areas/n.md", "# N\n\nok\n", expected_mtime=mt)
        self.assertNotIn("deprecated", out)

    def test_patch_is_strict_by_default(self):
        out = ops.patch_note("areas/n.md", [
            {"op": "append", "heading": "Log", "text": "- b"},
            {"op": "replace_section", "heading": "Nowhere", "text": "x"},
        ])
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["results"][0]["status"], "rolled_back")
        self.assertNotIn("- b", (self.vault / "areas" / "n.md").read_text())
        self.assertNotIn("deprecated", out)

    def test_no_strict_is_best_effort_without_a_code(self):
        out = ops.patch_note("areas/n.md", [
            {"op": "append", "heading": "Log", "text": "- b"},
            {"op": "replace_section", "heading": "Nowhere", "text": "x"},
        ], strict=False)
        self.assertTrue(out["partial"], out)
        self.assertNotIn("deprecated", out)

    def test_strict_mode_rehearses_1_0(self):
        os.environ["APO_STRICT_DEPRECATIONS"] = "1"
        out = ops.write_note("areas/n.md", "# N\n\nclobber\n")
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["error"], "overwrite_unconfirmed")
        self.assertNotIn("clobber", (self.vault / "areas" / "n.md").read_text())
        out = ops.patch_note("areas/n.md", [
            {"op": "append", "heading": "Log", "text": "- b"},
            {"op": "replace_section", "heading": "Nowhere", "text": "x"},
        ])
        self.assertFalse(out["ok"], out)  # strict default: nothing applied
        self.assertNotIn("- b", (self.vault / "areas" / "n.md").read_text())

    def test_overwrite_true_is_a_deliberate_replace(self):
        out = ops.write_note("areas/n.md", "# N\n\nreplaced\n", overwrite=True)
        self.assertTrue(out["ok"], out)
        self.assertNotIn("deprecated", out)
        self.assertNotIn("without expected_mtime", out.get("warning", ""))
        os.environ["APO_STRICT_DEPRECATIONS"] = "1"
        out = ops.write_note("areas/n.md", "# N\n\nagain\n", overwrite=True)
        self.assertTrue(out["ok"], out)  # 1.0 accepts it too

    def test_explicit_best_effort_is_not_deprecated(self):
        ops_ = [{"op": "append", "heading": "Log", "text": "- b"},
                {"op": "replace_section", "heading": "Nowhere", "text": "x"}]
        out = ops.patch_note("areas/n.md", ops_, strict=False)
        self.assertTrue(out["partial"], out)
        self.assertNotIn("deprecated", out)
        os.environ["APO_STRICT_DEPRECATIONS"] = "1"
        out = ops.patch_note("areas/n.md", ops_, strict=False)
        self.assertTrue(out["ok"], out)  # explicit strict=False stays best-effort under 1.0

    def test_unscoped_replace_text_leaves_frontmatter_alone(self):
        (self.vault / "areas" / "n.md").write_text("---\nstatus: active\n---\n\n# N\n", encoding="utf-8")
        out = ops.patch_note("areas/n.md", [{"op": "replace_text", "find": "active", "replace": "idle"}])
        self.assertFalse(out["ok"], out)
        self.assertIn("set_field", out["message"])
        out = ops.patch_note("areas/n.md", [{"op": "replace_text", "find": "active", "replace": "idle",
                                             "body_only": False}])
        self.assertTrue(out["ok"], out)
        self.assertNotIn("deprecated", out)
        self.assertIn("status: idle", (self.vault / "areas" / "n.md").read_text())

    def test_move_note_has_no_code(self):
        out = ops.move_note("areas/n.md", "areas/m.md")
        self.assertTrue(out["ok"], out)
        self.assertNotIn("deprecated", out)
        self.assertTrue((self.vault / "areas" / "m.md").exists())

    def test_deprecated_env_name_is_noted_once(self):
        from apo_engine import config

        os.environ["APO_TEST_OLD_NAME"] = "x"
        try:
            self.assertEqual(config.env_alias("APO_TEST_NEW_NAME", "APO_TEST_OLD_NAME"), "x")
            self.assertEqual(deprecations.DEPRECATED_ENV["APO_TEST_OLD_NAME"], "APO_TEST_NEW_NAME")
        finally:
            os.environ.pop("APO_TEST_OLD_NAME", None)
            deprecations.DEPRECATED_ENV.pop("APO_TEST_OLD_NAME", None)

    def test_history_path_with_browse_params_is_refused(self):
        out = ops.history(path="areas/n.md", since="2026-01-01")
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["error"], "bad_request")
        self.assertIn("since", out["message"])
        out = ops.history(path="areas/n.md")
        self.assertTrue(out["ok"], out)
        self.assertNotIn("deprecated", out)

    def test_vault_stats_reports_counts(self):
        deprecations.record("test.code", tool="test")
        stats = ops.vault_op("stats", days=1)
        self.assertIn("deprecations", stats)
        self.assertGreaterEqual(stats["deprecations"]["total"], 1)


if __name__ == "__main__":
    unittest.main()
