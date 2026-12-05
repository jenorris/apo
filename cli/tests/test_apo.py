"""Offline tests for the apo vault CLI: scope rules, vault resolution, diffs, MCP protocol.

No apo-engine needed; engine-backed behaviour is covered by the smoke run in README.
Run: python3 -m unittest discover -s tests
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import apo as A  # noqa: E402


class ScopeTest(unittest.TestCase):
    def setUp(self):
        self.s = A.Scope("grid", ["scratch/omp-trial"], ["scratch"])

    def test_rel_normalizes(self):
        self.assertEqual(self.s.rel("/scratch/omp-trial/./x.md"), "scratch/omp-trial/x.md")
        self.assertEqual(self.s.rel("grid:scratch/x.md"), "scratch/x.md")

    def test_rel_refuses_escape_and_other_vault(self):
        for bad in ("../etc/passwd", "scratch/../../x.md", "..", "", "atlas:areas/x.md"):
            with self.assertRaises(A.ApoError, msg=bad):
                self.s.rel(bad)

    def test_write_prefix_enforced(self):
        self.s.check_write("scratch/omp-trial/a.md")
        with self.assertRaises(A.ApoError):
            self.s.check_write("scratch/other/a.md")
        with self.assertRaises(A.ApoError):
            self.s.check_write("scratch/omp-trial-evil/a.md")  # prefix is a folder, not a string prefix
        with self.assertRaises(A.ApoError):
            self.s.check_write("scratch/omp-trial/a.txt")

    def test_read_prefix_enforced(self):
        self.s.check_read("scratch/omp-trial/a.md")
        with self.assertRaises(A.ApoError):
            self.s.check_read("changelog/x.md")

    def test_whole_vault(self):
        s = A.Scope("grid", ["."], [""])
        s.check_write("anything/here.md")
        s.check_read("anything/here.md")


class CliPathTest(unittest.TestCase):
    def test_vault_for_dir_picks_deepest_root(self):
        with tempfile.TemporaryDirectory() as d:
            outer, inner = os.path.join(d, "v"), os.path.join(d, "v", "nested")
            os.makedirs(os.path.join(inner, "sub"))
            roots = {"outer": outer, "inner": inner}
            self.assertEqual(A.vault_for_dir(os.path.join(inner, "sub"), roots), ("inner", "sub"))
            self.assertEqual(A.vault_for_dir(outer, roots)[0], "outer")
            self.assertIsNone(A.vault_for_dir(d, roots))

    def test_cli_path_resolves_from_cwd_and_refuses_outside(self):
        with tempfile.TemporaryDirectory() as root:
            sub = os.path.join(root, "notes")
            os.makedirs(sub)
            self.assertEqual(A.cli_path("a.md", "", root, sub), "notes/a.md")
            self.assertEqual(A.cli_path("../b.md", "", root, sub), "b.md")
            with self.assertRaises(A.ApoError):
                A.cli_path("../../c.md", "", root, sub)


class ResolveVaultTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        # "Work" vs "Workspace": a bare string-prefix check would confuse these.
        self.work, self.space = os.path.join(d, "Work"), os.path.join(d, "Workspace")
        self.grid = os.path.join(d, "Grid")
        for p in (os.path.join(self.work, "areas"), self.space, os.path.join(self.grid, "changelog")):
            os.makedirs(p)
        self.roots = {"work": self.work, "grid": self.grid}

    def tearDown(self):
        self.tmp.cleanup()

    def test_cwd_inside_vault(self):
        r = A.resolve_vault(None, None, os.path.join(self.grid, "changelog"), self.roots)
        self.assertEqual((r.vault, r.source), ("grid", "current directory"))
        self.assertEqual(r.base_dir, os.path.join(self.grid, "changelog"))

    def test_sibling_dir_with_shared_prefix_is_not_inside(self):
        with self.assertRaises(A.ApoError) as cm:
            A.resolve_vault(None, None, self.space, self.roots)
        self.assertIn("not inside a vault", str(cm.exception))
        self.assertIn("grid, work", str(cm.exception))  # tells you what exists

    def test_flag_beats_env_beats_cwd(self):
        cwd = os.path.join(self.grid, "changelog")
        self.assertEqual(A.resolve_vault("work", "grid", cwd, self.roots).source, "--vault")
        r = A.resolve_vault(None, "work", cwd, self.roots)
        self.assertEqual((r.vault, r.source), ("work", "$APO_VAULT"))

    def test_explicit_vault_paths_resolve_from_root_when_outside_it(self):
        r = A.resolve_vault("work", None, self.space, self.roots)
        self.assertEqual(r.base_dir, self.work)
        r = A.resolve_vault("work", None, os.path.join(self.work, "areas"), self.roots)
        self.assertEqual(r.base_dir, os.path.join(self.work, "areas"))

    def test_unknown_vault_names_its_source(self):
        with self.assertRaises(A.ApoError) as cm:
            A.resolve_vault(None, "lyra", self.space, self.roots)
        self.assertIn("$APO_VAULT", str(cm.exception))


class ForwardRemoteTest(unittest.TestCase):
    def test_call_is_forwarded_with_deprecation(self):
        import contextlib
        import io
        old = A.APO_BIN
        A.APO_BIN = "/nonexistent/apo-remote-for-test"
        err = io.StringIO()
        try:
            with contextlib.redirect_stderr(err):
                rc = A.main(["call", "vault", "--args", "{}"])
        finally:
            A.APO_BIN = old
        self.assertEqual(rc, 127)
        self.assertIn("use `apo-engine call`", err.getvalue())

    def test_remote_bin_is_never_apo_itself(self):
        self.assertNotEqual(os.path.basename(A.APO_BIN), "apo")


class DiffTest(unittest.TestCase):
    FM1 = "---\ntitle: x\ntimestamp: '1'\n---\n"
    FM2 = "---\ntitle: x\ntimestamp: '2'\n---\n"

    def test_frontmatter_only_change_is_no_change(self):
        out = A.render_diff("n.md", self.FM1 + "\nbody\n", self.FM2 + "\nbody\n", "op")
        self.assertTrue(out.startswith("NO CHANGE"))

    def test_body_change_shows_diff_without_frontmatter(self):
        out = A.render_diff("n.md", self.FM1 + "\nold\n", self.FM2 + "\nnew\n", "op")
        self.assertIn("-old", out)
        self.assertIn("+new", out)
        self.assertNotIn("timestamp", out)


class InsertTest(unittest.TestCase):
    """insert picks write_note for a missing note and append_note otherwise."""

    def setUp(self):
        self.notes: dict[str, str] = {}
        self.calls: list[str] = []

        def fake(tool, args):
            self.calls.append(tool)
            p = args["path"]
            if tool == "read_note":
                if p not in self.notes:
                    raise A.ApoError("note not found")
                return {"content": self.notes[p], "mtime": 1.0}
            if tool == "write_note":
                self.notes[p] = args["content"]
            elif tool == "append_note":
                self.notes[p] = self.notes[p] + args["text"] + "\n"
            return {"ok": True}

        self._orig = A.apo_call
        A.apo_call = fake
        self.ops = A.Ops(A.Scope("v", ["."], ["."]))

    def tearDown(self):
        A.apo_call = self._orig

    def test_new_note_is_written_clean(self):
        self.ops.insert("n.md", "\n# T\n\nbody\n")
        self.assertIn("write_note", self.calls)
        self.assertNotIn("append_note", self.calls)
        self.assertEqual(self.notes["n.md"], "# T\n\nbody\n")

    def test_existing_note_is_appended(self):
        self.notes["n.md"] = "# T\n"
        self.ops.insert("n.md", "more")
        self.assertIn("append_note", self.calls)
        self.assertNotIn("write_note", self.calls)

    def test_missing_note_with_heading_refuses(self):
        with self.assertRaises(A.ApoError):
            self.ops.insert("n.md", "x", heading="H")


class ReplaceFrontmatterTest(unittest.TestCase):
    """An unscoped replace never edits frontmatter, even when the text appears there."""

    NOTE = '---\nactivation: "<x:1.0>"\ntitle: Rain\n---\n\n# Rain\n\n<x:1.0>\n'

    def setUp(self):
        self.note = self.NOTE
        self.calls: list[tuple[str, dict]] = []

        def fake(tool, args):
            self.calls.append((tool, args))
            if tool == "read_note":
                if args.get("raw"):
                    return {"content": self.note, "mtime": 1.0}
                return {"content": A.strip_frontmatter(self.note)}
            if tool == "write_note":
                self.note = args["content"]
            elif tool == "patch_note":
                for op in args["ops"]:  # mimic the engine: whole file, frontmatter included
                    self.note = self.note.replace(op["find"], op["replace"], op["count"])
            return {"ok": True}

        self._orig = A.apo_call
        A.apo_call = fake
        self.ops = A.Ops(A.Scope("v", ["."], ["."]))

    def tearDown(self):
        A.apo_call = self._orig

    def test_text_also_in_frontmatter_changes_body_only(self):
        out = self.ops.replace_text("n.md", "<x:1.0>", "<x:0.8>")
        self.assertIn("+<x:0.8>", out)
        self.assertIn('activation: "<x:1.0>"', self.note)
        self.assertIn("\n<x:0.8>\n", self.note)
        self.assertEqual(self.calls[-2][0], "write_note")
        self.assertEqual(self.calls[-2][1]["expected_mtime"], 1.0)

    def test_text_only_in_body_uses_engine_replace(self):
        self.ops.replace_text("n.md", "# Rain", "# Storm")
        self.assertIn("patch_note", [c[0] for c in self.calls])
        self.assertIn("title: Rain", self.note)


class TightenListTest(unittest.TestCase):
    def test_only_list_items_lose_blank_lines(self):
        self.assertEqual(A.tighten_list("- a\n\n- b\n\n1. c"), "- a\n- b\n1. c")

    def test_mixed_text_is_left_alone(self):
        for text in ("Intro\n\n- a\n\n- b", "- a\n\n  continued\n- b", "- only one"):
            self.assertEqual(A.tighten_list(text), text)


class McpTest(unittest.TestCase):
    def setUp(self):
        self.ops = A.Ops(A.Scope("grid", ["scratch/omp-trial"]))

    def test_initialize_echoes_version_and_states_scope(self):
        r = A.mcp_handle(self.ops, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                    "params": {"protocolVersion": "2025-03-26"}})
        self.assertEqual(r["result"]["protocolVersion"], "2025-03-26")
        self.assertIn("scratch/omp-trial/", r["result"]["instructions"])

    def test_notification_gets_no_reply(self):
        self.assertIsNone(A.mcp_handle(self.ops, {"jsonrpc": "2.0", "method": "notifications/initialized"}))

    def test_tools_list_is_the_five(self):
        r = A.mcp_handle(self.ops, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        self.assertEqual({t["name"] for t in r["result"]["tools"]},
                         {"search", "read", "replace_text", "insert", "rewrite_section"})

    def test_out_of_scope_write_is_tool_error_not_crash(self):
        r = A.mcp_handle(self.ops, {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
            "name": "insert", "arguments": {"path": "changelog/x.md", "text": "hi"}}})
        self.assertTrue(r["result"]["isError"])
        self.assertIn("outside the writable folders", r["result"]["content"][0]["text"])

    def test_missing_argument_and_unknown(self):
        r = A.mcp_handle(self.ops, {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                                    "params": {"name": "read", "arguments": {}}})
        self.assertTrue(r["result"]["isError"])
        r = A.mcp_handle(self.ops, {"jsonrpc": "2.0", "id": 5, "method": "bogus"})
        self.assertEqual(r["error"]["code"], -32601)

    def test_rewrite_guards(self):
        for args in ({"path": "scratch/omp-trial/a.md", "heading": "H", "text": "  "},
                     {"path": "scratch/omp-trial/a.md", "heading": "H", "text": "## H\nbody"}):
            r = A.mcp_handle(self.ops, {"jsonrpc": "2.0", "id": 6, "method": "tools/call",
                                        "params": {"name": "rewrite_section", "arguments": args}})
            self.assertTrue(r["result"]["isError"], args)


if __name__ == "__main__":
    unittest.main()
