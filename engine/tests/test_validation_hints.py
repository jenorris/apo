"""Agent-facing validation hint rewrites + patch error flattening."""

from __future__ import annotations

import unittest

from pydantic import ValidationError as PydanticValidationError
from pydantic import TypeAdapter

from apo_engine.patch_ops import PatchOp
from apo_engine.tool_metrics_middleware import _validation_error_shape
from apo_engine.validation_hints import (
    _pydantic_errors,
    flatten_patch_failure_error,
    format_tool_validation_error,
)


def _patch_ops_validation_error(ops: list[dict]) -> Exception:
    """Build a FastMCP-like ValidationError wrapping a pydantic call error."""
    try:
        TypeAdapter(list[PatchOp]).validate_python(ops)
    except PydanticValidationError as e:
        # Mimic fastmcp.exceptions.ValidationError(str(e)) with cause
        from fastmcp.exceptions import ValidationError as FastMCPValidationError

        wrapped = FastMCPValidationError(str(e))
        wrapped.__cause__ = e
        return wrapped
    raise AssertionError("expected validation failure")


class FormatToolValidationErrorTest(unittest.TestCase):
    def test_patch_note_missing_op_discriminator(self):
        exc = _patch_ops_validation_error(
            [{"field": "content", "old": "a", "value": "b"}]
        )
        msg = format_tool_validation_error("patch_note", exc)
        self.assertIn('missing required "op"', msg)
        self.assertIn("replace_text", msg)
        self.assertIn("set_field(field,value)", msg)
        self.assertNotIn("union_tag_not_found", msg)
        self.assertNotIn("errors.pydantic.dev", msg)

    def test_pydantic_errors_walks_toolerror_cause_chain(self):
        """Metrics middleware sees ToolError; shapes live on nested pydantic cause."""
        from fastmcp.exceptions import ToolError

        inner = _patch_ops_validation_error(
            [{"field": "content", "old": "a", "value": "b"}]
        )
        tool_err = ToolError(format_tool_validation_error("patch_note", inner))
        tool_err.__cause__ = inner
        errors = _pydantic_errors(tool_err)
        self.assertTrue(errors)
        self.assertEqual(errors[0].get("type"), "union_tag_not_found")
        shapes = _validation_error_shape(tool_err)
        self.assertTrue(
            any(s.startswith("union_tag_not_found:") for s in shapes),
            shapes,
        )

    def test_read_note_snippet_chars(self):
        class Fake(Exception):
            def errors(self, include_url: bool = True):
                return [
                    {
                        "type": "unexpected_keyword_argument",
                        "loc": ("snippet_chars",),
                        "msg": "Unexpected keyword argument",
                        "input": 0,
                    }
                ]

        exc = Exception("1 validation error")
        exc.__cause__ = Fake()
        msg = format_tool_validation_error("read_note", exc)
        self.assertIn("snippet_chars", msg)
        self.assertIn("max_chars", msg)
        self.assertIn("search_notes", msg)

    def test_read_note_keeps_snippet_and_ref_hints(self):
        """A second dict key for read_note would silently drop snippet_chars."""
        from apo_engine.validation_hints import _TOOL_PARAM_HINTS

        hints = _TOOL_PARAM_HINTS["read_note"]
        self.assertIn("snippet_chars", hints)
        self.assertIn("max_chars", hints["snippet_chars"])
        self.assertIn("branch", hints)
        self.assertIn("ref=", hints["branch"])

    def test_required_hint_params_present(self):
        from apo_engine.validation_hints import _TOOL_PARAM_HINTS

        required = {
            "read_note": ("snippet_chars", "branch"),
            "filter_notes": ("branch", "tree"),
        }
        for tool, params in required.items():
            self.assertIn(tool, _TOOL_PARAM_HINTS)
            for param in params:
                self.assertIn(param, _TOOL_PARAM_HINTS[tool], f"{tool}.{param}")

    def test_hint_source_has_no_duplicate_keys(self):
        """AST-walk the source so a dict-literal overwrite cannot hide."""
        import ast
        from pathlib import Path

        src = Path(__file__).resolve().parents[1] / "src" / "apo_engine" / "validation_hints.py"
        tree = ast.parse(src.read_text(encoding="utf-8"))

        def dict_keys(node: ast.AST) -> list[str]:
            if not isinstance(node, ast.Dict):
                return []
            out: list[str] = []
            for k in node.keys:
                if isinstance(k, ast.Constant) and isinstance(k.value, str):
                    out.append(k.value)
            return out

        def assert_unique(keys: list[str], label: str) -> None:
            seen: set[str] = set()
            for k in keys:
                self.assertNotIn(k, seen, f"duplicate {label} key {k!r}")
                seen.add(k)

        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_unique":
                kw_names = [kw.arg for kw in node.keywords if kw.arg]
                assert_unique(kw_names, "_unique kwargs")
                for kw in node.keywords:
                    if kw.arg and isinstance(kw.value, ast.Dict):
                        assert_unique(dict_keys(kw.value), f"{kw.arg} params")

    def test_read_note_path_heading(self):
        class Fake(Exception):
            def errors(self, include_url: bool = True):
                return [
                    {
                        "type": "missing_argument",
                        "loc": ("chunk_hash",),
                        "msg": "Missing required argument",
                        "input": {"path": "a.md", "heading": "History"},
                    },
                    {
                        "type": "unexpected_keyword_argument",
                        "loc": ("path",),
                        "msg": "Unexpected keyword argument",
                        "input": "a.md",
                    },
                    {
                        "type": "unexpected_keyword_argument",
                        "loc": ("heading",),
                        "msg": "Unexpected keyword argument",
                        "input": "History",
                    },
                ]

        exc = Exception("boom")
        exc.__cause__ = Fake()
        msg = format_tool_validation_error("read_note", exc)
        self.assertIn("chunk_hash", msg)
        self.assertIn("path=", msg)
        self.assertNotIn("Unexpected keyword argument", msg)

    def test_append_note_body_dual_error(self):
        class Fake(Exception):
            def errors(self, include_url: bool = True):
                return [
                    {
                        "type": "missing_argument",
                        "loc": ("text",),
                        "msg": "Missing required argument",
                        "input": {
                            "path": "a.md",
                            "body": "line",
                            "heading": "Session log",
                        },
                    },
                    {
                        "type": "unexpected_keyword_argument",
                        "loc": ("body",),
                        "msg": "Unexpected keyword argument",
                        "input": "line",
                    },
                ]

        exc = Exception("boom")
        exc.__cause__ = Fake()
        msg = format_tool_validation_error("append_note", exc)
        self.assertIn("text=", msg)
        self.assertNotIn("body=", msg)

    def test_append_note_content_dual_error(self):
        class Fake(Exception):
            def errors(self, include_url: bool = True):
                return [
                    {
                        "type": "missing_argument",
                        "loc": ("text",),
                        "msg": "Missing required argument",
                        "input": {
                            "path": "a.md",
                            "content": "body",
                            "heading": "Session log",
                        },
                    },
                    {
                        "type": "unexpected_keyword_argument",
                        "loc": ("content",),
                        "msg": "Unexpected keyword argument",
                        "input": "body",
                    },
                ]

        exc = Exception("boom")
        exc.__cause__ = Fake()
        msg = format_tool_validation_error("append_note", exc)
        self.assertIn("text=", msg)
        self.assertIn("content", msg)
        self.assertNotIn("missing required argument 'text'", msg.lower())
        # Deduped — one actionable line, not generic + alias.
        self.assertEqual(msg.count("append_note uses text="), 1)

    def test_write_note_text_dual_error(self):
        class Fake(Exception):
            def errors(self, include_url: bool = True):
                return [
                    {
                        "type": "missing_argument",
                        "loc": ("content",),
                        "msg": "Missing required argument",
                        "input": {"path": "a.md", "text": "body"},
                    },
                    {
                        "type": "unexpected_keyword_argument",
                        "loc": ("text",),
                        "msg": "Unexpected keyword argument",
                        "input": "body",
                    },
                ]

        exc = Exception("boom")
        exc.__cause__ = Fake()
        msg = format_tool_validation_error("write_note", exc)
        self.assertIn("content=", msg)
        self.assertIn("text", msg)
        self.assertEqual(msg.count("write_note uses content="), 1)

    def test_write_note_heading_create_redirect(self):
        class Fake(Exception):
            def errors(self, include_url: bool = True):
                return [
                    {
                        "type": "unexpected_keyword_argument",
                        "loc": ("heading",),
                        "msg": "Unexpected keyword argument",
                        "input": "History",
                    },
                    {
                        "type": "unexpected_keyword_argument",
                        "loc": ("create",),
                        "msg": "Unexpected keyword argument",
                        "input": True,
                    },
                ]

        exc = Exception("boom")
        exc.__cause__ = Fake()
        msg = format_tool_validation_error("write_note", exc)
        self.assertIn("append_note", msg)
        self.assertIn("heading=", msg)

    def test_fallback_strips_pydantic_url(self):
        class Fake(Exception):
            def errors(self, include_url: bool = True):
                return []

        exc = Exception(
            "1 validation error for call[foo]\n"
            "bar\n"
            "  something weird [type=whatever]\n"
            "    For further information visit https://errors.pydantic.dev/2.13/v/whatever"
        )
        exc.__cause__ = Fake()
        msg = format_tool_validation_error("foo", exc)
        self.assertIn("Invalid arguments for foo", msg)
        self.assertNotIn("errors.pydantic.dev", msg)

    def test_observed_telemetry_param_hints(self):
        class FakeK(Exception):
            def errors(self, include_url: bool = True):
                return [{"type": "unexpected_keyword_argument", "loc": ("k",), "msg": "x", "input": 5}]

        exc = Exception("err")
        exc.__cause__ = FakeK()
        self.assertIn("limit=", format_tool_validation_error("search_notes", exc))

        class FakeMaxBytes(Exception):
            def errors(self, include_url: bool = True):
                return [{"type": "unexpected_keyword_argument", "loc": ("max_bytes",), "msg": "x", "input": 100}]

        exc2 = Exception("err")
        exc2.__cause__ = FakeMaxBytes()
        self.assertIn("max_chars=", format_tool_validation_error("read_note", exc2))

        class FakeOperations(Exception):
            def errors(self, include_url: bool = True):
                return [{"type": "unexpected_keyword_argument", "loc": ("operations",), "msg": "x", "input": []}]

        exc3 = Exception("err")
        exc3.__cause__ = FakeOperations()
        self.assertIn("ops=", format_tool_validation_error("patch_note", exc3))

    def test_conflicting_target_and_heading_hint(self):
        exc = _patch_ops_validation_error(
            [{"op": "replace_section", "heading": "Old", "target": "## New", "text": "body"}]
        )
        msg = format_tool_validation_error("patch_note", exc)
        self.assertIn("alias for heading=", msg)
        self.assertIn("replace_text", msg)
        self.assertNotIn("GetMcpTools", msg)

    def test_list_type_stringified_ops_hint(self):
        class FakeList(Exception):
            def errors(self, include_url: bool = True):
                return [{"type": "list_type", "loc": ("ops",), "msg": "Input should be a valid list", "input": "[]"}]

        exc = Exception("err")
        exc.__cause__ = FakeList()
        msg = format_tool_validation_error("patch_note", exc)
        self.assertIn("ops=", msg)
        self.assertIn("JSON array", msg)


class VaultActionHintTest(unittest.TestCase):
    def test_unknown_vault_action_names_the_valid_ones(self):
        from pydantic import TypeAdapter, ValidationError

        from apo_engine.mcp_action_schemas import VaultAction
        from apo_engine.validation_hints import format_tool_validation_error

        try:
            TypeAdapter(VaultAction).validate_python({"action": "lst"})
        except ValidationError as exc:
            msg = format_tool_validation_error("vault", exc)
        self.assertIn("unknown action 'lst'", msg)
        self.assertIn("Did you mean 'list'?", msg)
        self.assertLess(len(msg), 260)

    def test_vault_request_without_action(self):
        from pydantic import TypeAdapter, ValidationError

        from apo_engine.mcp_action_schemas import VaultAction
        from apo_engine.validation_hints import format_tool_validation_error

        try:
            TypeAdapter(VaultAction).validate_python({"vault": "work"})
        except ValidationError as exc:
            msg = format_tool_validation_error("vault", exc)
        self.assertIn('needs "action"', msg)


class FlattenPatchFailureErrorTest(unittest.TestCase):
    def test_nested_dict(self):
        out = flatten_patch_failure_error(
            {"op_index": 0, "code": "anchor_not_found", "message": "heading 'X' not found"},
            suggestions=[{"heading": "History"}],
        )
        self.assertEqual(out["error"], "anchor_not_found")
        self.assertIn("heading 'X'", out["message"])
        self.assertEqual(out["op_index"], 0)
        self.assertNotIn("error_detail", out)  # error/message/op_index carry it once
        self.assertEqual(out["suggestions"], [{"heading": "History"}])

    def test_none(self):
        out = flatten_patch_failure_error(None)
        self.assertEqual(out["error"], "patch_failed")


if __name__ == "__main__":
    unittest.main()
