"""Published schemas collapse nullable optionals; explicit null is still accepted."""

from __future__ import annotations

import asyncio
import unittest

from fastmcp import Client, FastMCP

from apo_engine.schema_slim import SchemaSlimMiddleware, slim_schema


class SlimSchemaTest(unittest.TestCase):
    def test_nullable_optional_collapses_and_keeps_description(self):
        node = {"anyOf": [{"type": "string"}, {"type": "null"}], "default": None, "description": "d"}
        self.assertEqual(slim_schema(node), {"type": "string", "description": "d"})

    def test_non_null_default_and_real_unions_are_kept(self):
        keep = {"anyOf": [{"type": "string"}, {"type": "null"}], "default": "x"}
        self.assertEqual(slim_schema(keep), keep)
        union = {"anyOf": [{"type": "string"}, {"type": "integer"}], "default": None}
        self.assertEqual(slim_schema(union), union)

    def test_nested_items_collapse(self):
        node = {"type": "object", "properties": {"a": {"anyOf": [{"type": "array", "items": {"type": "string"}},
                                                              {"type": "null"}], "default": None}}}
        self.assertEqual(slim_schema(node)["properties"]["a"], {"type": "array", "items": {"type": "string"}})

    def test_listing_is_slim_but_null_is_still_valid(self):
        m = FastMCP("t")

        @m.tool
        def f(a: str | None = None) -> str:
            return repr(a)

        m.add_middleware(SchemaSlimMiddleware())

        async def go():
            async with Client(m) as c:
                schema = (await c.list_tools())[0].input_schema
                text = (await c.call_tool("f", {"a": None})).content[0].text
                return schema, text

        schema, text = asyncio.run(go())
        self.assertEqual(schema["properties"]["a"], {"type": "string"})
        self.assertEqual(text, "None")


if __name__ == "__main__":
    unittest.main()
