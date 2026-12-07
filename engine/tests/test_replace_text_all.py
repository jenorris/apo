"""replace_text count="all", body_only, and the frontmatter-hit deprecation."""

from __future__ import annotations

import unittest

from apo_engine.markdown_patch import apply_patch
from apo_engine.patch_ops import ReplaceTextOp

NOTE = "---\nstatus: active\ntitle: active work\n---\n\n# T\n\nactive one\n\n## S\n\nactive two\n"


class ReplaceTextAllTest(unittest.TestCase):
    def test_count_all_replaces_every_occurrence_in_scope(self):
        r = apply_patch(NOTE, [{"op": "replace_text", "find": "active", "replace": "idle", "count": "all",
                                "body_only": True}], strict=True)
        self.assertTrue(r.ok, r.results)
        self.assertIn("idle one", r.content)
        self.assertIn("idle two", r.content)
        self.assertIn("status: active", r.content)  # frontmatter untouched
        self.assertIn("replaced 2 occurrence(s)", r.results[0]["detail"])

    def test_unscoped_is_body_only_and_points_at_set_field(self):
        r = apply_patch(NOTE, [{"op": "replace_text", "find": "status: active", "replace": "status: idle"}],
                        strict=True)
        self.assertFalse(r.ok)
        self.assertIn("set_field", r.error["message"])
        r = apply_patch(NOTE, [{"op": "replace_text", "find": "status: active", "replace": "status: idle",
                                "body_only": False}], strict=True)
        self.assertTrue(r.ok, r.results)
        self.assertIn("status: idle", r.content)

    def test_body_only_finds_nothing_in_frontmatter_only_text(self):
        r = apply_patch(NOTE, [{"op": "replace_text", "find": "status:", "replace": "x", "body_only": True}],
                        strict=True)
        self.assertFalse(r.ok)
        self.assertEqual(r.error["code"], "match_not_found")

    def test_count_all_in_a_section(self):
        r = apply_patch(NOTE, [{"op": "replace_text", "find": "two", "replace": "2", "count": "all",
                                "scope": {"heading": "S"}}], strict=True)
        self.assertTrue(r.ok, r.results)

    def test_schema_accepts_all_and_rejects_zero(self):
        self.assertEqual(ReplaceTextOp(op="replace_text", find="a", count="all").count, "all")
        with self.assertRaises(ValueError):
            ReplaceTextOp(op="replace_text", find="a", count=0)


if __name__ == "__main__":
    unittest.main()
