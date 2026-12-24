"""D24 S3: lint (library scribe, archival, skill contract) is an extension; off means off."""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest import mock

from apo_engine import config, ops, ops_admin, ops_guard
from apo_engine import extensions as ex

UNTIDY = "---\ntitle: Untidy\n---\n\n# Untidy   \n\nTrailing spaces.   \n"


def _with(selection: str):
    ex.reset()
    with mock.patch.dict(os.environ, {ex.ENV: selection}):
        return ex.registry()


class LintOffTest(unittest.TestCase):
    def tearDown(self):
        ex.reset()

    def test_write_text_is_untouched_without_lint(self):
        _with("none")
        text, flaws = ops_guard._prepare_write_content(UNTIDY, path="n.md", vault="")
        self.assertEqual(text, UNTIDY)
        self.assertEqual(flaws, [])

    def test_lint_auto_fixes_and_reports(self):
        _with("lint")
        text, flaws = ops_guard._prepare_write_content(UNTIDY, path="n.md", vault="")
        self.assertNotEqual(text, UNTIDY)
        self.assertTrue(any(f.get("status") == "fixed" for f in flaws))

    def test_vault_lint_and_lint_fix_refuse_without_lint(self):
        _with("none")
        out = ops.vault_op("lint")
        self.assertEqual((out["error"], out["extension"]), ("extension_disabled", "lint"))
        out = ops.vault_op("lint", fix=True, confirm=True, _route="admin")
        self.assertEqual((out["error"], out["extension"]), ("extension_disabled", "lint"))

    def test_read_lint_true_warns_without_lint(self):
        root = Path(config.NOTES_ROOT)
        root.mkdir(parents=True, exist_ok=True)
        (root / "s3-read.md").write_text("---\ntitle: R\n---\n\n# R\n", encoding="utf-8")
        _with("none")
        out = ops.read_note("s3-read.md", lint=True)
        self.assertTrue(out["ok"], out)
        self.assertNotIn("flaws", out)
        self.assertIn("lint=true needs the lint extension", out.get("warning", ""))

    def test_core_frontmatter_repair_runs_without_lint(self):
        _with("none")
        out = ops.write_note("s3-repair.md", "---\ntitle: Re: budget\n---\n\n# Body\n", overwrite=True)
        self.assertTrue(out["ok"], out)
        written = (Path(config.NOTES_ROOT) / "s3-repair.md").read_text(encoding="utf-8")
        self.assertIn('title: "Re: budget"', written)


class LintAdminCatalogTest(unittest.TestCase):
    def test_flaw_vocabulary_is_core(self):
        from apo_engine.flaws import Flaw

        self.assertEqual(Flaw("x.code", "info", "p.md", "m").as_dict()["code"], "x.code")
        self.assertTrue(callable(ops_admin.list_refs_op))


if __name__ == "__main__":
    unittest.main()
