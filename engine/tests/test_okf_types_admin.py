"""apo_admin okf_types: a confirmed, narrow way for agents to change a vault's type registry."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from apo_engine import apo_admin, config, note_txn, ops
from apo_engine.ext.okf.okf_types_admin import okf_types

CONTRACT = """# Campaign contract (operator notes stay)
okf_version: '0.2'
default_enforcement: soft
type_profiles:
  Character:  # PCs
    class: living
    history_fields: [faction, status]
path_rules:
  - match: "characters/**"
    okf_type: Character
    enforcement: hard
"""


class OkfTypesAdminTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="apo-okf-types-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        v = self.vault = self.tmp / "vault"
        (v / "system/contracts").mkdir(parents=True)
        (v / "npcs").mkdir()
        self.contract = v / "system/contracts/okf-contract.yaml"
        self.contract.write_text(CONTRACT, encoding="utf-8")
        for n in ("garrick", "mira"):
            (v / f"npcs/{n}.md").write_text(
                f"---\ntitle: {n}\nokf_type: NPC\ntype: NPC\ndescription: x\n---\n# {n}\n", encoding="utf-8"
            )
        for p in (
            mock.patch.object(config, "NOTES_ROOT", v),
            mock.patch.object(config, "INDEX_PATH", self.tmp / "i.db"),
        ):
            p.start()
            self.addCleanup(p.stop)

    def invoke(self, params, confirm=False):
        handlers = {"okf_types": lambda p, **k: okf_types("", params=p)}
        return apo_admin.admin_invoke("okf_types", parameters=params, confirm=confirm, handlers=handlers)

    def test_list_and_dry_run_need_no_confirm_and_write_nothing(self):
        out = self.invoke({"op": "list"})
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["types"], ["Character"])
        out = self.invoke({"op": "add_type", "type": "NPC", "class": "living", "dry_run": True})
        self.assertTrue(out["ok"] and out["dry_run"], out)
        self.assertIn("+  NPC:", out["diff"])
        self.assertEqual(self.contract.read_text(encoding="utf-8"), CONTRACT)

    def test_changes_need_confirm(self):
        out = self.invoke({"op": "add_type", "type": "NPC"})
        self.assertEqual(out["error"], "confirm_required")
        self.assertEqual(self.contract.read_text(encoding="utf-8"), CONTRACT)

    def test_add_type_keeps_the_operators_comments(self):
        out = self.invoke({"op": "add_type", "type": "NPC", "class": "living", "history_fields": ["faction"]},
                          confirm=True)
        self.assertTrue(out["ok"], out)
        text = self.contract.read_text(encoding="utf-8")
        self.assertIn("# Campaign contract (operator notes stay)", text)
        self.assertIn("Character:  # PCs", text)
        self.assertIn("NPC:", text)
        self.assertEqual(self.invoke({"op": "list"})["types"], ["Character", "NPC"])

    def test_host_only_settings_are_refused(self):
        out = self.invoke({"op": "add_type", "type": "Wraith", "computed": {"x": {"template": "{a}"}}}, confirm=True)
        self.assertEqual(out["error"], "bad_request")
        self.assertIn("computed", out["message"])
        out = self.invoke({"op": "add_type", "type": "Wraith", "history_fields": ["x"]}, confirm=True)
        self.assertEqual(out["error"], "bad_request")  # history_fields needs class: living
        self.invoke({"op": "add_type", "type": "NPC"}, confirm=True)
        out = self.invoke({"op": "add_rule", "type": "NPC", "match": "npcs/**", "enforcement": "hard"}, confirm=True)
        self.assertEqual(out["error"], "host_only")
        out = self.invoke({"op": "add_rule", "type": "Ghost", "match": "ghosts/**"}, confirm=True)
        self.assertEqual(out["error"], "type_unregistered")
        out = self.invoke({"op": "add_rule", "type": "NPC", "match": "../escape/**"}, confirm=True)
        self.assertEqual(out["error"], "bad_request")

    def test_add_soft_rule(self):
        self.invoke({"op": "add_type", "type": "NPC"}, confirm=True)
        out = self.invoke({"op": "add_rule", "type": "NPC", "match": "npcs/**"}, confirm=True)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["rule"], {"match": "npcs/**", "okf_type": "NPC", "enforcement": "soft"})
        self.assertEqual(out["dry_run_report"]["shadowed_rules"], [])

    def test_rename_retypes_contract_and_notes_together(self):
        self.invoke({"op": "add_type", "type": "NPC", "class": "living"}, confirm=True)
        self.invoke({"op": "add_rule", "type": "NPC", "match": "npcs/**"}, confirm=True)
        out = self.invoke({"op": "rename_type", "type": "NPC", "to": "Non-player character"}, confirm=True)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["notes_retyped"], ["npcs/garrick.md", "npcs/mira.md"])
        text = self.contract.read_text(encoding="utf-8")
        self.assertIn("Non-player character:", text)
        self.assertNotIn("NPC", text)
        note = (self.vault / "npcs/garrick.md").read_text(encoding="utf-8")
        self.assertIn("okf_type: Non-player character", note)
        self.assertIn("type: Non-player character", note)

    def test_rename_is_all_or_nothing(self):
        self.invoke({"op": "add_type", "type": "NPC"}, confirm=True)
        before = {p: p.read_bytes() for p in self.vault.rglob("*") if p.is_file()}
        real = note_txn.NoteTxn._apply_one
        calls = {"n": 0}

        def flaky(self_, op):
            calls["n"] += 1
            if calls["n"] == 3:  # contract and one note written, then a failure
                raise PermissionError(13, "Permission denied")
            return real(self_, op)

        with mock.patch.object(note_txn.NoteTxn, "_apply_one", flaky):
            out = self.invoke({"op": "rename_type", "type": "NPC", "to": "Npc2"}, confirm=True)
        self.assertEqual(out["error"], "io_error")
        self.assertEqual({p: p.read_bytes() for p in self.vault.rglob("*") if p.is_file()}, before)

    def test_rename_onto_an_existing_type_is_refused(self):
        self.invoke({"op": "add_type", "type": "NPC"}, confirm=True)
        out = self.invoke({"op": "rename_type", "type": "NPC", "to": "Character"}, confirm=True)
        self.assertEqual(out["error"], "type_exists")

    def test_no_contract_points_at_the_operator(self):
        self.contract.unlink()
        out = self.invoke({"op": "add_type", "type": "NPC"}, confirm=True)
        self.assertEqual(out["error"], "no_okf_contract")
        self.assertIn("okf init", out["message"])


class TypeRegistryWriteSignalsTest(OkfTypesAdminTest):
    def test_unregistered_type_flaw_names_the_registry_and_the_route(self):
        out = ops.write_note("npcs/sable.md", "---\ntitle: Sable\nokf_type: Wraith\ndescription: x\n---\n# Sable\n")
        flaw = next(f for f in out["flaws"] if f["code"] == "type.unregistered")
        self.assertEqual(flaw["evidence"]["registered"], ["Character", "Note"])
        self.assertIn("okf_types", flaw["message"])

    def test_case_only_variant_gets_a_spelling_fix(self):
        out = ops.write_note("npcs/tam.md", "---\ntitle: Tam\nokf_type: character\ndescription: x\n---\n# Tam\n")
        flaw = next(f for f in out["flaws"] if f["code"] == "type.spelling")
        self.assertEqual(flaw["suggested_op"]["frontmatter_patch"], {"okf_type": "Character"})

    def test_registered_type_gets_no_flaw(self):
        out = ops.write_note("npcs/ok.md", "---\ntitle: Ok\nokf_type: Character\ndescription: x\n---\n# Ok\n")
        self.assertFalse([f for f in out.get("flaws", []) if f["code"].startswith("type.")])

    def test_contract_refusal_names_the_admin_route(self):
        out = ops.write_note("system/contracts/okf-contract.yaml", "x: 1\n", overwrite=True)
        self.assertEqual(out["error"], "protected_control_plane")
        self.assertIn("apo_admin invoke okf_types", out["message"])

    def test_types_report_tip_names_the_route_and_drift_is_reported_once(self):
        out = ops.vault_op("types")
        self.assertIn("apo_admin invoke okf_types", out.get("tip", ""))
        fields = [f["evidence"].get("field") for f in out["flaws"] if f["code"] == "type.spelling"]
        self.assertNotIn("type", fields)  # the spec `type` mirrors okf_type


if __name__ == "__main__":
    unittest.main()
