"""Engine side of 0.42: dated-list placement ops, computed fields from the
OKF contract, and the lint rules from the Grid syntax survey."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from apo_engine.ext.okf import type_profiles as TP
from apo_engine.ext.lint import note_lint as N
from apo_engine.list_items import ListItemError, dated_lists
from apo_engine.markdown_patch import PatchError, apply_append, apply_patch, find_section, normalize_lines
from apo_engine.ext.okf.contract import clear_contract_cache, get_contract

CONTRACT = """okf_version: "0.1"
default_enforcement: "off"
dated_lists: newest_first
type_profiles:
  lora:
    dated_lists: oldest_first
    computed:
      activation:
        template: "<lora:{lora}:{weight|float}>[ <trigger:{trigger}>]"
        section: Activate
    field_types:
      weight: number
"""

LORA = ("---\nokf_type: lora\nlora: Krea2/foo\nweight: 1\nactivation: <lora:Krea2/foo:1.0>\n---\n\n"
        "# Foo\n\n## Activate\n\n<lora:Krea2/foo:1.0>\n\n## Log\n\n- 2026-12-04 only\n")


class ContractProfilesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "system" / "contracts").mkdir(parents=True)
        (self.root / "system" / "contracts" / "okf-contract.schema.yaml").write_text(CONTRACT)
        clear_contract_cache()

    def tearDown(self):
        clear_contract_cache()
        self.tmp.cleanup()

    def test_contract_carries_profiles_and_default(self):
        c = get_contract(self.root)
        self.assertEqual(c.dated_lists, "newest_first")
        self.assertIn("lora", c.type_profiles)

    def test_default_order_type_then_vault(self):
        self.assertEqual(TP.default_order(self.root, LORA), ("oldest_first", "default for lora notes"))
        self.assertEqual(TP.default_order(self.root, "# plain\n"), ("newest_first", "vault's default"))
        self.assertEqual(TP.default_order(None, "# x\n"), ("oldest_first", "default"))

    def test_prepare_ops_refuses_computed_and_coerces_types(self):
        with self.assertRaises(ListItemError) as e:
            TP.prepare_ops(self.root, LORA, [{"op": "set_field", "field": "activation", "value": "x"}])
        self.assertIn("computed from lora, weight, trigger", str(e.exception))
        ops = TP.prepare_ops(self.root, LORA, [{"op": "set_field", "field": "weight", "value": "-1.5"}])
        self.assertEqual(ops[0]["value"], -1.5)
        ops = TP.prepare_ops(self.root, LORA, [{"op": "add_item", "heading": "Log", "item": "2026-12-06 x"}])
        self.assertEqual(ops[0]["_default_order"], "oldest_first")

    def test_apply_computed_rebuilds_field_and_section(self):
        content = apply_patch(LORA, [{"op": "set_field", "field": "trigger", "value": "foto"}]).content
        out, changed = TP.apply_computed(self.root, content)
        self.assertEqual(TP.frontmatter_of(out)["activation"], "<lora:Krea2/foo:1.0> <trigger:foto>")
        self.assertIn("## Activate\n\n<lora:Krea2/foo:1.0> <trigger:foto>\n\n## Log", out)
        self.assertEqual(len(changed), 2)
        self.assertEqual(TP.apply_computed(self.root, out), (out, []))  # stable

    def test_one_dated_item_uses_the_type_default(self):
        ops = TP.prepare_ops(self.root, LORA, [{"op": "add_item", "heading": "Log", "item": "2026-11-01 older"}])
        r = apply_patch(LORA, ops)
        self.assertIn("- 2026-11-01 older\n- 2026-12-04 only", r.content)


class PatchOpsTest(unittest.TestCase):
    NOTE = "---\nt: 1\n---\n# N\n\n## Render log\n\n- 2026-12-04 c\n- 2026-12-02 b\n\n### Sub\n\n- z\n\n## Steps\n\n1. a\n2. b\n"

    def test_add_item_by_words_newest_first(self):
        r = apply_patch(self.NOTE, [{"op": "add_item", "heading": "logs", "item": "2026-12-06 d"}])
        self.assertTrue(r.ok, r.results)
        self.assertIn("## Render log\n\n- 2026-12-06 d\n- 2026-12-04 c", r.content)

    def test_add_item_ignores_a_subsections_list(self):
        note = "## Log\n\nIntro.\n\n### Sub\n\n- 2026-12-02 b\n"
        r = apply_patch(note, [{"op": "add_item", "heading": "Log", "item": "2026-12-06 d"}])
        self.assertIn("Intro.\n\n- 2026-12-06 d\n\n### Sub", r.content)

    def test_insert_after_renumbers(self):
        r = apply_patch(self.NOTE, [{"op": "insert_after", "after": "1. a", "text": "1.5 x"}])
        self.assertIn("1. a\n2. 1.5 x\n3. b", r.content)

    def test_insert_after_skips_frontmatter_and_errors_on_ambiguity(self):
        r = apply_patch(self.NOTE, [{"op": "insert_after", "after": "t: 1", "text": "x"}])
        self.assertFalse(r.ok)
        r = apply_patch(self.NOTE, [{"op": "insert_after", "after": "2026-12", "text": "x"}])
        self.assertIn("matches 2 lines", r.error["message"])

    def test_heading_miss_lists_headings(self):
        with self.assertRaises(PatchError) as e:
            find_section(normalize_lines(self.NOTE), "Nowhere")
        self.assertIn("The note's headings: 'N', 'Render log', 'Sub', 'Steps'", e.exception.message)

    def test_ambiguous_words_do_not_guess(self):
        note = "## Render log\n\n## Error log\n"
        with self.assertRaises(PatchError):
            find_section(normalize_lines(note), "log")

    def test_append_tightens_list_text(self):
        merged, _ = apply_append(normalize_lines("## V\n\n- a\n"), "- b\n\n- c", heading="V")
        self.assertIn("- a\n- b\n- c", "\n".join(merged))


class LintRulesTest(unittest.TestCase):
    def fix(self, c):
        return N.apply_auto_fixes(c, path="n.md")

    def test_double_pipe_whole_tables_only(self):
        t, fl = self.fix("|| A | B |\n||---|---|\n|| x | y |\n\n| ok | || odd |\n|---|---|\n")
        self.assertTrue(t.startswith("| A | B |\n|---|---|\n| x | y |\n"))
        self.assertIn("| ok | || odd |", t)
        self.assertIn(("table.double_pipe", "fixed"), [(f["code"], f.get("status")) for f in fl])

    def test_wikilink_md_suffix_outside_code_and_foreign(self):
        c = "[[a/b.md]] [[c.md#h|x]] `[[d.md]]` [[grid:e.md]]\n\n```\n[[f.md]]\n```\n"
        t, _ = self.fix(c)
        self.assertEqual(t, "[[a/b]] [[c#h|x]] `[[d.md]]` [[grid:e.md]]\n\n```\n[[f.md]]\n```\n")

    def test_dated_order_and_mixed_formats_are_flagged_not_fixed(self):
        c = "## Log\n\n- 2026-12-09 e\n- 2026-10-01 oops\n- 2026-12-02 c\n- Dec 1, 2026 b\n"
        codes = {f.code: f for f in N.detect_dated_lists(c, path="n.md")}
        self.assertEqual(codes["list.dated_order"].evidence["out_of_order"], [4])
        self.assertIn("list.date_format_mixed", codes)
        self.assertEqual(self.fix(c)[0], c)

    def test_clean_vault_note_is_untouched(self):
        c = "# T\n\nSee [[a/b]].\n\n| A |\n|---|\n| x |\n\n- 2026-11-28 a\n- 2026-12-02 b\n"
        self.assertEqual(self.fix(c), (c, []))
        self.assertEqual(N.detect_dated_lists(c, path="n.md"), [])

    def test_incidental_dates_in_a_table_are_not_a_log(self):
        c = ("| Port | Service |\n|---|---|\n| 80 | traefik |\n| 18188 | comfyui, stopped 2026-10-09 |\n"
             "| 5677 | helper, renamed 2026-08-01 |\n| 8000 | windmill (2026-09-02) |\n")
        self.assertEqual(N.detect_dated_lists(c, path="n.md"), [])

    def test_a_table_is_ordered_by_its_date_column(self):
        c = ("## Log\n\n| Seed | When | Notes |\n|---|---|---|\n| 3 | 2026-11-28 | fixed 2026-12-30 |\n"
             "| 7 | 2026-12-02 | b |\n")
        r = apply_patch(c, [{"op": "add_item", "heading": "Log", "item": "12 | 2026-11-30 | x"}])
        self.assertIn("| 3 | 2026-11-28 | fixed 2026-12-30 |\n| 12 | 2026-11-30 | x |\n| 7 |", r.content)

    def test_a_list_with_a_few_dated_items_is_not_a_log(self):
        c = "- dawn fog\n- snow (2026-12-09)\n- rain\n- 2026-01-01 night\n- wind\n"
        self.assertEqual(N.detect_dated_lists(c, path="n.md"), [])

    def test_dated_lists_reports_direction(self):
        self.assertEqual(dated_lists("- 2026-12-04 a\n- 2026-11-01 b\n- 2026-10-01 c\n".split("\n"))[0]["order"],
                         "newest_first")


if __name__ == "__main__":
    unittest.main()
