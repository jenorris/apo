"""MCP list_tools schema size ceilings — prevent instruction bloat regression."""

from __future__ import annotations

import json
import unittest

from apo_engine.mcp_instructions import MCP_INSTRUCTIONS

from test_patch_note_schema import _list_tools_lean, _tool_params

# Baseline after 0.23.0 patch_note slim + patch_table split (2026-08-26).
# Raised 2026-08-28: vault (and the since-retired scratchpad) became discriminated unions on `action`
# (mcp_action_schemas.py) instead of one flat param bag with "lint only:"/
# "clone only:" prose — each action now gets only the params it uses, which
# JSON Schema's `oneOf` renders as N fully-inlined variant objects (no $ref
# dedup across siblings, confirmed empirically). That structural cost floors
# around +500 chars even with every optional description trimmed to the
# point of terseness; the alternative (silently-ignored fields on the wrong
# action) was worse. See mcp_action_schemas.py's own docstring.
# Raised 2026-08-31: graph_neighbors tool + search_notes explain= param.
# Raised 2026-09-26: vault action okf_dry_run — was implemented in ops.vault_op
# and tested at the okf module level, but unreachable from any user-facing
# surface (missing from this union and with no CLI path). Closing a
# real capability gap costs one more discriminated-union variant (+284 chars).
# 1.0 (2026-12-16): SQL reads (query) + universal writes (edit_note, edit_table) replace
# filter_notes, graph_neighbors, history, patch_note, append_note, patch_table.
# Bake-off: docs/audits/sql-read-bakeoff.md. Measured 14.3k with an empty vault.
TOTAL_TOOLS_CHAR_CEILING = 15_500  # operator 2026-12-22: room for benched wording; size is not the target
EDIT_NOTE_CHAR_CEILING = 1_400
EDIT_TABLE_CHAR_CEILING = 1_000
QUERY_CHAR_CEILING = 1_980  # +A3 evidence budget (2026-12-22); +view examples, no-re-read rule (h8_deep 1/4 -> 4/4) and stop rule (2026-12-16 A/B)
MCP_INSTRUCTIONS_CHAR_CEILING = 600


def _tool_chars(tool) -> int:
    params = getattr(tool, "parameters", None) or tool.model_dump().get("parameters")
    desc = tool.description or ""
    params_json = json.dumps(params, separators=(",", ":"), ensure_ascii=False)
    return len(tool.name) + len(desc) + len(params_json)


class McpSchemaSizeTest(unittest.TestCase):
    def test_total_list_tools_char_budget(self):
        _mod, tools = _list_tools_lean(collection="mcp_schema_size_test")
        total = sum(_tool_chars(t) for t in tools)
        self.assertLessEqual(
            total,
            TOTAL_TOOLS_CHAR_CEILING,
            msg=f"list_tools total {total} chars exceeds {TOTAL_TOOLS_CHAR_CEILING}",
        )

    def test_write_and_query_tools_bounded(self):
        _mod, tools = _list_tools_lean(collection="mcp_schema_size_edit_test")
        by_name = {t.name: t for t in tools}
        self.assertLessEqual(_tool_chars(by_name["edit_note"]), EDIT_NOTE_CHAR_CEILING)
        self.assertLessEqual(_tool_chars(by_name["edit_table"]), EDIT_TABLE_CHAR_CEILING)
        self.assertLessEqual(_tool_chars(by_name["query"]), QUERY_CHAR_CEILING)

    def test_query_description_fits_with_a_realistic_frontmatter_column_list(self):
        from unittest import mock

        from apo_engine import sql_read

        keys = [f"field_{i:02d}" if i % 3 else f"status_{i}" for i in range(60)]
        _mod, tools = _list_tools_lean(collection="mcp_schema_size_query_cols_test")
        query = {t.name: t for t in tools}["query"]
        with mock.patch.object(sql_read, "schema", return_value={"frontmatter_columns": keys}):
            desc = sql_read.tool_description()
        params = getattr(query, "parameters", None) or query.model_dump().get("parameters")
        chars = len(query.name) + len(desc) + len(json.dumps(params, separators=(",", ":"), ensure_ascii=False))
        self.assertLessEqual(
            chars, QUERY_CHAR_CEILING, msg=f"query tool is {chars} chars with 60 frontmatter columns"
        )

    def test_mcp_instructions_handshake_ceiling(self):
        self.assertLessEqual(len(MCP_INSTRUCTIONS), MCP_INSTRUCTIONS_CHAR_CEILING)


if __name__ == "__main__":
    unittest.main()
