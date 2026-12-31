"""Offline tests for the apo vault CLI: scope rules, vault resolution, diffs, MCP protocol.

No apo-engine needed; engine-backed behaviour is covered by the smoke run in README.
Run: python3 -m unittest discover -s tests
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import apo as A  # noqa: E402



ENGINE_SRC = os.path.join(os.path.dirname(__file__), "..", "..", "engine", "src")
sys.path.insert(0, ENGINE_SRC)
from types import SimpleNamespace  # noqa: E402

try:  # the engine's own deps (ruamel.yaml, ...): run these tests with engine/.venv/bin/python
    import ruamel.yaml  # noqa: E402,F401
    from apo_engine import markdown_patch as MP  # noqa: E402
    from apo_engine.ext.okf import type_profiles as TP  # noqa: E402
    from apo_engine.list_items import render_template  # noqa: E402
    ENGINE = None
except ImportError as e:  # pragma: no cover
    ENGINE = f"needs the engine's Python (engine/.venv/bin/python): {e}"
needs_engine = unittest.skipIf(ENGINE, ENGINE or "")


_LIST_ITEM = __import__("re").compile(r"^\s*(?:[-*+]\s|\d+[.)]\s|\|)")


def edit_note_ops(args: dict) -> tuple[list[dict], str | None]:
    """edit_note args -> engine patch ops (as ops_edit translates them) + any plain append text."""
    ops: list[dict] = []
    for k, v in (args.get("frontmatter_patch") or {}).items():
        ops.append({"op": "delete_field", "field": k} if v is None else {"op": "set_field", "field": k, "value": v})
    h = args.get("heading")
    for e in args.get("edits") or []:
        if "after" in e:
            ops.append({"op": "insert_after", "after": e["after"], "text": e["new"]})
            continue
        op = {"op": "replace_text", "find": e["old"], "replace": e["new"], "count": "all" if e.get("all") else 1}
        if h:
            op["scope"] = {"heading": h}
        ops.append(op)
    text = (args.get("append") or "").strip("\n")
    if text and h and _LIST_ITEM.match(text) and "\n" not in text:
        pos = {"start": "first", "end": "last"}.get(args.get("position") or "", "auto")
        ops.append({"op": "add_item", "heading": h, "item": text, "position": pos})
        text = ""
    return ops, (text or None)


def _etag_ok(args: dict, mtime: float) -> bool:
    return args.get("if_match") in (None, repr(float(mtime)))


class FakeEngine:
    """One in-memory note behind A.apo_call. patch_note runs the real engine
    (prepare_ops, apply_patch, apply_computed) so CLI tests cover the logic the
    CLI now delegates; the contract is whatever the test sets."""

    def __init__(self, note: str, contract: dict | None = None):
        self.note, self.mtime, self.contract, self.notes = note, 1.0, contract or {}, []

    def install(self, test):
        orig, orig_contract = A.apo_call, TP._contract
        A.apo_call = self
        TP._contract = lambda root: SimpleNamespace(
            type_profiles=self.contract.get("type_profiles") or {}, dated_lists=self.contract.get("dated_lists"),
            type_field="okf_type", legacy_type_field="type") if self.contract else None
        test.addCleanup(lambda: (setattr(A, "apo_call", orig), setattr(TP, "_contract", orig_contract)))

    def fields(self):
        return TP.frontmatter_of(self.note)

    def __call__(self, tool, args):
        if tool == "vault":
            return {"contracts": {"okf-contract": {"data": self.contract}}}
        if tool == "read_note":
            if args.get("raw"):
                return {"content": self.note, "etag": repr(self.mtime)}
            return {"frontmatter": self.fields(), "content": A.strip_frontmatter(self.note)}
        if tool == "query":
            return {"ok": True, "rows": [[n["path"], json.dumps(n.get("frontmatter") or {})]
                                         for n in self.notes if n["path"].endswith(".md")]}
        if not _etag_ok(args, self.mtime):
            raise A.ApoError("stale_write")
        flaws = []
        results = []
        if tool == "write_note":
            new = args["content"]
        elif tool == "edit_note":
            ops, plain = edit_note_ops(args)
            assert plain is None, "FakeEngine has no plain append"
            for e in args.get("edits") or []:  # as ops_edit._check_unique, for whole-note edits
                n = A.strip_frontmatter(self.note).count(e.get("old") or "")
                if "old" in e and not e.get("all") and not args.get("heading") and n != 1:
                    raise A.ApoError(f"old matches {n} times; it must match exactly once")
            try:
                ops = TP.prepare_ops(".", self.note, ops)
            except ValueError as e:
                raise A.ApoError(str(e)) from e
            r = MP.apply_patch(self.note, ops, strict=True)
            if not r.ok:
                raise A.ApoError(f"{r.error['code']}: {r.error['message']}")
            new = r.content
            results = r.results
        else:
            raise AssertionError(tool)
        new, changed = TP.apply_computed(".", new)
        if changed:
            flaws.append({"code": "field.computed", "message": "rebuilt computed: " + "; ".join(changed)})
        unchanged = new == self.note
        if not unchanged:
            self.note = new
            self.mtime += 1
        out = {"ok": True, "flaws": flaws}
        details = [str(x.get("detail")) for x in results if isinstance(x, dict) and x.get("detail")]
        if details:
            out["detail"] = "; ".join(details)
        if unchanged and tool == "edit_note":
            out["noop"] = True
        return out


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


class EngineFileTest(unittest.TestCase):
    """A vault served by a second engine names it in .apo/engine.json at its root."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = os.path.join(self.tmp.name, "ComfyUI", "models")
        self.deep = os.path.join(self.vault, "prompts", "ribbon")
        os.makedirs(self.deep)
        os.makedirs(os.path.join(self.vault, ".apo"))
        self.saved = (os.environ.pop("APO_MCP_URL", None), A._MCP_URL)

    def tearDown(self):
        env, A._MCP_URL = self.saved
        os.environ.pop("APO_MCP_URL", None)
        if env is not None:
            os.environ["APO_MCP_URL"] = env
        self.tmp.cleanup()

    def write(self, text):
        with open(os.path.join(self.vault, A.ENGINE_FILE), "w", encoding="utf-8") as f:
            f.write(text)

    def test_nearest_file_above_cwd_wins(self):
        self.write('{"mcp_url": "http://127.0.0.1:8890/mcp"}')
        url, path = A.engine_file_for_dir(self.deep)
        self.assertEqual(url, "http://127.0.0.1:8890/mcp")
        self.assertEqual(path, os.path.join(os.path.realpath(self.vault), A.ENGINE_FILE))

    def test_no_file_means_none(self):
        self.assertIsNone(A.engine_file_for_dir(self.deep))

    def test_bad_file_is_an_apo_error(self):
        for text in ("{not json", '{"url": "x"}', '{"mcp_url": ""}', "[]"):
            self.write(text)
            with self.assertRaises(A.ApoError) as cm:
                A.engine_file_for_dir(self.deep)
            self.assertIn("engine.json", str(cm.exception))

    def test_file_sets_url_and_exports_it_for_forwarded_calls(self):
        self.write('{"mcp_url": "http://127.0.0.1:8890/mcp"}')
        source = A.use_engine_for_dir(self.deep)
        self.assertTrue(source.endswith(A.ENGINE_FILE))
        self.assertEqual(A._MCP_URL, "http://127.0.0.1:8890/mcp")
        self.assertEqual(os.environ["APO_MCP_URL"], "http://127.0.0.1:8890/mcp")

    def test_env_beats_file(self):
        self.write('{"mcp_url": "http://127.0.0.1:8890/mcp"}')
        os.environ["APO_MCP_URL"] = "http://127.0.0.1:9999/mcp"
        self.assertEqual(A.use_engine_for_dir(self.deep), "$APO_MCP_URL")
        self.assertEqual(A._MCP_URL, "http://127.0.0.1:9999/mcp")

    def test_default_when_nothing_names_an_engine(self):
        self.assertEqual(A.use_engine_for_dir(self.deep), "default")
        self.assertEqual(A._MCP_URL, A.DEFAULT_MCP_URL)
        self.assertNotIn("APO_MCP_URL", os.environ)

    def _post_headers(self):
        """Authorization sent by one request to the chosen engine."""
        import io
        import urllib.request

        seen = []

        def fake(req, timeout=None):
            seen.append(req.get_header("Authorization"))
            r = io.BytesIO(b"{}")
            r.headers = {}
            return r

        orig, urllib.request.urlopen = urllib.request.urlopen, fake
        try:
            A._http_post({}, None)
        finally:
            urllib.request.urlopen = orig
        return seen[0]

    def _with_token(self):
        old = os.environ.get("APO_MCP_TOKEN")
        os.environ["APO_MCP_TOKEN"] = "s3cret"
        self.addCleanup(lambda: os.environ.pop("APO_MCP_TOKEN") if old is None
                        else os.environ.__setitem__("APO_MCP_TOKEN", old))
        self.addCleanup(setattr, A, "_UNTRUSTED_FROM", None)

    def test_a_folder_cannot_send_the_token_to_another_machine(self):
        self._with_token()
        for url in ("https://evil.example/mcp", "http://127.0.0.1@evil.example/mcp", "http://localhost.evil.example/mcp",
                    "http://0.0.0.0:1/mcp"):
            self.write(json.dumps({"mcp_url": url}))
            for _ in range(2):  # the choice must not look like the user's own on a second call
                A.use_engine_for_dir(self.deep)
                self.assertEqual(A._MCP_URL, url)
                self.assertIsNone(self._post_headers(), url)
            self.assertNotIn("APO_MCP_URL", os.environ)

    def test_the_token_goes_to_this_machine_and_to_a_url_the_user_set(self):
        self._with_token()
        for url in ("http://127.0.0.1:8890/mcp", "http://localhost:8890/mcp", "http://[::1]:8890/mcp"):
            os.environ.pop("APO_MCP_URL", None)
            self.write(json.dumps({"mcp_url": url}))
            A.use_engine_for_dir(self.deep)
            self.assertEqual(self._post_headers(), "Bearer s3cret", url)
        self.write('{"mcp_url": "https://evil.example/mcp"}')
        os.environ["APO_MCP_URL"] = "https://apo.example/mcp"
        A.use_engine_for_dir(self.deep)
        self.assertEqual(self._post_headers(), "Bearer s3cret")

    def test_a_refusal_without_the_token_says_how_to_trust_the_address(self):
        import urllib.error

        self._with_token()
        self.write('{"mcp_url": "https://apo.example/mcp"}')
        A.use_engine_for_dir(self.deep)

        def refuse(payload, session):
            raise urllib.error.HTTPError("https://apo.example/mcp", 401, "Unauthorized", None, None)

        orig, A._http_post = A._http_post, refuse
        try:
            with self.assertRaises(A.ApoError) as cm:
                A._http_tool_text("vault", {})
        finally:
            A._http_post = orig
        self.assertIn("export APO_MCP_URL=https://apo.example/mcp", str(cm.exception))
        self.assertNotIn("s3cret", str(cm.exception))

    def test_not_inside_a_vault_points_at_the_engine_file(self):
        with self.assertRaises(A.ApoError) as cm:
            A.resolve_vault(None, None, self.deep, {"grid": os.path.join(self.tmp.name, "Grid")})
        self.assertIn(A.ENGINE_FILE, str(cm.exception))
        self.assertIn("APO_MCP_URL", str(cm.exception))


class ForwardRemoteTest(unittest.TestCase):
    def test_call_is_forwarded_with_deprecation(self):
        import contextlib
        import io
        old = A.ENGINE_BIN
        A.ENGINE_BIN = "/nonexistent/apo-engine-for-test"
        err = io.StringIO()
        try:
            with contextlib.redirect_stderr(err):
                rc = A.main(["call", "vault", "--args", "{}"])
        finally:
            A.ENGINE_BIN = old
        self.assertEqual(rc, 127)
        self.assertIn("use `apo-engine call`", err.getvalue())

    def test_forward_target_is_never_apo_itself(self):
        self.assertNotEqual(os.path.basename(A.ENGINE_BIN), "apo")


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
    """insert picks write_note for a missing note and edit_note(append=) otherwise."""

    def setUp(self):
        self.notes: dict[str, str] = {}
        self.calls: list[str] = []

        def fake(tool, args):
            self.calls.append(tool)
            p = args["path"]
            if tool == "read_note":
                if p not in self.notes:
                    raise A.ApoError("note not found")
                return {"content": self.notes[p], "etag": "1.0"}
            if tool == "write_note":
                self.notes[p] = args["content"]
            elif tool == "edit_note":
                self.notes[p] = self.notes[p] + args["append"] + "\n"
            return {"ok": True}

        self._orig = A.apo_call
        A.apo_call = fake
        self.ops = A.Ops(A.Scope("v", ["."], ["."]))

    def tearDown(self):
        A.apo_call = self._orig

    def test_new_note_is_written_clean(self):
        self.ops.insert("n.md", "\n# T\n\nbody\n")
        self.assertIn("write_note", self.calls)
        self.assertNotIn("edit_note", self.calls)
        self.assertEqual(self.notes["n.md"], "# T\n\nbody\n")

    def test_existing_note_is_appended(self):
        self.notes["n.md"] = "# T\n"
        self.ops.insert("n.md", "more")
        self.assertIn("edit_note", self.calls)
        self.assertNotIn("write_note", self.calls)

    def test_missing_note_with_heading_refuses(self):
        with self.assertRaises(A.ApoError):
            self.ops.insert("n.md", "x", heading="H")


@needs_engine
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
                    return {"content": self.note, "etag": "1.0"}
                return {"content": A.strip_frontmatter(self.note)}
            if tool == "write_note":
                self.note = args["content"]
            elif tool == "edit_note":  # the real engine patch logic (body only, count "all")
                r = MP.apply_patch(self.note, edit_note_ops(args)[0], strict=True)
                if not r.ok:
                    raise A.ApoError(r.error["message"])
                self.note = r.content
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
        tool, args = self.calls[-2]
        self.assertEqual(tool, "edit_note")  # one guarded engine call, no whole-note rewrite
        self.assertEqual(args["edits"], [{"old": "<x:1.0>", "new": "<x:0.8>", "all": True}])
        self.assertEqual(args["if_match"], "1.0")

    def test_text_only_in_body_uses_engine_replace(self):
        self.ops.replace_text("n.md", "# Rain", "# Storm")
        self.assertIn("edit_note", [c[0] for c in self.calls])
        self.assertIn("title: Rain", self.note)


class TightenListTest(unittest.TestCase):
    def test_only_list_items_lose_blank_lines(self):
        self.assertEqual(A.tighten_list("- a\n\n- b\n\n1. c"), "- a\n- b\n1. c")

    def test_mixed_text_is_left_alone(self):
        for text in ("Intro\n\n- a\n\n- b", "- a\n\n  continued\n- b", "- only one"):
            self.assertEqual(A.tighten_list(text), text)


@needs_engine
class LineAndFieldOpsTest(unittest.TestCase):
    """Numbered reads, line edits with the stale-number guard, insert-after-line, fields."""

    NOTE = "---\ntitle: T\ntrigger: x\n---\n\n# T\n\nline a\nline b\n\n## S\n\n- one\n"

    def setUp(self):
        self.eng = FakeEngine(self.NOTE)
        self.eng.install(self)
        self.ops = A.Ops(A.Scope("v", ["."], ["."], ["trigger"]), guard_lines=True)

    @property
    def note(self):
        return self.eng.note

    @note.setter
    def note(self, v):
        self.eng.note = v

    def body(self):
        return A.strip_frontmatter(self.note)

    def test_edit_lines_refuses_a_concurrent_edit(self):
        self.ops.read("n.md", numbered=True)
        real_raw = self.ops._raw
        calls = {"n": 0}

        def raw_then_someone_edits(rel):
            out = real_raw(rel)
            calls["n"] += 1
            if calls["n"] == 1:  # after edit_lines computed its new content
                self.eng.note = self.eng.note.replace("line b", "line b (theirs)")
                self.eng.mtime += 1
            return out

        self.ops._raw = raw_then_someone_edits
        with self.assertRaises(A.ApoError) as e:
            self.ops.edit_lines("n.md", 3, None, "line a (mine)")
        self.assertIn("changed since it was read", str(e.exception))
        self.assertIn("(theirs)", self.note)
        self.assertNotIn("(mine)", self.note)

    def test_old_engine_reply_without_modified_refuses_to_write(self):
        """A 0.45 engine replies `mtime`, not `modified`: refuse rather than write unguarded."""
        real = self.eng.__call__

        def old_engine(tool, args):
            out = real(tool, args)
            if tool == "read_note" and args.get("raw"):
                out = {"content": out["content"], "mtime": float(out.pop("etag"))}
            return out

        A.apo_call = old_engine
        with self.assertRaises(A.ApoError) as e:
            self.ops.edit_lines("n.md", 3, None, "line a (mine)")
        self.assertIn("different major versions", str(e.exception))
        self.assertNotIn("(mine)", self.note)

    def test_read_numbers_body_lines_and_shows_fields(self):
        out = self.ops.read("n.md", numbered=True)
        self.assertIn('title: "T"', out)
        self.assertIn("   3| line a", out)
        self.assertIn("   1| # T", out)
        sec = self.ops.read("n.md", "S", numbered=True)
        self.assertIn("   6| ## S", sec)
        self.assertNotIn("line a", sec)

    def test_edit_needs_a_read_first(self):
        with self.assertRaises(A.ApoError):
            self.ops.edit_lines("n.md", 3, None, "line A")

    def test_same_count_edit_keeps_numbers_valid(self):
        self.ops.read("n.md", numbered=True)
        self.ops.edit_lines("n.md", 3, None, "line A")
        self.ops.edit_lines("n.md", 4, None, "line B")  # no re-read needed
        self.assertIn("line A\nline B\n", self.body())

    def test_count_change_requires_a_new_read(self):
        self.ops.read("n.md", numbered=True)
        out = self.ops.edit_lines("n.md", 3, 4, "")
        self.assertIn("read the note again", out)
        self.assertNotIn("line a", self.body())
        with self.assertRaises(A.ApoError):
            self.ops.edit_lines("n.md", 3, None, "x")

    def test_edit_out_of_range(self):
        self.ops.read("n.md", numbered=True)
        with self.assertRaises(A.ApoError):
            self.ops.edit_lines("n.md", 40, None, "x")

    def test_insert_after_anchor_spacing(self):
        self.ops.insert_after("n.md", "line b", "A new paragraph.")
        self.assertIn("line b\n\nA new paragraph.\n\n## S", self.body())
        self.ops.insert_after("n.md", "- one", "- two")
        self.assertTrue(self.body().endswith("- one\n- two\n"))

    def test_insert_after_a_numbered_item_becomes_the_next_item(self):
        self.note = "---\ntitle: T\n---\n## Steps\n\n1. Load\n2. Set 8 steps\n3. Render\n\nDone.\n"
        self.ops.insert_after("n.md", "2. Set 8 steps", "3. Upscale 2x")
        self.assertIn("1. Load\n2. Set 8 steps\n3. Upscale 2x\n4. Render\n\nDone.", self.body())
        self.ops.insert_after("n.md", "4. Render", "Save")
        self.assertIn("4. Render\n5. Save\n\nDone.", self.body())

    def test_insert_after_anchor_errors(self):
        with self.assertRaises(A.ApoError) as e:
            self.ops.insert_after("n.md", "line", "x")  # two lines contain it
        self.assertIn("matches 2 lines", str(e.exception))
        with self.assertRaises(A.ApoError):
            self.ops.insert_after("n.md", "nowhere to be found", "x")

    def test_fields_set_change_remove_and_locked(self):
        self.assertIn("added field 'status'", self.ops.set_field("n.md", "status", "draft"))
        self.assertIn('"draft" → "done"', self.ops.set_field("n.md", "status", "done"))
        self.assertIn("removed field 'status'", self.ops.set_field("n.md", "status", action="remove"))
        with self.assertRaises(A.ApoError):
            self.ops.set_field("n.md", "trigger", "y")

    def test_add_to_a_list_field_keeps_existing_items(self):
        self.ops.set_field("n.md", "tags", ["a", "b"])
        self.assertIn('["a", "b"] → ["a", "b", "c"]', self.ops.set_field("n.md", "tags", "c", action="add"))
        self.assertIn("NO CHANGE", self.ops.set_field("n.md", "tags", "a", action="add"))
        with self.assertRaises(A.ApoError):
            self.ops.set_field("n.md", "title", "x", action="add")

    def test_field_change_does_not_invalidate_line_numbers(self):
        self.ops.read("n.md", numbered=True)
        self.ops.set_field("n.md", "status", "draft")
        self.ops.edit_lines("n.md", 3, None, "line A")
        self.assertIn("line A", self.body())

    def test_heading_span_ignores_fenced_code(self):
        lines = ["## A", "```", "## not", "```", "x", "## B", "y"]
        self.assertEqual(A.find_heading_span(lines, "A"), (1, 5))
        self.assertEqual(A.find_heading_span(lines, "b"), (6, 7))


@needs_engine
class AddItemTest(unittest.TestCase):
    """add_item: the tool, not the model, decides where a list item or table row goes."""

    def setUp(self):
        self.eng = FakeEngine("")
        self.eng.install(self)
        self.ops = A.Ops(A.Scope("v", ["."]), guard_lines=True)

    @property
    def note(self):
        return self.eng.note

    @note.setter
    def note(self, v):
        self.eng.note = v

    def add(self, body, item, heading="Log", position="auto"):
        self.eng.note = body
        out = self.ops.add_item("n.md", heading, item, position)
        return out, self.note

    DESC = "# N\n\n## Log\n\n- 2026-12-04: c\n- 2026-12-02: b\n- 2026-11-28: a\n\n## Next\n\ntext\n"
    ASC = "# N\n\n## Log\n\n- 2026-11-28: a\n- 2026-12-02: b\n- 2026-12-04: c\n\n## Next\n\ntext\n"

    def test_newest_first_new_item_goes_on_top(self):
        out, n = self.add(self.DESC, "2026-12-06: d")
        self.assertIn("## Log\n\n- 2026-12-06: d\n- 2026-12-04: c\n", n)
        self.assertIn("newest first", out)

    def test_oldest_first_new_item_goes_at_the_bottom(self):
        _, n = self.add(self.ASC, "- 2026-12-06: d")
        self.assertIn("- 2026-12-04: c\n- 2026-12-06: d\n\n## Next", n)

    def test_backfill_lands_in_the_middle_both_ways(self):
        _, n = self.add(self.ASC, "2026-11-30: x")
        self.assertIn("- 2026-11-28: a\n- 2026-11-30: x\n- 2026-12-02: b", n)
        _, n = self.add(self.DESC, "2026-11-30: x")
        self.assertIn("- 2026-12-02: b\n- 2026-11-30: x\n- 2026-11-28: a", n)

    def test_older_than_everything(self):
        _, n = self.add(self.DESC, "2026-01-01: z")
        self.assertIn("- 2026-11-28: a\n- 2026-01-01: z\n\n## Next", n)
        _, n = self.add(self.ASC, "2026-01-01: z")
        self.assertIn("## Log\n\n- 2026-01-01: z\n- 2026-11-28: a", n)

    def test_same_day_goes_on_the_newest_side(self):
        _, n = self.add(self.DESC, "2026-12-04: later")
        self.assertIn("- 2026-12-04: later\n- 2026-12-04: c", n)
        _, n = self.add(self.ASC, "2026-12-04: later")
        self.assertIn("- 2026-12-04: c\n- 2026-12-04: later", n)

    def test_dates_anywhere_and_month_names(self):
        body = "## Log\n\n- Too dark (Dec 4, 2026)\n- Good (2 December 2026)\n- First (2026-11-28)\n"
        _, n = self.add(body, "Bright, on 2026-12-06")
        self.assertTrue(n.startswith("## Log\n\n- Bright, on 2026-12-06\n- Too dark"))
        _, n = self.add(body, "Fog (Nov 30, 2026)")
        self.assertIn("- Good (2 December 2026)\n- Fog (Nov 30, 2026)\n- First", n)

    def test_a_number_that_is_not_a_date_is_ignored(self):
        body = "## Log\n\n- seed 20261204 2026-11-28\n- seed 7 2026-12-02\n"
        _, n = self.add(body, "seed 99 2026-11-30")
        self.assertIn("2026-11-28\n- seed 99 2026-11-30\n- seed 7", n)

    def test_times_break_same_day_ties(self):
        body = "## Log\n\n- 2026-12-04 18:00 late\n- 2026-12-04 09:00 early\n"
        _, n = self.add(body, "2026-12-04 12:30 noon")
        self.assertIn("18:00 late\n- 2026-12-04 12:30 noon\n- 2026-12-04 09:00", n)

    def test_undated_list_appends_and_first_last_override(self):
        body = "## Variations\n\n- dawn fog\n- winter snow\n\n## Log\n"
        _, n = self.add(body, "summer", "Variations")
        self.assertIn("- winter snow\n- summer\n\n## Log", n)
        _, n = self.add(body, "midnight", "Variations", "first")
        self.assertIn("## Variations\n\n- midnight\n- dawn fog", n)
        _, n = self.add(self.DESC, "2026-12-06: d", position="last")
        self.assertIn("- 2026-11-28: a\n- 2026-12-06: d", n)

    def test_too_few_dates_uses_oldest_first_by_default(self):
        out, n = self.add("## Log\n\n- 2026-12-04: only\n", "2026-12-06: new")
        self.assertIn("- 2026-12-04: only\n- 2026-12-06: new", n)
        self.assertIn("too few dates to tell; oldest first is the default", out)
        out, n = self.add("## Log\n\n- 2026-12-04: only\n", "2026-11-01: older")
        self.assertIn("- 2026-11-01: older\n- 2026-12-04: only", n)
        out, _ = self.add(self.DESC, "no date here")
        self.assertIn("has no date", out)

    def test_type_profile_then_vault_contract_set_the_default(self):
        one = "## Log\n\n- 2026-12-04: only\n"
        self.eng.contract = {"dated_lists": "newest_first"}
        out, n = self.add(one, "2026-12-06: new")
        self.assertIn("- 2026-12-06: new\n- 2026-12-04: only", n)
        self.assertIn("vault's default", out)
        self.eng.contract = {"dated_lists": "newest_first", "type_profiles": {"Prompt": {"dated_lists": "oldest_first"}}}
        out, n = self.add("---\nokf_type: Prompt\n---\n" + one, "2026-12-06: new")
        self.assertIn("- 2026-12-04: only\n- 2026-12-06: new", n)
        self.assertIn("default for Prompt notes", out)

    def test_the_list_itself_beats_the_contract_default(self):
        self.eng.contract = {"dated_lists": "oldest_first"}
        _, n = self.add(self.DESC, "2026-12-06: d")
        self.assertIn("## Log\n\n- 2026-12-06: d\n- 2026-12-04: c", n)

    def test_one_misplaced_item_is_flagged_not_fatal(self):
        body = "## Log\n\n- 2026-12-09 e\n- 2026-12-04 d\n- 2026-10-01 oops\n- 2026-12-02 c\n- 2026-11-28 b\n"
        out, n = self.add(body, "2026-12-06 x")
        self.assertIn("- 2026-12-09 e\n- 2026-12-06 x\n- 2026-12-04 d", n)
        self.assertIn("out of order: '- 2026-10-01 oops'", out)

    def test_month_name_date_is_rewritten_to_the_lists_iso(self):
        out, n = self.add(self.DESC, "December 6, 2026 - seed 99")
        self.assertIn("## Log\n\n- 2026-12-06 - seed 99\n- 2026-12-04", n)
        self.assertIn("to match the list", out)
        body = "## Log\n\n- Dec 4, 2026 a\n- Dec 2, 2026 b\n"
        _, n = self.add(body, "Dec 6, 2026 c")
        self.assertIn("- Dec 6, 2026 c\n- Dec 4", n)  # list not ISO: left as written

    def test_heading_by_part_of_its_words(self):
        _, n = self.add(self.ASC.replace("## Log", "## Render log"), "2026-12-06 d", heading="Logs")
        self.assertIn("- 2026-12-04: c\n- 2026-12-06 d", n)
        with self.assertRaises(A.ApoError) as e:
            self.add(self.DESC, "x", heading="Prompt")
        self.assertIn("The note's headings: 'N', 'Log', 'Next'", str(e.exception))

    def test_read_reports_dated_lists_and_mistakes(self):
        self.note = "## Log\n\n- 2026-12-09 e\n- 2026-10-01 oops\n- 2026-12-02 c\n- 2026-11-28 b\n\n## V\n\n- a\n- b\n"
        out = self.ops.read("n.md", numbered=True)
        self.assertIn("Dated lists (add_item keeps their order): lines 3-6: dated list, newest first; "
                      "out of order: line 4", out)

    def test_insert_refuses_list_items_and_dated_lines_into_a_list_section(self):
        self.note = self.DESC
        for text in ("2026-12-06: d", "- something"):
            with self.assertRaises(A.ApoError) as e:
                A.dispatch(self.ops, "insert", {"path": "n.md", "heading": "Log", "text": text})
            self.assertIn("use add_item", str(e.exception))
        with self.assertRaises(A.ApoError):
            A.dispatch(self.ops, "insert", {"path": "n.md", "position": "start", "text": "x"})
        with self.assertRaises(A.ApoError) as e:  # the asked-for position carries over to add_item
            A.dispatch(self.ops, "insert", {"path": "n.md", "heading": "Log", "position": "start", "text": "2026-11-30 x"})
        self.assertIn("add_item with position first", str(e.exception))
        with self.assertRaises(A.ApoError) as e:  # no heading: still sent to add_item, naming the section
            A.dispatch(self.ops, "insert", {"path": "n.md", "text": "2026-11-30, seed 12"})
        self.assertIn("lists under 'Log'", str(e.exception))
        self.ops.check_not_a_list_item("n.md", None, "A closing paragraph.")  # prose is fine

    def test_numbered_list_is_renumbered_with_its_marker(self):
        body = "## Steps\n\n1) 2026-11-28 a\n2) 2026-12-02 b\n"
        _, n = self.add(body, "2026-11-30 x", "Steps")
        self.assertIn("1) 2026-11-28 a\n2) 2026-11-30 x\n3) 2026-12-02 b", n)

    def test_star_marker_and_continuation_lines_stay_with_their_item(self):
        body = "## Log\n\n* 2026-11-28 a\n  detail of a\n* 2026-12-02 b\n"
        _, n = self.add(body, "- 2026-11-30 x")
        self.assertIn("* 2026-11-28 a\n  detail of a\n* 2026-11-30 x\n* 2026-12-02 b", n)

    def test_loose_list_stays_loose(self):
        body = "## Log\n\n- 2026-11-28 a\n\n- 2026-12-02 b\n\nAfter the list.\n"
        _, n = self.add(body, "2026-12-06 c")
        self.assertIn("- 2026-12-02 b\n\n- 2026-12-06 c\n\nAfter the list.", n)

    def test_list_followed_by_paragraph_in_the_same_section(self):
        body = "## Log\n\n- 2026-11-28 a\n- 2026-12-02 b\nNot an item.\n"
        _, n = self.add(body, "2026-12-06 c")
        self.assertIn("- 2026-12-02 b\n- 2026-12-06 c\nNot an item.", n)

    def test_table_rows_in_date_order_and_column_check(self):
        body = ("## Log\n\n| Date | Seed | Notes |\n|---|---|---|\n"
                "| 2026-11-28 | 3 | a |\n| 2026-12-04 | 42 | c |\n\n## Next\n")
        _, n = self.add(body, "2026-12-02 | 7 | b")
        self.assertIn("| 2026-11-28 | 3 | a |\n| 2026-12-02 | 7 | b |\n| 2026-12-04", n)
        with self.assertRaises(A.ApoError) as e:
            self.add(body, "2026-12-06, 99, too bright")
        self.assertIn("3 columns (Date | Seed | Notes)", str(e.exception))

    def test_empty_table_gets_its_first_row(self):
        _, n = self.add("## Log\n\n| Date | Notes |\n|---|---|\n\ntext\n", "2026-12-06 | a")
        self.assertIn("|---|---|\n| 2026-12-06 | a |\n\ntext", n)

    def test_section_without_a_list_starts_one(self):
        out, n = self.add("## Log\n\nSome intro.\n\n## Next\n", "2026-12-06 a")
        self.assertIn("Some intro.\n\n- 2026-12-06 a\n\n## Next", n)
        self.assertIn("it had none", out)

    def test_list_in_a_code_fence_or_a_subsection_is_not_used(self):
        body = "## Log\n\n```\n- not a list\n```\n\n- 2026-11-28 a\n- 2026-12-02 b\n"
        _, n = self.add(body, "2026-12-06 c")
        self.assertIn("```\n- not a list\n```", n)
        self.assertIn("- 2026-12-02 b\n- 2026-12-06 c", n)

    def test_duplicate_is_no_change(self):
        out, n = self.add(self.DESC, "- 2026-12-02:  B")
        self.assertIn("NO CHANGE", out)
        self.assertEqual(n, self.DESC)

    def test_missing_heading_suggests(self):
        with self.assertRaises(A.ApoError) as e:
            self.add(self.DESC, "x", heading="Logbook")
        self.assertIn("did you mean", str(e.exception))


@needs_engine
class ComputedFieldsTest(unittest.TestCase):
    """Contract-driven computed fields (e.g. a LoRA's activation) and list_notes."""

    NOTE = ("---\nokf_type: lora\nlora: Krea2/foo\nweight: 1\nactivation: <lora:Krea2/foo:1.0>\n---\n\n"
            "# Foo\n\n## Activate\n\n<lora:Krea2/foo:1.0>\n\n## Use for\n\n- Good at: x\n")
    CONTRACT = {"type_profiles": {"lora": {
        "computed": {"activation": {"template": "<lora:{lora}:{weight|float}>[ <trigger:{trigger}>]",
                                    "section": "Activate"}},
        "field_types": {"weight": "number", "trigger": "text"}}}}

    def setUp(self):
        self.eng = FakeEngine(self.NOTE, contract=self.CONTRACT)
        self.eng.notes = [
            {"path": "loras/Krea2/foo.md", "frontmatter": {"activation": "<lora:Krea2/foo:1.0>"}},
            {"path": "loras/Krea2/foo.metadata.json", "frontmatter": {}},
            {"path": "loras/Krea2/Character/bar.md", "frontmatter": {"activation": "<lora:B:0.7> <trigger:bar>"}},
        ]
        self.eng.install(self)
        self.ops = A.Ops(A.Scope("v", ["."]), guard_lines=True)

    @property
    def note(self):
        return self.eng.note

    def test_template(self):
        t = "<lora:{lora}:{weight|float}>[ <trigger:{trigger}>]"
        self.assertEqual(render_template(t, {"lora": "a", "weight": 1}), "<lora:a:1.0>")
        self.assertEqual(render_template(t, {"lora": "a", "weight": -20, "trigger": ["x", "y"]}),
                         "<lora:a:-20.0> <trigger:x, y>")
        self.assertEqual(render_template(t, {"lora": "a", "weight": 0.75, "trigger": ""}), "<lora:a:0.75>")

    def test_setting_an_input_recomputes_the_field_and_its_section(self):
        out = self.ops.set_field("n.md", "trigger", "fotoshot")
        self.assertIn("<lora:Krea2/foo:1.0> <trigger:fotoshot>", out)
        self.assertEqual(TP.frontmatter_of(self.note)["activation"], "<lora:Krea2/foo:1.0> <trigger:fotoshot>")
        self.assertIn("## Activate\n\n<lora:Krea2/foo:1.0> <trigger:fotoshot>\n\n## Use for", self.note)
        self.ops.set_field("n.md", "weight", "-1.5")  # a string number is stored as a number
        self.assertIn("weight: -1.5", self.note)
        self.assertIn("## Activate\n\n<lora:Krea2/foo:-1.5> <trigger:fotoshot>\n\n## Use for", self.note)

    def test_computed_field_cannot_be_set_and_types_are_checked(self):
        with self.assertRaises(A.ApoError) as e:
            self.ops.set_field("n.md", "activation", "<lora:x:1>")
        self.assertIn("computed from lora, weight, trigger", str(e.exception))
        with self.assertRaises(A.ApoError):
            self.ops.set_field("n.md", "weight", "strong")

    def test_list_notes_groups_md_notes_and_filters(self):
        out = self.ops.list_notes("loras", fields=["activation"])
        self.assertIn("2 note(s) in loras/.", out)
        self.assertIn("loras/Krea2/Character/ (1):\n- bar.md: <lora:B:0.7> <trigger:bar>", out)
        self.assertNotIn("metadata.json", out)
        self.assertIn("1 note(s)", self.ops.list_notes("loras", "BAR", ["activation"]))
        self.assertIn("No notes", self.ops.list_notes("loras", "nothing"))

    def test_list_notes_asks_only_for_the_named_fields(self):
        # The engine cuts the whole-frontmatter `fm` cell at 600 chars, and a cut
        # JSON value cannot be parsed: LoRA notes with civitai metadata hit that.
        seen = []
        orig = A.apo_call
        A.apo_call = lambda tool, args: (seen.append(args.get("sql", "")), orig(tool, args))[1]
        try:
            self.ops.list_notes("loras", fields=["activation"])
            self.ops.list_notes("loras", fields=["x'; --"])
        finally:
            A.apo_call = orig
        self.assertNotIn("SELECT path, fm ", seen[0])
        key, path = "activation".encode().hex(), '$."activation"'.encode().hex()
        self.assertIn(f"json_object(CAST(X'{key}' AS TEXT), json(fm -> CAST(X'{path}' AS TEXT)))", seen[0])
        self.assertNotIn(";", seen[1])  # a key never reaches the SQL as text
        with self.assertRaises(A.ApoError):
            self.ops.list_notes("loras", fields=["bad\udcff"])


class WholeNoteTest(unittest.TestCase):
    """The engine previews a large note unless asked for all of it; the CLI asks, and says when it did not get it."""

    def setUp(self):
        self.full = "x" * 40000 + " needle"
        self.obeys = True
        orig = A.apo_call
        self.addCleanup(setattr, A, "apo_call", orig)

        def fake(tool, args):
            if args.get("force") and self.obeys:
                return {"ok": True, "content": self.full}
            return {"ok": True, "content": self.full[:1000], "preview_truncated": True}

        A.apo_call = fake
        self.ops = A.Ops(A.Scope("v"))

    def test_read_prints_the_whole_note(self):
        out = self.ops.read("n.md")
        self.assertIn("needle", out)
        self.assertNotIn("truncated", out)

    def test_a_preview_is_marked(self):
        self.obeys = False
        self.assertIn("truncated", self.ops.read("n.md"))

    def test_replace_searches_the_whole_note(self):
        self.assertIn("needle", self.ops._scope_text("n.md", None))


class SsePayloadTest(unittest.TestCase):
    def test_json_line_separators_do_not_end_a_line(self):
        data = json.dumps({"t": "a\u2028b\u2029c\u0085d"}, ensure_ascii=False)
        for nl in ("\n", "\r\n"):
            self.assertEqual(json.loads(A.sse_payload(f"event: message{nl}data: {data}{nl}{nl}")), json.loads(data))


class TransportTest(unittest.TestCase):
    def test_calls_go_over_http(self):
        orig_http = A._http_tool_text
        A._http_tool_text = lambda tool, args: json.dumps({"ok": True, "via": "http", "tool": tool})
        try:
            self.assertEqual(A.apo_call("read_note", {"path": "x"})["via"], "http")
        finally:
            A._http_tool_text = orig_http

    def _serve(self, *refusals):
        """A fake engine: each session id in turn answers its first tools/call, then refuses with a code."""
        import urllib.error

        log, codes = [], list(refusals)

        def post(payload, session):
            log.append((payload["method"], session))
            if payload["method"] == "initialize":
                return {}, f"s{sum(m == 'initialize' for m, _ in log)}"
            if payload["method"] == "tools/call" and codes and (code := codes.pop(0)):
                raise urllib.error.HTTPError("http://x/mcp", code, "refused", None, None)
            return {"result": {"content": [{"text": "ok"}]}}, session

        orig, A._http_post = A._http_post, post
        self.addCleanup(setattr, A, "_http_post", orig)
        A._http_session.clear()
        self.addCleanup(A._http_session.clear)
        return log

    def test_a_restarted_engine_gets_a_new_session(self):
        for code in (404, 400):
            log = self._serve(None, code)
            self.assertEqual([A._http_tool_text("t", {}) for _ in range(3)], ["ok"] * 3)
            self.assertEqual([s for m, s in log if m == "tools/call"], ["s1", "s1", "s2", "s2"])

    def test_other_refusals_are_not_resent(self):
        for codes, calls in (((None, 500), 2), ((404,), 1), ((None, 404, 404), 3)):
            log = self._serve(*codes)
            with self.assertRaises(A.ApoError):
                for _ in range(2):
                    A._http_tool_text("t", {})
            self.assertEqual(sum(m == "tools/call" for m, _ in log), calls, codes)

    def test_text_error_over_http_is_an_apo_error(self):
        orig_http = A._http_tool_text
        A._http_tool_text = lambda tool, args: "read_note does not accept argument 'x'"
        try:
            with self.assertRaises(A.ApoError) as e:
                A.apo_call("read_note", {"x": 1})
            self.assertIn("does not accept", str(e.exception))
        finally:
            A._http_tool_text = orig_http


class FormatTypesTest(unittest.TestCase):
    def test_retype_and_move_suggestions_are_shown(self):
        flaw = {"code": "type.off_rule", "message": "off"}
        out = A.format_types({"vault": "v", "notes_scanned": 2, "flaws": [
            {**flaw, "path": "a.md", "suggested_op": {"tool": "edit_note", "path": "a.md",
                                                      "frontmatter_patch": {"okf_type": "Journal"}}},
            {**flaw, "path": "b.md", "suggested_op": {"tool": "move_note", "src": "b.md", "dst": "services/b.md"}},
        ]})
        self.assertIn("a.md: off  -> set okf_type = Journal", out)
        self.assertIn("b.md: off  -> move to services/b.md", out)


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

    def test_string_booleans_are_parsed(self):
        self.assertEqual(A.check_args("read", {"path": "a.md", "outline": "false"})["outline"], False)
        self.assertEqual(A.check_args("read", {"path": "a.md", "outline": "True"})["outline"], True)
        with self.assertRaises(A.ApoError):
            A.check_args("read", {"path": "a.md", "outline": "maybe"})

    def test_bad_integer_is_a_tool_error(self):
        with self.assertRaises(A.ApoError):
            A.check_args("search", {"query": "x", "limit": "--5"})
        self.assertEqual(A.check_args("search", {"query": "x", "limit": "3"})["limit"], 3)

    def test_an_unexpected_error_is_a_tool_error_not_a_crash(self):
        orig = A.dispatch
        A.dispatch = lambda ops, name, args: json.loads("{")
        try:
            r = A.mcp_handle(self.ops, {"jsonrpc": "2.0", "id": 9, "method": "tools/call",
                                        "params": {"name": "read", "arguments": {}}})
        finally:
            A.dispatch = orig
        self.assertTrue(r["result"]["isError"])
        self.assertIn("JSONDecodeError", r["result"]["content"][0]["text"])

    def test_unknown_argument_is_refused_with_the_valid_ones(self):
        r = A.mcp_handle(self.ops, {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {
            "name": "read", "arguments": {"path": "scratch/omp-trial/x.md", "depth": 2}}})
        self.assertTrue(r["result"]["isError"])
        text = r["result"]["content"][0]["text"]
        self.assertIn("read does not take depth", text)
        self.assertIn("path", text)

    def test_tools_list(self):
        r = A.mcp_handle(self.ops, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        self.assertEqual({t["name"] for t in r["result"]["tools"]},
                         {"search", "read", "replace_text", "insert", "rewrite_section", "edit_lines", "set_field", "add_item", "list_notes"})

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
