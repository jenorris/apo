"""patch_note MCP schema exposes a discriminated union of typed ops."""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path

_ENGINE = Path(__file__).resolve().parents[1]
_SRC = _ENGINE / "src"
_SERVER = _SRC / "apo_engine" / "mcp" / "server.py"


def _list_tools_lean(*, collection: str):
    with tempfile.TemporaryDirectory(prefix="apo-mcp-schema-") as tmp:
        vault = Path(tmp) / "vault"
        vault.mkdir()
        os.environ["APO_NOTES_ROOT"] = str(vault)
        os.environ["APO_INDEX"] = str(Path(tmp) / "index.db")
        os.environ["APO_RUNTIME_COLLECTION"] = collection
        os.environ.pop("APO_MCP_LEAN", None)
        # Prefer this worktree's apo_engine over a stale editable install.
        import sys

        src = str(_SRC)
        if src not in sys.path:
            sys.path.insert(0, src)
        # Drop cached apo_engine modules so patch_ops from this tree loads, but
        # snapshot the originals and restore them afterward — permanently
        # replacing the module objects here (as this did before) breaks every
        # later test that bound an import to the pre-existing classes (e.g.
        # test_yaml_notes asserts on PatchError raised by yaml_patch, and the
        # re-imported markdown_patch.PatchError is a different class object).
        saved = {}
        for name in list(sys.modules):
            if name == "apo_engine" or name.startswith("apo_engine."):
                saved[name] = sys.modules[name]
                del sys.modules[name]
        spec = importlib.util.spec_from_file_location(f"apo_mcp_{collection}", _SERVER)
        mod = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(mod)
        # Restore the originals so this test's isolated re-import does not leak.
        sys.modules.update(saved)
        tools = asyncio.run(mod.mcp.list_tools())
        return mod, tools


def _patch_note_tool():
    _mod, tools = _list_tools_lean(collection="patch_schema_test")
    for t in tools:
        if t.name == "patch_note":
            return t
    raise AssertionError("patch_note not registered")


def _ops_schema(tool) -> dict:
    schema = getattr(tool, "parameters", None) or tool.model_dump().get("parameters")
    assert isinstance(schema, dict)
    ops = schema["properties"]["ops"]
    # Optional list → anyOf [null, array] (or similar); unwrap to the array schema.
    if ops.get("type") == "array" or ops.get("items"):
        return ops
    for alt in ops.get("anyOf") or ops.get("oneOf") or []:
        if isinstance(alt, dict) and (alt.get("type") == "array" or alt.get("items")):
            # Preserve description from parent when present
            if ops.get("description") and not alt.get("description"):
                alt = {**alt, "description": ops["description"]}
            return alt
    return ops


def _tool_params(tool) -> dict:
    schema = getattr(tool, "parameters", None) or tool.model_dump().get("parameters")
    assert isinstance(schema, dict)
    return schema["properties"]


class PatchNoteSchemaTest(unittest.TestCase):
    def test_tool_descriptions_prefer_canonical_routing(self):
        mod, tools = _list_tools_lean(collection="patch_desc_test")
        by_name = {t.name: t for t in tools}

        for gone in ("append_note", "patch_note", "patch_table", "filter_notes", "graph_neighbors", "history"):
            self.assertNotIn(gone, by_name)
        self.assertIn("edit_note", by_name)
        self.assertIn("edit_table", by_name)
        self.assertIn("query", by_name)
        self.assertNotIn("place_note", by_name)
        self.assertIn("delete_note", by_name)  # top-level tools since 0.45
        self.assertIn("move_note", by_name)
        self.assertNotIn("send_note", by_name)
        self.assertNotIn("telemetry", by_name)
        self.assertNotIn("expand_section", by_name)

        write_params = _tool_params(by_name["write_note"])
        self.assertNotIn("index", write_params)
        self.assertNotIn("append", write_params)
        self.assertIn("content", write_params)
        self.assertNotIn("text", write_params)
        self.assertNotIn("body", write_params)
        self.assertIn("if_match", write_params)
        self.assertNotIn("expected_modified", write_params)
        self.assertIn("edit_note", by_name["write_note"].description or "")

        edit_params = _tool_params(by_name["edit_note"])
        for p in ("if_match", "frontmatter_patch", "edits", "append", "heading"):
            self.assertIn(p, edit_params)
        self.assertIn("sql", _tool_params(by_name["edit_table"]))

        read_params = _tool_params(by_name["read_note"])
        self.assertIn("chunk_hash", read_params)
        self.assertIn("force", read_params)

        search_params = _tool_params(by_name["search_notes"])
        self.assertIn("limit", search_params)
        self.assertIn("folders", search_params)
        self.assertNotIn("top_k", search_params)

        # vault is a discriminated union on `action` (mcp_action_schemas.VaultAction):
        # one top-level `request` param whose `oneOf` variants each carry their own
        # `action` const + only the fields that action uses.
        vault_params = _tool_params(by_name["vault"])
        self.assertIn("request", vault_params)
        variants = vault_params["request"].get("oneOf") or []
        variant_actions = {
            (v.get("properties") or {}).get("action", {}).get("const") for v in variants
        }
        self.assertEqual(
            variant_actions,
            {
                "list",
                "contracts",
                "describe",
                "merge",
                "project",
                "stats",
                "lint",
                "okf_dry_run",
                "types",
                "export",
                "grammar",
                "schema",
            },
        )

        instr = getattr(mod.mcp, "instructions", None) or ""
        self.assertIn("edit_note", instr)
        self.assertIn("query(sql=)", instr)
        self.assertIn("chunk_hash=", instr)
        self.assertNotIn("expand_section", instr)
        self.assertNotIn("telemetry", instr.lower())

    def test_set_field_requires_field(self):
        from apo_engine.patch_ops import SetFieldOp, ops_to_dicts
        from pydantic import ValidationError

        with self.assertRaises(ValidationError):
            SetFieldOp.model_validate({"op": "set_field"})  # missing field
        with self.assertRaises(ValidationError):
            SetFieldOp.model_validate({"op": "set_field", "field": "status", "key": "nope"})
        dumped = ops_to_dicts([SetFieldOp(op="set_field", field="status", value="active")])
        self.assertEqual(dumped[0]["field"], "status")
        self.assertNotIn("key", dumped[0])

    def test_replace_text_heading_alias_normalizes_to_scope(self):
        from apo_engine.patch_ops import ReplaceTextOp, ops_to_dicts
        from pydantic import ValidationError

        dumped = ops_to_dicts([
            ReplaceTextOp.model_validate({
                "op": "replace_text",
                "find": "- [ ] x",
                "replace": "- [x] x",
                "heading": "## Next action",
            })
        ])
        self.assertEqual(dumped[0]["scope"], {"heading": "## Next action"})
        self.assertNotIn("heading", dumped[0])

        with self.assertRaises(ValidationError):
            ReplaceTextOp.model_validate({
                "op": "replace_text",
                "find": "a",
                "heading": "## A",
                "scope": {"heading": "## B"},
            })

    def test_replace_section_target_is_refused(self):
        from apo_engine.patch_ops import ReplaceSectionOp, ops_to_dicts

        from pydantic import ValidationError

        with self.assertRaises(ValidationError):
            ReplaceSectionOp.model_validate({
                "op": "replace_section",
                "target": "## Summary",
                "text": "New",
            })


if __name__ == "__main__":
    unittest.main()
