"""A heading found only by its words ("Status" -> "Status history") never drives a
destructive edit: replace_section, replace_text scope, table ops and computed
mirrors refuse it and name the heading to re-send. Adds keep resolving by words
and report the heading they used."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from apo_engine.ext.okf import type_profiles as TP
from apo_engine.markdown_patch import PatchError, apply_append, apply_patch, find_section, normalize_lines
from apo_engine.ext.okf.contract import clear_contract_cache

NOTE = """# Acme renewal thread

## Status history

- 2026-12-01 opened

## Decision log

- 2026-12-02 chose plan B

## Notes

Plain prose.

### Sub notes

More prose.
"""


class DestructiveOpsRefuseWordMatchTest(unittest.TestCase):
    def test_replace_section_refuses_word_match(self):
        r = apply_patch(NOTE, [{"op": "replace_section", "heading": "Status", "text": "gone"}], strict=True)
        self.assertFalse(r.ok)
        self.assertEqual(r.error["code"], "anchor_inexact")
        self.assertIn("'## Status history'", r.error["message"])
        self.assertIn("The note's headings", r.error["message"])
        self.assertEqual(r.content, NOTE)

    def test_replace_section_refuses_h1_word_match(self):
        r = apply_patch(NOTE, [{"op": "replace_section", "heading": "Renewal", "text": "gone"}], strict=True)
        self.assertFalse(r.ok)
        self.assertEqual(r.error["code"], "anchor_inexact")
        self.assertEqual(r.content, NOTE)

    def test_replace_section_refuses_in_best_effort_mode_too(self):
        r = apply_patch(NOTE, [{"op": "replace_section", "heading": "log", "text": "gone"}])
        self.assertEqual(r.results[0]["code"], "anchor_inexact")
        self.assertIn("chose plan B", r.content)

    def test_replace_text_scope_refuses_word_match(self):
        r = apply_patch(
            NOTE,
            [{"op": "replace_text", "find": "opened", "replace": "closed", "scope": {"heading": "Status"}}],
            strict=True,
        )
        self.assertFalse(r.ok)
        self.assertEqual(r.error["code"], "anchor_inexact")

    def test_exact_heading_still_works(self):
        r = apply_patch(NOTE, [{"op": "replace_section", "heading": "Status history", "text": "- new"}], strict=True)
        self.assertTrue(r.ok, r.results)
        self.assertIn("## Status history\n\n- new\n\n## Decision log", r.content)

    def test_level_syntax_still_works(self):
        r = apply_patch(NOTE, [{"op": "replace_section", "heading": "### Sub notes", "text": "x"}], strict=True)
        self.assertTrue(r.ok, r.results)
        self.assertNotIn("More prose", r.content)

    def test_find_section_exact_only_flag(self):
        lines = normalize_lines(NOTE)
        self.assertFalse(find_section(lines, "Status").exact)
        self.assertTrue(find_section(lines, "Status history").exact)
        with self.assertRaises(PatchError) as e:
            find_section(lines, "Status", exact_only=True)
        self.assertEqual(e.exception.code, "anchor_inexact")
        self.assertEqual(e.exception.suggestions[0]["heading"], "## Status history")

    def test_ambiguous_message_names_a_fix_that_exists(self):
        dup = "## A\n\nx\n\n### Notes\n\ny\n\n## B\n\n### Notes\n\nz\n"
        with self.assertRaises(PatchError) as e:
            find_section(normalize_lines(dup), "Notes")
        self.assertNotIn("occurrence", e.exception.message)
        self.assertIn("chunk_hash", e.exception.message)


class ServerOutputRoundTripTest(unittest.TestCase):
    """A heading the server returned (search hit / history breadcrumb) can be sent back."""

    def test_breadcrumb_heading_resolves_to_the_leaf(self):
        r = apply_patch(NOTE, [{"op": "replace_section", "heading": "Acme renewal thread › Status history",
                                "text": "- new"}], strict=True)
        self.assertTrue(r.ok, r.results)
        self.assertIn("## Status history\n\n- new\n\n## Decision log", r.content)
        self.assertIn("chose plan B", r.content)

    def test_breadcrumb_miss_suggests_the_leaf_not_the_h1(self):
        with self.assertRaises(PatchError) as e:
            find_section(normalize_lines(NOTE), "Acme renewal thread › Status histry")
        self.assertNotIn("# Acme renewal thread?", e.exception.message)
        self.assertEqual(e.exception.suggestions[0]["heading"], "## Status history")

    def test_hit_breadcrumb_prefers_the_full_chain(self):
        note = "# Acme thread\n\n## Status\n\nmine\n\n## Other\n\n### Status\n\ntheirs\n"
        r = apply_patch(note, [{"op": "replace_section", "heading": "Acme thread › Status", "text": "new"}],
                        strict=True)
        self.assertTrue(r.ok, r.results)
        self.assertIn("## Status\n\nnew\n\n## Other", r.content)
        self.assertIn("theirs", r.content)

    def test_ambiguous_names_the_candidates(self):
        dup = "## A\n\nx\n\n## Notes\n\ny\n\n## B\n\n## Notes\n\nz\n"
        with self.assertRaises(PatchError) as e:
            find_section(normalize_lines(dup), "Notes")
        self.assertIn("'## Notes' (line 5)", e.exception.message)
        self.assertNotIn("e.g.", e.exception.message)

    def test_long_heading_list_says_it_is_truncated(self):
        note = "".join(f"## H{i}\n\nx\n\n" for i in range(15))
        with self.assertRaises(PatchError) as e:
            find_section(normalize_lines(note), "Nowhere")
        self.assertIn("+3 more; read_note mode=toc", e.exception.message)


class AddsResolveByWordsTest(unittest.TestCase):
    def test_hash_line_in_code_is_not_a_subsection(self):
        note = "## Log\n\n```sh\n# comment\n```\n\n## Other\n\nx\n"
        merged, _ = apply_append(normalize_lines(note), "more", heading="Logs")
        self.assertIn("```\n\nmore\n\n## Other", "\n".join(merged))

    def test_append_resolves_heading_by_words(self):
        lines = normalize_lines(NOTE)
        hit = find_section(lines, "Decision")
        self.assertFalse(hit.exact)
        self.assertEqual(f"{'#' * hit.level} {hit.title}", "## Decision log")
        merged, _ = apply_append(lines, "- 2026-12-03 more", heading="Decision")
        self.assertIn("- 2026-12-02 chose plan B\n- 2026-12-03 more", "\n".join(merged))

    def test_prepend_resolves(self):
        lines = normalize_lines(NOTE)
        self.assertEqual(find_section(lines, "status").title, "Status history")
        merged, _ = apply_append(lines, "Top.", heading="status", position="start")
        self.assertIn("## Status history\n\nTop.\n", "\n".join(merged))

    def test_add_item_resolves(self):
        r = apply_patch(NOTE, [{"op": "add_item", "heading": "decision", "item": "- 2026-12-05 c"}])
        self.assertTrue(r.ok, r.results)
        self.assertEqual(r.results[0]["resolved_heading"], "## Decision log")

    def test_exact_heading_is_exact(self):
        self.assertTrue(find_section(normalize_lines(NOTE), "Decision log").exact)

    def test_end_append_refuses_word_match_on_section_with_subsections(self):
        with self.assertRaises(PatchError) as e:
            apply_append(normalize_lines(NOTE), "lost?", heading="renewal")
        self.assertEqual(e.exception.code, "anchor_inexact")
        merged, _ = apply_append(normalize_lines(NOTE), "after sub", heading="Notes")  # exact: caller's choice
        self.assertIn("after sub", "\n".join(merged))


CONTRACT = """okf_version: "0.1"
default_enforcement: "off"
type_profiles:
  lora:
    computed:
      activation:
        template: "<lora:{lora}>"
        section: Activate
"""


class ComputedMirrorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "system" / "contracts").mkdir(parents=True)
        (self.root / "system" / "contracts" / "okf-contract.schema.yaml").write_text(CONTRACT)
        clear_contract_cache()

    def tearDown(self):
        clear_contract_cache()
        self.tmp.cleanup()

    def test_near_miss_mirror_section_is_skipped_not_overwritten(self):
        note = "---\nokf_type: lora\nlora: a/b\n---\n\n## How to activate\n\nKeep me.\n"
        out, changed = TP.apply_computed(self.root, note, "a/b.md")
        self.assertIn("Keep me.", out)
        self.assertFalse(any("section" in c for c in changed), changed)

    def test_mirror_with_subsections_is_skipped_and_reported(self):
        note = "---\nokf_type: lora\nlora: a/b\n---\n\n## Activate\n\nold\n\n### Detail\n\nKeep me.\n"
        out, changed = TP.apply_computed(self.root, note, "a/b.md")
        self.assertIn("Keep me.", out)
        self.assertTrue(any("holds sub-sections" in c for c in changed), changed)

    def test_exact_mirror_still_updates(self):
        note = "---\nokf_type: lora\nlora: a/b\n---\n\n## Activate\n\nold\n"
        out, changed = TP.apply_computed(self.root, note, "a/b.md")
        self.assertIn("## Activate\n\n<lora:a/b>", out)


if __name__ == "__main__":
    unittest.main()
