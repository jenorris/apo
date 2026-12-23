"""Tests for note_lint detectors and write-path flaws[] dual-emit."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from apo_engine.ext import okf
from apo_engine.ext.lint import note_lint


_MINI_CONTRACT = """
okf_contract_version: "1"
default_okf_type: Note
default_enforcement: soft
core_required: [okf_type, description, timestamp]
type_field: okf_type
path_rules:
  - match: "areas/threads/**"
    okf_type: Thread
    enforcement: soft
  - match: "projects/**/index.md"
    class: reserved
"""


class NoteLintUnitTests(unittest.TestCase):
    def test_trailing_ws_detect_and_fix(self):
        raw = "hello \nworld\t\n"
        found = note_lint.detect_trailing_ws(raw, path="a.md")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].code, "format.trailing_ws")
        fixed, flaws = note_lint.apply_auto_fixes(raw, path="a.md")
        self.assertEqual(fixed, "hello\nworld\n")
        self.assertEqual(flaws[0]["status"], "fixed")

    def test_flaws_from_okf_soft(self):
        r = okf.OkfResult(
            content="x",
            warnings=["missing description (expected non-empty)"],
            violations=[{"field": "description", "expected": "non-empty"}],
            enforcement="soft",
            ok=True,
        )
        flaws = note_lint.flaws_from_okf(r, path="areas/threads/t.md", vault="work")
        self.assertEqual(len(flaws), 1)
        self.assertEqual(flaws[0]["code"], "okf.missing_field")
        self.assertEqual(flaws[0]["remediation"], "llm")
        self.assertEqual(
            flaws[0]["suggested_op"],
            {"tool": "edit_note", "path": "areas/threads/t.md", "needs": {"frontmatter_patch": ["description"]}},
        )

    def test_broken_and_ambiguous_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "areas").mkdir()
            (root / "areas" / "one.md").write_text("# One\n", encoding="utf-8")
            (root / "projects").mkdir()
            (root / "projects" / "one.md").write_text("# Also One\n", encoding="utf-8")
            (root / "areas" / "src.md").write_text(
                "See [[missing-note]] and [[one]].\n", encoding="utf-8"
            )
            content = (root / "areas" / "src.md").read_text(encoding="utf-8")
            flaws = note_lint.detect_broken_links(
                content, path="areas/src.md", vault_root=root
            )
            codes = {f.code for f in flaws}
            self.assertIn("link.broken", codes)
            self.assertIn("link.ambiguous", codes)

    def test_cross_vault_links(self):
        with tempfile.TemporaryDirectory() as tmp_a, tempfile.TemporaryDirectory() as tmp_b:
            root_a = Path(tmp_a)
            root_b = Path(tmp_b)
            (root_b / "areas").mkdir()
            (root_b / "areas" / "target.md").write_text("# Target\n", encoding="utf-8")
            (root_a / "src.md").write_text(
                "See [[other:areas/target]] and [[other:areas/missing]] "
                "and [[ghost:areas/x]].\n",
                encoding="utf-8",
            )
            content = (root_a / "src.md").read_text(encoding="utf-8")
            flaws = note_lint.detect_broken_links(
                content,
                path="src.md",
                vault_root=root_a,
                vault_roots={"other": root_b},
            )
            by_code = {}
            for f in flaws:
                by_code.setdefault(f.code, []).append(f)
            # target resolves cleanly -> no flaw for it
            targets = {f.evidence["target"] for f in flaws}
            self.assertNotIn("other:areas/target", targets)
            self.assertIn("other:areas/missing", targets)
            self.assertEqual(by_code.get("link.broken", [None])[0].evidence["target"], "other:areas/missing")
            self.assertIn("link.unknown_vault", by_code)
            self.assertEqual(by_code["link.unknown_vault"][0].evidence["unknown_vault"], "ghost")

    def test_skill_reference_detection(self):
        content = (
            "Hand off to Cato via a card. Memory ops: see the `lyra-memory-ops` skill. "
            "Vault reads go through the `vault-note-maintenance` skill.\n"
        )
        # No known_skills supplied -> opt-out, no flaws at all.
        self.assertEqual(
            note_lint.detect_skill_references(content, path="a.md", known_skills=None),
            [],
        )
        flaws = note_lint.detect_skill_references(
            content, path="a.md", known_skills=["vault-note-maintenance"]
        )
        self.assertEqual(len(flaws), 1)
        self.assertEqual(flaws[0].code, "link.unknown_skill")
        self.assertEqual(flaws[0].evidence["name"], "lyra-memory-ops")

    def test_skill_reference_bare_the_form(self):
        content = "See the phantom-skill skill for details.\n"
        flaws = note_lint.detect_skill_references(
            content, path="a.md", known_skills=["real-skill"]
        )
        self.assertEqual(len(flaws), 1)
        self.assertEqual(flaws[0].evidence["name"], "phantom-skill")


class ReadContractCrossCheckTest(unittest.TestCase):
    """vault-level okf_type cross-check between okf-contract and read-contract.

    Resolves open question 4 from projects/apo-pkb/read-contract-consumer-side.md
    (atlas, via the apo MCP): flag read-contract okf_type refs absent from okf
    path_rules, and the reverse.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        cdir = self.root / "system" / "contracts"
        cdir.mkdir(parents=True)
        (cdir / "okf-contract.schema.yaml").write_text(
            "okf_contract_version: '1'\n"
            "path_rules:\n"
            "  - match: areas/threads/**\n"
            "    okf_type: Thread\n"
            "  - match: areas/goals/**\n"
            "    okf_type: Goal\n",
            encoding="utf-8",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_no_read_contract_is_noop(self):
        flaws = note_lint.detect_read_contract_type_mismatches(self.root, vault="v")
        self.assertEqual(flaws, [])

    def test_no_okf_contract_is_noop(self):
        for f in self.root.glob("system/contracts/okf-contract*"):
            f.unlink()
        (self.root / "system" / "contracts" / "read-contract.schema.yaml").write_text(
            "type_authority:\n  Thread: {authority: operational}\n", encoding="utf-8"
        )
        flaws = note_lint.detect_read_contract_type_mismatches(self.root, vault="v")
        self.assertEqual(flaws, [])

    def test_flags_both_directions(self):
        (self.root / "system" / "contracts" / "read-contract.schema.yaml").write_text(
            "type_authority:\n"
            "  Thread: {authority: operational}\n"
            "  Obligation: {authority: source_of_truth}\n",
            encoding="utf-8",
        )
        flaws = note_lint.detect_read_contract_type_mismatches(self.root, vault="v")
        by_code = {}
        for f in flaws:
            by_code.setdefault(f.code, []).append(f.evidence.get("okf_type"))
        # Obligation: named in read-contract, absent from okf path_rules.
        self.assertIn("Obligation", by_code.get("read_contract.unknown_okf_type", []))
        # Goal: in okf path_rules, no read-contract type_authority/lifecycle_read entry.
        self.assertIn("Goal", by_code.get("read_contract.missing_type_authority", []))
        # Thread: present on both sides -> no flaw either direction.
        self.assertNotIn("Thread", by_code.get("read_contract.unknown_okf_type", []))
        self.assertNotIn("Thread", by_code.get("read_contract.missing_type_authority", []))

    def test_purposes_and_traversals_also_checked(self):
        (self.root / "system" / "contracts" / "read-contract.schema.yaml").write_text(
            "purposes:\n"
            "  action_items:\n"
            "    entry: {okf_type: Thread}\n"
            "    read_order: [Thread, Task]\n"
            "traversals:\n"
            "  - {from: Thread, to: Task, via: related}\n",
            encoding="utf-8",
        )
        flaws = note_lint.detect_read_contract_type_mismatches(self.root, vault="v")
        unknown = {f.evidence.get("okf_type") for f in flaws if f.code == "read_contract.unknown_okf_type"}
        self.assertIn("Task", unknown)
        self.assertNotIn("Thread", unknown)


class FlawsWriteIntegration(unittest.TestCase):
    def setUp(self):
        okf.clear_contract_cache()
        self._env = {}
        for key in (
            "APO_OKF_CONTRACT",
            "APO_OKF_ENFORCEMENT",
            "APO_NOTES_ROOT",
            "APO_RUNTIME_COLLECTION",
            "APO_INDEX",
            "APO_VAULTS",
            "APO_COLLECTION_ROOT",
            "APO_VAULT_PATHS",
            "APO_DEFAULT_VAULT",
        ):
            self._env[key] = os.environ.pop(key, None)
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        profile = self.root / "system" / "contracts" / "okf-contract.schema.yaml"
        profile.parent.mkdir(parents=True)
        profile.write_text(_MINI_CONTRACT, encoding="utf-8")
        usage = self.root / "system" / "contracts" / "usage-contract.schema.yaml"
        usage.write_text(
            "usage_contract_version: '0.1'\nvault_id: testvault\n"
            "frontmatter_floor: [title]\n"
            "layout:\n  areas: threads\n  projects: work\n  system: contracts\n"
            "contribution:\n  dialect: gfm\n  features:\n    callouts: never\n",
            encoding="utf-8",
        )

        from apo_engine import config as apo_config
        from apo_engine import ops

        self._cfg = {
            k: getattr(apo_config, k) for k in ("NOTES_ROOT", "INDEX_PATH", "COLLECTION")
        }
        apo_config.NOTES_ROOT = self.root.resolve()
        apo_config.INDEX_PATH = (self.root / "index.db").resolve()
        apo_config.COLLECTION = "note_lint_test"
        self.ops = ops
        # Clear binding cache if any
        if hasattr(ops, "_bindings_cache"):
            try:
                ops._bindings_cache = None  # type: ignore[attr-defined]
            except Exception:
                pass

    def tearDown(self):
        okf.clear_contract_cache()
        from apo_engine import config as apo_config

        for k, val in self._cfg.items():
            setattr(apo_config, k, val)
        self.tmp.cleanup()
        for key, val in self._env.items():
            if val is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = val

    def test_write_note_soft_okf_dual_emit_and_trailing_ws(self):
        # Missing description after stamp may still warn; trailing WS auto-fixed.
        out = self.ops.write_note(
            "areas/threads/foo.md",
            "---\ntitle: Foo\n---\n\n# Foo  \n\nbody\n",
        )
        self.assertTrue(out["ok"], out)
        written = (self.root / "areas/threads/foo.md").read_text(encoding="utf-8")
        self.assertNotIn("Foo  \n", written)
        flaws = out.get("flaws") or []
        codes = {f.get("code") for f in flaws}
        # trailing ws should be fixed
        self.assertTrue(
            any(f.get("code") == "format.trailing_ws" and f.get("status") == "fixed" for f in flaws)
            or "format.trailing_ws" not in codes
            or any(f.get("status") == "fixed" for f in flaws),
            flaws,
        )
        # Soft OKF dual-emit: warnings may remain; flaws for soft misses when present
        if out.get("warnings"):
            self.assertTrue(any(f.get("code", "").startswith("okf.") for f in flaws), flaws)

    def test_vault_lint_includes_links(self):
        (self.root / "areas" / "threads").mkdir(parents=True, exist_ok=True)
        (self.root / "areas" / "threads" / "a.md").write_text(
            "---\ntitle: A\nokf_type: Thread\ndescription: d\ntimestamp: "
            '"2026-08-15T00:00:00Z"\n---\n\nSee [[nope]].\n',
            encoding="utf-8",
        )
        out = self.ops.vault_op("lint", folder="areas/threads", limit=50)
        self.assertTrue(out["ok"], out)
        codes = {f.get("code") for f in (out.get("flaws") or [])}
        self.assertIn("link.broken", codes)

    def test_vault_lint_read_contract_cross_check(self):
        (self.root / "system" / "contracts" / "read-contract.schema.yaml").write_text(
            "type_authority:\n"
            "  Thread: {authority: operational}\n"
            "  Obligation: {authority: source_of_truth}\n",
            encoding="utf-8",
        )
        out = self.ops.vault_op("lint", limit=50)
        self.assertTrue(out["ok"], out)
        codes = {f.get("code") for f in (out.get("flaws") or [])}
        self.assertIn("read_contract.unknown_okf_type", codes)
        unknown = [
            f for f in out.get("flaws") or [] if f.get("code") == "read_contract.unknown_okf_type"
        ]
        self.assertEqual(unknown[0]["evidence"]["okf_type"], "Obligation")

    def test_vault_lint_no_read_contract_unaffected(self):
        """Regression: a vault with no read-contract file lints exactly as before —
        no read_contract.* codes ever appear."""
        out = self.ops.vault_op("lint", limit=50)
        self.assertTrue(out["ok"], out)
        codes = {f.get("code") for f in (out.get("flaws") or [])}
        self.assertFalse(any(c.startswith("read_contract.") for c in codes))

    def test_vault_lint_fix_requires_confirm(self):
        path = self.root / "areas" / "threads" / "spacing.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = "---\ntitle: S\n---\n# H\nbody   \n"
        path.write_text(raw, encoding="utf-8")
        out = self.ops.vault_op("lint", fix=True, confirm=True, limit=50)
        self.assertEqual(out["error"], "moved_to_admin", out)  # vault is read-only
        self.assertEqual(path.read_text(encoding="utf-8"), raw)
        out = self.ops.vault_op("lint", fix=True, limit=50, _route="admin")
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["error"], "confirm_required")
        self.assertGreaterEqual(out["files"], 1)
        self.assertEqual(path.read_text(encoding="utf-8"), raw)
        out = self.ops.vault_op("lint", fix=True, confirm=True, limit=50, _route="admin")
        self.assertTrue(out["ok"], out)
        self.assertNotIn("deprecated", out)
        self.assertEqual(path.read_text(encoding="utf-8"), "---\ntitle: S\n---\n# H\n\nbody\n")

    def test_read_note_lint_opt_in(self):
        path = "areas/threads/lintme.md"
        (self.root / "areas" / "threads").mkdir(parents=True, exist_ok=True)
        (self.root / path).write_text(
            "---\ntitle: X\nokf_type: Thread\ndescription: d\ntimestamp: "
            '"2026-08-15T00:00:00Z"\n---\n\n> [!note] bad\n\n',
            encoding="utf-8",
        )
        out = self.ops.read_note(path, lint=True)
        self.assertTrue(out["ok"], out)
        codes = {f.get("code") for f in (out.get("flaws") or [])}
        self.assertIn("usage.dialect_feature", codes)


if __name__ == "__main__":
    unittest.main()


class BlockSpacingTest(unittest.TestCase):
    fix = staticmethod(note_lint.apply_block_spacing_fix)

    def test_blank_line_around_headings(self):
        self.assertEqual(self.fix("# T\nintro\n## A\ntext\n"), "# T\n\nintro\n\n## A\n\ntext\n")

    def test_blank_runs_collapse_and_eof_blanks_drop(self):
        self.assertEqual(self.fix("a\n\n\n\nb\n\n\n"), "a\n\nb\n")

    def test_tight_paragraph_then_list_is_left_alone(self):
        doc = "Steps:\n- one\n- two\n"
        self.assertEqual(self.fix(doc), doc)

    def test_fenced_code_is_content(self):
        doc = "## A\n\n```sh\n# not a heading\n\n\necho hi\n```\n"
        self.assertEqual(self.fix(doc), doc)

    def test_unclosed_fence_keeps_trailing_blanks(self):
        doc = "~~~\ncode\n\n\n"
        self.assertEqual(self.fix(doc), doc)

    def test_indented_code_blank_runs_kept(self):
        doc = "text\n\n    line one\n\n\n    line two\n"
        self.assertEqual(self.fix(doc), doc)

    def test_frontmatter_untouched_and_tags_are_not_headings(self):
        doc = "---\ntitle: x\n\n\nnote: y\n---\n\n#tag at line start\nmore\n"
        self.assertEqual(self.fix(doc), doc)

    def test_heading_at_body_start_needs_no_blank_before(self):
        self.assertEqual(self.fix("---\nt: 1\n---\n# T\nx\n"), "---\nt: 1\n---\n# T\n\nx\n")

    def test_idempotent_and_final_newline_left_to_trailing_ws(self):
        once = self.fix("# T\nx")
        self.assertEqual(once, "# T\n\nx")
        self.assertEqual(self.fix(once), once)

    def test_only_markdown_paths_are_flagged(self):
        bad = "# T\nx\n"
        self.assertTrue(note_lint.detect_block_spacing(bad, path="n.md"))
        self.assertFalse(note_lint.detect_block_spacing(bad, path="n.yaml"))

    def test_auto_fix_applies_both_rules(self):
        text, flaws = note_lint.apply_auto_fixes("# T  \nx", path="n.md")
        self.assertEqual(text, "# T\n\nx\n")
        self.assertEqual({f["code"] for f in flaws}, {"format.trailing_ws", "format.block_spacing"})
        self.assertTrue(all(f.get("status") == "fixed" for f in flaws))
class VerbatimBlocksTest(unittest.TestCase):
    """Write-time fixers leave code, HTML, math and hard breaks as written."""

    def test_hard_break_kept_paragraph_end_stripped(self):
        raw = "line one  \nline two  \n\nnext\n"
        fixed = note_lint.apply_trailing_ws_fix(raw)
        self.assertEqual(fixed, "line one  \nline two\n\nnext\n")
        self.assertEqual(note_lint.apply_trailing_ws_fix(fixed), fixed)
        self.assertFalse(note_lint.detect_trailing_ws(fixed, path="a.md"))

    def test_fenced_code_trailing_ws_kept(self):
        raw = "x\n\n```\ncode   \n```\n"
        self.assertEqual(note_lint.apply_trailing_ws_fix(raw), raw)

    def test_hash_lines_in_html_comment_are_not_headings(self):
        raw = "Intro.\n<!--\n# not a heading\n\n\n## nor this\n-->\nAfter.\n"
        self.assertEqual(note_lint.apply_block_spacing_fix(raw), raw)

    def test_hash_lines_in_html_block_are_not_headings(self):
        raw = "Intro.\n\n<div>\n# not a heading\n</div>\n\nAfter.\n"
        self.assertEqual(note_lint.apply_block_spacing_fix(raw), raw)

    def test_display_math_left_alone(self):
        raw = "Intro.\n\n$$\n# x  \ny\n$$\n\nAfter.\n"
        self.assertEqual(note_lint.apply_block_spacing_fix(raw), raw)
        self.assertEqual(note_lint.apply_trailing_ws_fix(raw), raw)

    def test_inline_math_does_not_mask_the_note(self):
        raw = "$$E=mc^2$$ is famous.\n\ntext   \n# H\nmore\n"
        self.assertEqual(note_lint.apply_block_spacing_fix(note_lint.apply_trailing_ws_fix(raw)),
                         "$$E=mc^2$$ is famous.\n\ntext\n\n# H\n\nmore\n")

    def test_html_in_list_item_ends_with_the_item(self):
        raw = "- a\n  <p>x</p>\n- b\n# H\ntext\n"
        self.assertEqual(note_lint.apply_block_spacing_fix(raw), "- a\n  <p>x</p>\n- b\n\n# H\n\ntext\n")

    def test_fixers_converge_in_one_pass(self):
        for raw in ("para  \n# H\ntext\n", "- a  \n- b\n", "---\ntitle: x  \n---\nbody\n"):
            once, _ = note_lint.apply_auto_fixes(raw, path="n.md")
            twice, flaws = note_lint.apply_auto_fixes(once, path="n.md")
            self.assertEqual(once, twice, raw)
            self.assertEqual([f for f in flaws if f.get("status") == "fixed"], [], raw)

    def test_real_headings_still_spaced(self):
        raw = "Intro.\n<!-- c -->\n# H\nbody\n"
        self.assertEqual(note_lint.apply_block_spacing_fix(raw), "Intro.\n<!-- c -->\n\n# H\n\nbody\n")


class EscapedPipeWikiTargetTest(unittest.TestCase):
    def test_table_row_escaped_pipe_target_has_no_backslash(self):
        got = note_lint._wiki_targets("| x | [[areas/a/b\\|Title]] |\n[[c#H\\|t]]\n")
        self.assertEqual(got, [("areas/a/b", 1), ("c", 2)])
