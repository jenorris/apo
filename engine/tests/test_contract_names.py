"""0.45 contract filenames: <id>.yaml first, old names still read, migrate renames."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from apo_engine import vault_contracts as vc
from apo_engine.ext.lint import note_lint
from apo_engine.ext.git import git_contract


class ContractNamesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "system" / "contracts").mkdir(parents=True)
        vc.clear_yaml_cache()

    def tearDown(self):
        vc.clear_yaml_cache()
        self.tmp.cleanup()

    def _w(self, name, text="git_contract_version: '0.1'\n"):
        p = self.root / "system" / "contracts" / name
        p.write_text(text, encoding="utf-8")
        return p

    def test_old_name_still_read_and_flagged(self):
        self._w("git-contract.schema.yaml")
        self.assertEqual(vc.contract_path(self.root, "git-contract").name, "git-contract.schema.yaml")
        entry = vc.discover_contracts(self.root)["git-contract"]
        self.assertTrue(entry["legacy_name"])
        codes = {f.code for f in note_lint.contract_flaws(self.root)}
        self.assertIn("contract.legacy_name", codes)

    def test_new_name_wins_and_duplicate_is_flagged(self):
        self._w("git-contract.schema.yaml", "old: 1\n")
        self._w("git-contract.yaml", "git_contract_version: '0.1'\n")
        self.assertEqual(vc.contract_path(self.root, "git-contract").name, "git-contract.yaml")
        entry = vc.discover_contracts(self.root)["git-contract"]
        self.assertEqual(entry["path"], "system/contracts/git-contract.yaml")
        self.assertEqual(entry["duplicate"], "system/contracts/git-contract.schema.yaml")
        self.assertIn("contract.duplicate", {f.code for f in note_lint.contract_flaws(self.root)})

    def test_loader_finds_new_name(self):
        self._w("git-contract.yaml")
        self.assertIsNotNone(git_contract.resolve_git_contract_path(self.root)
                             if hasattr(git_contract, "resolve_git_contract_path") else vc.contract_path(self.root, "git-contract"))

    def test_migrate_dry_run_then_apply(self):
        self._w("git-contract.schema.yaml")
        self._w("okf-contract.schema.yaml", "okf_version: '0.1'\n")
        self._w("search-contract.schema.yaml")
        self._w("search-contract.yaml")  # already migrated: duplicate, left alone
        dry = vc.migrate_contract_names(self.root)
        self.assertFalse(dry["applied"])
        self.assertEqual({r["dst"] for r in dry["renames"]},
                         {"system/contracts/git-contract.yaml", "system/contracts/okf-contract.yaml"})
        self.assertTrue((self.root / "system/contracts/git-contract.schema.yaml").exists())
        self.assertEqual(dry["duplicates"][0]["src"], "system/contracts/search-contract.schema.yaml")
        done = vc.migrate_contract_names(self.root, apply=True)
        self.assertTrue(done["applied"])
        self.assertTrue((self.root / "system/contracts/git-contract.yaml").exists())
        self.assertFalse((self.root / "system/contracts/git-contract.schema.yaml").exists())
        self.assertTrue((self.root / "system/contracts/search-contract.schema.yaml").exists())


if __name__ == "__main__":
    unittest.main()
