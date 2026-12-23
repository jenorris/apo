"""Type discovery (0.43): shapes forming into types, drift, inferred profiles,
the draft contract, path builtins in templates, and the invalid-YAML auto-fix."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import yaml

from apo_engine.ext.okf import type_profiles as TP
from apo_engine.ext.lint import note_lint as N
from apo_engine import embeddings
from apo_engine.list_items import computed_values, render_template
from apo_engine.ext.okf.contract import clear_contract_cache
from apo_engine.ext.okf.type_discovery import discover_types

CONTRACT = """okf_version: "0.1"
default_enforcement: soft
path_rules:
  - match: "changelog/*.md"
    okf_type: Journal
  - match: "services/**/*.md"
    okf_type: Service
default_okf_type: Note
"""


def fm(**kv) -> str:
    return "---\n" + "".join(f"{k}: {v}\n" for k, v in kv.items()) + "---\n"


class VaultCase(unittest.TestCase):
    contract = CONTRACT

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "system" / "contracts").mkdir(parents=True)
        (self.root / "system" / "contracts" / "okf-contract.schema.yaml").write_text(self.contract)
        clear_contract_cache()

    def tearDown(self):
        clear_contract_cache()
        self.tmp.cleanup()

    def put(self, rel: str, text: str) -> None:
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def run_types(self) -> dict:
        r = discover_types(self.root, "t")
        self.assertTrue(r["ok"])
        return r

    def flaws(self, r: dict, code: str) -> list[dict]:
        return [f for f in r["flaws"] if f["code"] == code]

    def journal(self, n: int, **extra) -> None:
        for i in range(1, n + 1):
            self.put(f"changelog/2026-12-0{i}-entry-{i}.md",
                     fm(okf_type="Journal", description="d", timestamp="2026-12-01T00:00:00Z", **extra)
                     + f"\n# Entry {i}\n")


class CandidateTest(VaultCase):
    def test_untyped_folder_is_a_candidate_with_placeholder_and_dry_run(self):
        for i in range(4):
            self.put(f"prompts/p{i}.md", fm(title=f"P{i}", aspect_ratio='"3:2"', model="Krea") + "\nprompt\n")
        r = self.run_types()
        (c,) = self.flaws(r, "type.candidate")
        self.assertIn("4 untyped notes in prompts/", c["message"])
        self.assertIn("Proposed1 is a placeholder", c["message"])
        self.assertEqual(r["candidates"][0]["glob"], "prompts/*.md")
        self.assertEqual(r["candidates"][0]["profile"]["required_fields"], ["aspect_ratio", "model"])
        draft = yaml.safe_load(r["draft_contract"])
        self.assertEqual(draft["path_rules"][-1]["match"], "prompts/*.md")
        self.assertEqual(r["dry_run"]["retyped"], 4)
        self.assertEqual(r["dry_run"]["retyped_by"][0]["to"], "Proposed1")

    def test_two_untyped_notes_are_not_a_type(self):
        for i in range(2):
            self.put(f"prompts/p{i}.md", fm(title="P", aspect_ratio="x") + "\nprompt\n")
        self.assertEqual(self.flaws(self.run_types(), "type.candidate"), [])

    def test_typed_shape_is_not_a_candidate(self):
        for i in range(5):
            self.put(f"services/s{i}.md", fm(okf_type="Service", created="2026-01-01", owner="me")
                     + "\n## Ports\n\n## Health\n")
        self.assertEqual(self.flaws(self.run_types(), "type.candidate"), [])

    def test_shape_with_mixed_types_across_folders(self):
        for i in range(6):  # ordinary notes, so hosts/installs set the shape apart
            self.put(f"misc/m{i}.md", fm(okf_type="Misc", title="m") + "\nx\n")
        for i, t in enumerate(["Alpha", "Beta", "Gamma", "Alpha"]):
            self.put(f"f{i}/n{i}.md", fm(okf_type=t, hosts="a", installs="b") + "\n## Install\n\n## Check\n")
        (c,) = self.flaws(self.run_types(), "type.candidate")
        self.assertIn("several types", c["message"])
        self.assertIn("where should they live", c["message"])


class McpPagingTest(VaultCase):
    def test_types_reply_is_paged_and_lean_by_default(self):
        from apo_engine.ext.okf.type_discovery import page_types_report as _page_types_report

        rep = {"ok": True, "flaws": [{"code": "x", "i": i} for i in range(7)], "counts_by_code": {"x": 7},
               "draft_contract": "okf_version: 0.1\n", "type_profiles": {"A": {}}}
        out = _page_types_report(dict(rep), limit=3, offset=0, full=False)
        self.assertEqual([f["i"] for f in out["flaws"]], [0, 1, 2])
        self.assertEqual(out["flaws_total"], 7)
        self.assertEqual(out["next_offset"], 3)
        self.assertIsNone(out["draft_contract"])
        self.assertIn("full=true", out["tip"])
        out = _page_types_report(dict(rep), limit=None, offset=0, full=True)
        self.assertEqual(len(out["flaws"]), 7)
        self.assertNotIn("next_offset", out)
        self.assertTrue(out["draft_contract"])


class DriftTest(VaultCase):
    def test_spelling_variants_recommend_the_proper_noun(self):
        self.journal(3, type="changelog")
        self.put("changelog/2026-12-09-x.md", fm(okf_type="Journal", type="Changelog") + "\n# X\n")
        r = self.run_types()
        (f,) = self.flaws(r, "type.spelling")
        self.assertEqual(f["evidence"]["variants"], {"changelog": 3, "Changelog": 1})
        self.assertEqual(f["evidence"]["recommended"], "Changelog")
        self.assertIn("use Changelog", f["message"])
        # The legacy `type` field is never case-flagged: legacy_type_map keys it.
        self.assertEqual(self.flaws(r, "type.case"), [])

    def test_lowercase_type_is_one_flaw_per_value(self):
        for i in range(3):
            self.put(f"log/2026-12-0{i + 1}-x.md", fm(okf_type="changelog") + "\n# X\n")
        r = self.run_types()
        (case,) = self.flaws(r, "type.case")  # one per value, not one per note
        self.assertEqual(case["evidence"]["notes"], 3)
        self.assertEqual(case["evidence"]["proper"], "Changelog")
        self.assertEqual(case["remediation"], "human")
        self.assertFalse(case.get("suggested_op"))

    def test_capitalized_types_are_not_flagged(self):
        self.journal(3, type="Changelog")
        r = self.run_types()
        self.assertEqual(self.flaws(r, "type.case") + self.flaws(r, "type.spelling"), [])

    def test_legacy_type_mismatch_grouped(self):
        self.journal(3, type="changelog")
        (f,) = self.flaws(self.run_types(), "type.legacy_mismatch")
        self.assertEqual(f["evidence"]["count"], 3)
        self.assertIn("decide whether type should mirror okf_type", f["message"])

    def test_off_rule_note_that_fits_its_folder_is_retyped(self):
        self.journal(3)
        self.put("changelog/2026-12-08-odd.md", fm(okf_type="System", description="d") + "\n# Odd\n")
        (f,) = self.flaws(self.run_types(), "type.off_rule")
        self.assertEqual(f["suggested_op"]["frontmatter_patch"], {"okf_type": "Journal"})

    def test_off_rule_note_that_fits_elsewhere_gets_a_move_with_link_count(self):
        for i in range(3):
            self.put(f"services/svc-{i}.md", fm(okf_type="Service", ports="1") + "\n# S\n")
        self.journal(3)
        self.put("changelog/wrong-place.md", fm(okf_type="Service", ports="2") + "\n# W\n")
        self.put("changelog/2026-12-08-links.md", fm(okf_type="Journal") +
                 "\nsee [[changelog/wrong-place]] and [[wrong-place]] and [x](changelog/wrong-place.md)\n")
        r = self.run_types()
        (f,) = self.flaws(r, "type.off_rule")
        self.assertEqual(f["suggested_op"]["tool"], "move_note")
        self.assertEqual(f["suggested_op"]["dst"], "services/wrong-place.md")
        self.assertEqual(f["evidence"]["links"], {"break": 2, "survive": 1})

    def test_off_rule_with_no_fit_asks(self):
        self.journal(3)
        self.put("changelog/misc-thing.md", fm(okf_type="Gadget", color="red") + "\n# M\n")
        (f,) = self.flaws(self.run_types(), "type.off_rule")
        self.assertNotIn("suggested_op", f)
        self.assertIn("retype or move it?", f["message"])

    def test_date_keys_that_never_meet_are_synonyms_but_write_time_is_not(self):
        for i in range(1, 3):
            self.put(f"changelog/2026-12-0{i}-a.md", fm(okf_type="Journal", created=f"2026-12-0{i}") + "\n# A\n")
        for i in range(3, 5):
            self.put(f"changelog/2026-12-0{i}-b.md", fm(okf_type="Journal", date=f"2026-12-0{i}") + "\n# B\n")
        (f,) = self.flaws(self.run_types(), "field.synonym")
        self.assertEqual(set(f["evidence"]["keys"]), {"created", "date"})

    def test_keys_that_appear_together_are_not_synonyms(self):
        for i in range(1, 4):
            self.put(f"changelog/2026-12-0{i}-a.md",
                     fm(okf_type="Journal", created="2026-12-01", checked_at="2026-12-02") + "\n# A\n")
        self.assertEqual(self.flaws(self.run_types(), "field.synonym"), [])


class ProfileTest(VaultCase):
    contract = 'okf_version: "0.1"\ndefault_enforcement: "off"\n'

    def lora(self, rel: str, title: str | None = None) -> None:
        stem = rel.rsplit("/", 1)[-1]
        self.put(f"loras/{rel}.md", fm(okf_type="lora", lora=rel, title=title or stem,
                                       metadata=f"/m/loras/{rel}.metadata.json") + "\n## Activate\n")

    def test_path_derived_fields_found_and_drafted(self):
        for rel in ["Krea2/alpha", "Krea2/beta", "Krea2/Char/gamma", "Krea2/delta"]:
            self.lora(rel)
        r = self.run_types()
        got = {c["field"]: c for c in r["type_profiles"]["lora"]["computed"]}
        self.assertEqual(got["lora"]["template"], "{_path|strip:loras/}")
        self.assertEqual(got["metadata"]["template"], "/m/{_path}.metadata.json")
        self.assertTrue(got["title"]["hand_written"])
        comp = yaml.safe_load(r["draft_contract"])["type_profiles"]["lora"]["computed"]
        self.assertEqual(set(comp), {"lora", "metadata"})

    def test_one_exception_tolerated_from_six_notes_and_listed(self):
        for i in range(6):
            self.lora(f"Krea2/note{i}")
        self.lora("Krea2/odd", title="Something else")
        got = {c["field"]: c for c in self.run_types()["type_profiles"]["lora"]["computed"]}
        self.assertEqual(got["title"]["exceptions"], ["loras/Krea2/odd.md"])
        self.assertEqual((got["title"]["matches"], got["title"]["of"]), (6, 7))

    def test_two_exceptions_in_seven_is_not_a_pattern(self):
        for i in range(5):
            self.lora(f"Krea2/note{i}")
        self.lora("Krea2/odd", title="Else")
        self.lora("Krea2/odd2", title="Other")
        got = {c["field"] for c in self.run_types()["type_profiles"]["lora"]["computed"]}
        self.assertNotIn("title", got)

    def test_sparse_computed_field_reported_not_drafted(self):
        self.journal(5)
        for i in range(1, 4):
            self.put(f"changelog/2026-11-1{i}-d.md", fm(okf_type="Journal", date=f"2026-11-1{i}") + "\n# D\n")
        r = self.run_types()
        (f,) = [f for f in self.flaws(r, "type.computed_field") if f["evidence"]["field"] == "date"]
        self.assertIn("not drafted", f["message"])
        prof = (yaml.safe_load(r["draft_contract"]).get("type_profiles") or {}).get("Journal") or {}
        self.assertNotIn("date", prof.get("computed") or {})

    def test_dated_lists_direction_inferred_against_default(self):
        log = "\n## Log\n\n- 2026-12-03 c\n- 2026-12-02 b\n- 2026-12-01 a\n"
        for i in range(3):
            self.put(f"logs/l{i}.md", fm(okf_type="Log") + log)
        r = self.run_types()
        (f,) = self.flaws(r, "type.dated_lists")
        self.assertEqual(f["evidence"]["order"], "newest_first")
        self.assertEqual(yaml.safe_load(r["draft_contract"])["type_profiles"]["Log"]["dated_lists"], "newest_first")

    def test_report_writes_nothing(self):
        for i in range(4):
            self.put(f"prompts/p{i}.md", fm(title=f"P{i}", model="K") + "\nprompt\n")
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.run_types()
        after = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(before, after)


class PathBuiltinsTest(unittest.TestCase):
    def test_builtins_and_filters(self):
        v = computed_values({}, {"a": "{_path|strip:loras/}", "b": "{_stem}", "c": "{_stem|date}", "d": "{_dir}"},
                            "loras/Krea2/2026-12-04-x.md")
        self.assertEqual(v, {"a": "Krea2/2026-12-04-x", "b": "2026-12-04-x", "c": "2026-12-04", "d": "loras/Krea2"})

    def test_builtins_absent_without_a_path(self):
        self.assertEqual(render_template("<{_stem}>[ ({_stem})]", {}), "<>")

    def test_apply_computed_uses_the_note_path(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "system" / "contracts").mkdir(parents=True)
            (root / "system" / "contracts" / "okf-contract.schema.yaml").write_text(
                'okf_version: "0.1"\ndefault_enforcement: "off"\ntype_profiles:\n  lora:\n'
                '    computed:\n      lora: "{_path|strip:loras/}"\n')
            clear_contract_cache()
            try:
                out, changes = TP.apply_computed(root, "---\nokf_type: lora\nlora: wrong\n---\n\nx\n",
                                                 "loras/Krea2/foo.md")
            finally:
                clear_contract_cache()
        self.assertIn("lora: Krea2/foo", out)
        self.assertTrue(changes)


class InvalidYamlFixTest(unittest.TestCase):
    def test_colon_in_title_is_quoted(self):
        c = "---\ntitle: Apo 0.25: shipped\nokf_type: Journal\n---\n\n# x\n"
        out = N.apply_invalid_yaml_fix(c)
        self.assertEqual(yaml.safe_load(out.split("---")[1])["title"], "Apo 0.25: shipped")
        self.assertIn('title: "Apo 0.25: shipped"', out)
        self.assertTrue(out.endswith("\n# x\n"))

    def test_value_with_quotes_and_backslash_reads_back(self):
        c = '---\ntitle: a "b": c\\d\n---\n'
        out = N.apply_invalid_yaml_fix(c)
        self.assertEqual(yaml.safe_load(out.split("---")[1])["title"], 'a "b": c\\d')

    def test_valid_frontmatter_untouched(self):
        c = "---\ntitle: fine\n---\nbody: with colon\n"
        self.assertEqual(N.apply_invalid_yaml_fix(c), c)

    def test_other_yaml_errors_left_and_flagged_for_a_person(self):
        c = "---\ntitle: [unclosed\n---\n"
        self.assertEqual(N.apply_invalid_yaml_fix(c), c)
        (f,) = N.detect_invalid_yaml(c, path="a.md")
        self.assertEqual(f.remediation, "human")

    def test_fix_runs_on_write(self):
        out, flaws = N.apply_auto_fixes("---\ntitle: A: b\n---\n\nx\n", path="a.md")
        self.assertIn('title: "A: b"', out)
        self.assertIn("frontmatter.invalid_yaml", [f["code"] for f in flaws])


if __name__ == "__main__":
    unittest.main()


class InvalidYamlOnPatchTest(unittest.TestCase):
    """A field op on a note whose title holds ': ' works, and the title comes back quoted."""

    def setUp(self):
        import hashlib
        import re
        from unittest import mock

        from apo_engine import config, core

        def fake_embed(texts, **kw):
            out = []
            for t in texts:
                v = [0.0] * 16
                for tok in re.findall(r"\w+", t.lower()):
                    v[int(hashlib.md5(tok.encode()).hexdigest(), 16) % 16] += 1.0
                out.append(v)
            return out

        self.tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self.tmp.name) / "vault"
        self.vault.mkdir()
        (self.vault / "runbook.md").write_text("---\ntitle: Second NVMe: migration\nstatus: open\n---\n\n# R\n")
        self._patches = [
            mock.patch.object(config, "NOTES_ROOT", self.vault),
            mock.patch.object(config, "INDEX_PATH", Path(self.tmp.name) / "index.db"),
            mock.patch.object(config, "COLLECTION", "types_yaml"),
            mock.patch.object(embeddings, "embed", fake_embed),
            mock.patch.object(embeddings, "query_embed", lambda q: fake_embed([q])[0]),
        ]
        for p in self._patches:
            p.start()
        core.index_vault(rebuild=True, verbose=False)
        self.core = core

    def tearDown(self):
        for p in self._patches:
            p.stop()
        self.core.writer_close()
        self.core.reader_close()
        self.tmp.cleanup()

    def test_set_field_on_broken_frontmatter(self):
        from apo_engine import ops

        out = ops.patch_note("runbook.md", [{"op": "set_field", "field": "status", "value": "done"}])
        self.assertTrue(out.get("ok"), out)
        text = (self.vault / "runbook.md").read_text()
        data = yaml.safe_load(text.split("---")[1])
        self.assertEqual(data["title"], "Second NVMe: migration")
        self.assertEqual(data["status"], "done")
