"""Every flaw's ``suggested_op`` is a call the 1.0 MCP surface accepts."""

from __future__ import annotations

import ast
import asyncio
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastmcp import Client

from apo_engine import config, ops, ops_edit
from apo_engine.ext import okf
from apo_engine.ext.lint import note_lint, skill_registry
from apo_engine.ext.lint.archival_contract import __file__ as _ARCHIVAL
from apo_engine.ext.okf.contract import clear_contract_cache
from apo_engine.ext.okf.type_registry import flaw_unregistered_type
from test_toolset import _load_server

_SRC = Path(_ARCHIVAL).resolve().parent

CONTRACT = """okf_version: '0.2'
default_enforcement: soft
core_required: [okf_type, description, timestamp]
type_profiles:
  Character: {}
path_rules:
  - match: "npcs/**"
    okf_type: Character
"""


class SuggestedOpSchemaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="apo-suggested-op-"))
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        (cls.tmp / "vault").mkdir()
        server = _load_server(cls.tmp / "vault", cls.tmp / "i.db", "suggestedop", None)

        async def schemas():
            async with Client(server.mcp) as c:
                return {t.name: t.input_schema for t in await c.list_tools()}

        cls.schemas = asyncio.run(schemas())

    def assert_callable(self, op: dict) -> None:
        self.assertIn(op["tool"], self.schemas, op)
        schema = self.schemas[op["tool"]]
        needs = op.get("needs") or {}
        given = {k for k in op if k not in ("tool", "needs")} | set(needs)
        self.assertLessEqual(given, set(schema["properties"]), op)
        # if_match comes from the caller's own read or write reply.
        self.assertLessEqual(set(schema["required"]) - {"if_match"}, given, op)
        self.assertNotIn(None, (op.get("frontmatter_patch") or {}).values(), "null deletes the field")

    def test_field_suggestions_match_the_live_schema(self):
        soft = okf.OkfResult(content="x", warnings=[], enforcement="soft", ok=True, violations=[
            {"field": "description", "expected": "non-empty"}, {"field": "okf_type", "expected": "Character"}])
        report = mock.Mock(enforcement="soft", violations=[
            {"field": "frontmatter", "expected": "present"}, {"field": "title", "expected": "non-empty"}])
        contract = mock.Mock()
        with mock.patch("apo_engine.ext.okf.type_registry.registered_types", return_value={"Character"}):
            spelling = flaw_unregistered_type("character", contract, path="npcs/a.md")
        found = [*note_lint.flaws_from_okf(soft, path="npcs/a.md"),
                 *note_lint.flaws_from_okf_report(report, path="npcs/a.md"), spelling]
        self.assertEqual([f["code"] for f in found], [
            "okf.missing_field", "okf.type_mismatch", "okf.missing_frontmatter", "okf.missing_field", "type.spelling"])
        for f in found:
            with self.subTest(code=f["code"], evidence=f["evidence"]):
                self.assert_callable(f["suggested_op"])

    def test_skill_suggestion_matches_the_live_schema(self):
        rec = self.tmp / "skills/services/skills/a.md"
        rec.parent.mkdir(parents=True)
        rec.write_text("---\nokf_type: Skill\nname: a\nstatus: active\nupstream: unknown\n---\n# a\n", encoding="utf-8")
        (flaw,) = [f for f in skill_registry.skill_flaws(self.tmp / "skills") if f.code == "skill.no_upstream"]
        self.assert_callable(flaw.suggested_op)
        self.assertEqual(flaw.suggested_op["frontmatter_patch"], {"upstream": "local"})

    def test_no_source_literal_names_a_removed_tool(self):
        """``{"tool": "<name>", ...}`` literals are suggestions to an agent: the name must be live."""
        named = []
        for p in sorted(_SRC.rglob("*.py")):
            for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Dict):
                    for k, v in zip(node.keys, node.values):
                        if isinstance(k, ast.Constant) and k.value == "tool" and isinstance(v, ast.Constant):
                            named.append((v.value, f"{p.name}:{node.lineno}"))
        self.assertTrue(named)
        self.assertEqual([n for n in named if n[0] not in self.schemas], [])


class SuggestedOpRoundTripTest(unittest.TestCase):
    """Following the suggestion clears the flaw."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="apo-suggested-rt-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        v = self.tmp / "vault"
        (v / "system/contracts").mkdir(parents=True)
        (v / "system/contracts/okf-contract.yaml").write_text(CONTRACT, encoding="utf-8")
        clear_contract_cache()
        self.addCleanup(clear_contract_cache)
        for p in (mock.patch.object(config, "NOTES_ROOT", v), mock.patch.object(config, "INDEX_PATH", self.tmp / "i.db")):
            p.start()
            self.addCleanup(p.stop)

    def write(self, okf_type: str, *, description: str = "") -> dict:
        desc = f"description: {description}\n" if description else ""
        out = ops.write_note("npcs/tam.md", f"---\ntitle: Tam\nokf_type: {okf_type}\n{desc}---\n# Tam\n")
        self.assertTrue(out["ok"], out)
        return out

    def follow(self, out: dict, code: str, **supplied) -> dict:
        op = next(f for f in out["flaws"] if f["code"] == code)["suggested_op"]
        self.assertEqual(op["tool"], "edit_note")
        self.assertEqual((op.get("needs") or {}).get("frontmatter_patch", []), list(supplied))
        r = ops_edit.edit_note(op["path"], if_match=ops_edit.etag(out["modified"]),
                               frontmatter_patch={**op.get("frontmatter_patch", {}), **supplied})
        self.assertTrue(r["ok"], r)
        self.assertNotIn(code, [f["code"] for f in r.get("flaws", [])])
        return ops.read_note("npcs/tam.md")["frontmatter"]

    def test_missing_field(self):
        fm = self.follow(self.write("Character"), "okf.missing_field", description="A ferryman.")
        self.assertEqual(fm["description"], "A ferryman.")

    def test_type_spelling(self):
        fm = self.follow(self.write("character", description="x"), "type.spelling")
        self.assertEqual(fm["okf_type"], "Character")


if __name__ == "__main__":
    unittest.main()
