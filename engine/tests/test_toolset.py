"""APO_MCP_TOOLSET: the core toolset lists 7 tools + more_tools/call_more; full is unchanged."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastmcp import Client
from fastmcp.server.auth import AccessToken

from apo_engine import toolset

_SRC = Path(__file__).resolve().parents[1] / "src"
_SERVER = _SRC / "apo_engine" / "mcp" / "server.py"

# Core published surface, chars (name + description + params JSON). 7,603 measured.
CORE_TOOLS_CHAR_CEILING = 8_000


def _load_server(vault: Path, index: Path, collection: str, toolset_name: str | None):
    """Import a fresh server module bound to ``vault``; restore apo_engine modules afterwards."""
    env = {"APO_NOTES_ROOT": str(vault), "APO_INDEX": str(index), "APO_RUNTIME_COLLECTION": collection}
    old_env = {k: os.environ.get(k) for k in (*env, "APO_MCP_TOOLSET")}
    os.environ.update(env)
    if toolset_name is None:
        os.environ.pop("APO_MCP_TOOLSET", None)
    else:
        os.environ["APO_MCP_TOOLSET"] = toolset_name
    saved = {n: m for n, m in sys.modules.items() if n == "apo_engine" or n.startswith("apo_engine.")}
    for n in saved:
        del sys.modules[n]
    try:
        spec = importlib.util.spec_from_file_location(f"apo_mcp_toolset_{collection}", _SERVER)
        mod = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.modules.update(saved)
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _chars(t) -> int:
    return len(t.name) + len(t.description or "") + len(json.dumps(t.input_schema, separators=(",", ":")))


class ToolsetArgsTest(unittest.TestCase):
    def test_argv_flag_is_stripped(self):
        self.assertEqual(toolset.toolset_from_argv(["apo-mcp", "--toolset", "core", "--x"]), ("core", ["apo-mcp", "--x"]))
        self.assertEqual(toolset.toolset_from_argv(["apo-mcp", "--toolset=full"]), ("full", ["apo-mcp"]))
        self.assertEqual(toolset.toolset_from_argv(["apo-mcp"]), (None, ["apo-mcp"]))

    def test_resolve_prefers_argv_then_env(self):
        old = os.environ.get("APO_MCP_TOOLSET")
        try:
            os.environ["APO_MCP_TOOLSET"] = "core"
            self.assertEqual(toolset.resolve_toolset(None), "core")
            self.assertEqual(toolset.resolve_toolset("full"), "full")
            os.environ.pop("APO_MCP_TOOLSET")
            self.assertEqual(toolset.resolve_toolset(None), "full")
            with self.assertRaises(ValueError):
                toolset.resolve_toolset("lite")
        finally:
            if old is not None:
                os.environ["APO_MCP_TOOLSET"] = old

    def test_core_instructions_route_links_to_query(self):
        # Agents ask "which notes link to X": 1.0 answers it with SQL over the links view.
        self.assertIn("query(sql=) for lists, counts, links", toolset.CORE_INSTRUCTIONS)


class ToolsetServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="apo-toolset-"))
        self.vault = self.tmp / "vault"
        (self.vault / "areas").mkdir(parents=True)
        (self.vault / "areas" / "a.md").write_text("---\ntitle: A\n---\n# A\n\n## Log\n\n- 2026-12-01 — one\n")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, toolset_name, fn):
        mod = _load_server(self.vault, self.tmp / "index.db", f"toolset_{toolset_name or 'default'}", toolset_name)

        async def go():
            async with Client(mod.mcp) as c:
                return await fn(c, mod)
        return asyncio.run(go())

    def test_full_is_the_default_surface(self):
        names = self._run(None, lambda c, m: _names(c))
        self.assertEqual(len(names), 11)
        self.assertIn("delete_note", names)
        self.assertNotIn("more_tools", names)

    def test_core_lists_six_tools_and_the_on_demand_pair(self):
        async def fn(c, mod):
            return await c.list_tools(), mod.mcp.instructions

        tools, instructions = self._run("core", fn)
        self.assertEqual(sorted(t.name for t in tools),
                         sorted([*toolset.CORE_TOOLS, toolset.MORE_TOOL, toolset.CALL_TOOL]))
        self.assertEqual(instructions, toolset.CORE_INSTRUCTIONS)
        by = {t.name: t for t in tools}
        self.assertNotIn("ref", by["search_notes"].input_schema["properties"])
        total = sum(_chars(t) for t in tools)
        self.assertLessEqual(total, CORE_TOOLS_CHAR_CEILING, f"core list_tools {total} chars")

    def test_core_accepts_hidden_params_and_reaches_more_tools(self):
        async def fn(c, mod):
            read = await c.call_tool("read_note", {"path": "areas/a.md", "start_line": 1, "end_line": 3})
            import json as _json
            etag = _json.loads(read.content[0].text)["etag"]
            patch = await c.call_tool("edit_note", {"path": "areas/a.md", "if_match": etag,
                                                    "append": "- 2026-12-02 — two", "heading": "Log"})
            found = await c.call_tool("more_tools", {"query": "move_note"})
            moved = await c.call_tool("call_more", {"name": "move_note",
                                                    "arguments": {"src": "areas/a.md", "dst": "areas/b.md"}})
            return read, patch, found, moved

        read, patch, found, moved = self._run("core", fn)
        self.assertFalse(read.is_error)
        self.assertFalse(patch.is_error)
        self.assertIn("move_note", found.content[0].text)
        self.assertFalse(moved.is_error)
        self.assertTrue((self.vault / "areas" / "b.md").is_file())

    def test_refusal_through_call_more_sets_is_error(self):
        """OQ4: an ok:false reply from a proxied tool reaches the host as isError."""
        async def fn(c, mod):
            return await c.call_tool("call_more", {"name": "move_note",
                                                   "arguments": {"src": "areas/missing.md", "dst": "areas/b.md"}},
                                     raise_on_error=False)

        res = self._run("core", fn)
        self.assertTrue(res.is_error, res)
        self.assertIn("not_found", res.content[0].text)

    def test_call_more_refuses_listed_tools_and_admin(self):
        async def fn(c, mod):
            return [
                # Listed tools go through the host under their own name, never the proxy.
                await c.call_tool("call_more", {"name": "delete_note", "arguments": {"path": "areas/a.md"}},
                                  raise_on_error=False),
                await c.call_tool("call_more", {"name": "read_note", "arguments": {"path": "areas/a.md"}},
                                  raise_on_error=False),
                # Engine admin is off the core server on every path.
                await c.call_tool("apo_admin", {"action": "list"}, raise_on_error=False),
                await c.call_tool("call_more", {"name": "apo_admin", "arguments": {"action": "list"}},
                                  raise_on_error=False),
            ]

        for r in self._run("core", fn):
            self.assertTrue(r.is_error)
        self.assertTrue((self.vault / "areas" / "a.md").is_file())

    def test_the_on_demand_pair_says_what_it_can_do(self):
        # call_more reaches move_note, edit_table and edit_notes: hosts that prompt for
        # destructive tools must prompt for it.
        async def fn(c, mod):
            return {t.name: t.annotations for t in await c.list_tools()}

        by = self._run("core", fn)
        self.assertTrue(by["call_more"].destructive_hint)
        self.assertFalse(by["call_more"].read_only_hint)
        self.assertTrue(by["more_tools"].read_only_hint)

    def _scoped(self, claims, calls):
        """Run ``calls`` on a core server as a vault-scoped token; return (tool names, results)."""
        async def fn(c, mod):
            token = AccessToken(token="t", client_id="cecil", scopes=[], claims=claims)
            scope_globals = mod.VaultScopeMiddleware.on_call_tool.__globals__
            with mock.patch.dict(scope_globals, {"get_access_token": lambda: token}):
                names = await _names(c)
                return names, [await c.call_tool(n, a, raise_on_error=False) for n, a in calls]
        return self._run("core", fn)

    def test_scoped_token_uses_the_pair_and_the_target_call_is_still_checked(self):
        move = {"src": "areas/a.md", "dst": "areas/b.md"}
        names, (found, foreign, prefixed, admin) = self._scoped(
            {"apo_vaults": ["mine"], "apo_default_vault": "mine"},
            [("more_tools", {"query": "move_note"}),
             ("call_more", {"name": "move_note", "arguments": {**move, "vault": "other"}}),
             ("call_more", {"name": "move_note", "arguments": {**move, "dst": "other:areas/b.md"}}),
             ("call_more", {"name": "apo_admin", "arguments": {"action": "list"}})])
        self.assertIn("more_tools", names)
        self.assertIn("call_more", names)
        self.assertIn("move_note", found.content[0].text)
        for r in (foreign, prefixed):
            self.assertTrue(r.is_error)
            self.assertIn("vault_out_of_scope", r.content[0].text)
        self.assertTrue(admin.is_error)
        self.assertTrue((self.vault / "areas" / "a.md").is_file())

    def test_scoped_token_moves_a_note_in_its_own_vault(self):
        own = self._run("core", _default_vault)
        _, (moved,) = self._scoped(
            {"apo_vaults": [own], "apo_default_vault": own},
            [("call_more", {"name": "move_note", "arguments": {"src": "areas/a.md", "dst": "areas/b.md"}})])
        self.assertFalse(moved.is_error, moved)
        self.assertTrue((self.vault / "areas" / "b.md").is_file())

    def test_read_only_scope_cannot_change_a_note_through_the_pair(self):
        own = self._run("core", _default_vault)
        _, (found, moved) = self._scoped(
            {"apo_vaults": [own], "apo_default_vault": own, "apo_read_only_vaults": [own]},
            [("more_tools", {"query": "move_note"}),
             ("call_more", {"name": "move_note", "arguments": {"src": "areas/a.md", "dst": "areas/b.md"}})])
        self.assertNotIn("move_note", "".join(b.text for b in found.content))
        self.assertTrue(moved.is_error)
        self.assertTrue((self.vault / "areas" / "a.md").is_file())

    def test_core_deletes_directly(self):
        async def fn(c, mod):
            return await c.call_tool("delete_note", {"path": "areas/a.md"}, raise_on_error=False)

        self.assertFalse(self._run("core", fn).is_error)
        self.assertFalse((self.vault / "areas" / "a.md").exists())


async def _default_vault(c, mod) -> str:
    return mod.DEFAULT_VAULT


async def _names(c) -> list[str]:
    return [t.name for t in await c.list_tools()]


if __name__ == "__main__":
    unittest.main()
