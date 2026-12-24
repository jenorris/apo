"""D25: hints[] replaces tip, flaws[] and suggestions in replies (no dual-emit)."""

from __future__ import annotations

import os
import unittest
from unittest import mock

import pytest

from apo_engine import extensions as ex
from apo_engine import hints


def _flaw(code, severity="warn", **kw):
    return {"code": code, "severity": severity, "path": kw.pop("path", "a.md"), "message": f"m {code}", **kw}


class FinalizeTest(unittest.TestCase):
    def setUp(self):
        self._env = mock.patch.dict(os.environ, {ex.ENV: "none"})
        self._env.start()
        ex.reset()

    def tearDown(self):
        self._env.stop()
        ex.reset()

    def test_old_keys_become_hints_and_are_removed(self):
        reply = {"ok": True, "path": "a.md", "tip": "use mode=toc", "flaws": [_flaw("link.broken")], "flaws_total": 1}
        out = hints.finalize(reply, tool="read_note")
        self.assertFalse(set(hints.LEGACY_KEYS) & set(out))
        self.assertEqual([h["code"] for h in out["hints"]], ["link.broken", "core.tip"])
        self.assertEqual(out["hints"][0]["why"], "m link.broken")
        self.assertEqual(out["hints"][0]["confidence"], "high")  # warn -> high
        # Defaults are omitted on the wire: medium confidence and core source.
        self.assertNotIn("source", out["hints"][1])
        self.assertNotIn("confidence", out["hints"][1])
        self.assertEqual(out["hints"][0]["source"], "lint")

    def test_no_hints_key_when_there_is_nothing_to_say(self):
        out = hints.finalize({"ok": True, "path": "a.md"}, tool="read_note")
        self.assertNotIn("hints", out)

    def test_rank_then_cap_with_more_count(self):
        flaws = [_flaw("x.info", "info"), _flaw("x.err", "error"), _flaw("x.warn", "warn"), _flaw("x.info2", "info")]
        out = hints.finalize({"ok": True, "flaws": flaws}, tool="write_note")
        self.assertEqual([h["code"] for h in out["hints"]], ["x.err", "x.warn", "x.info"])
        self.assertEqual(out["hints_more"], 1)

    def test_cap_is_configurable_and_zero_means_no_cap(self):
        flaws = [_flaw(f"c.{i}") for i in range(5)]
        with mock.patch.dict(os.environ, {"APO_HINTS_MAX": "2"}):
            self.assertEqual(len(hints.finalize({"flaws": list(flaws)}, tool="t")["hints"]), 2)
        with mock.patch.dict(os.environ, {"APO_HINTS_MAX": "0"}):
            out = hints.finalize({"flaws": list(flaws)}, tool="t")
            self.assertEqual(len(out["hints"]), 5)
            self.assertNotIn("hints_more", out)

    def test_auto_fixes_do_not_count_against_the_cap(self):
        fixed = [_flaw(f"fmt.{i}", "info", status="fixed") for i in range(4)]
        open_ = [_flaw(f"open.{i}") for i in range(4)]
        out = hints.finalize({"flaws": open_ + fixed}, tool="write_note")
        self.assertEqual(sum(h.get("status") == "fixed" for h in out["hints"]), 4)
        self.assertEqual(sum(h.get("status") != "fixed" for h in out["hints"]), 3)
        self.assertEqual(out["hints_more"], 1)
        self.assertTrue(all("suggested_op" not in h for h in out["hints"] if h.get("status") == "fixed"))

    def test_refusals_carry_hints(self):
        reply = {"ok": False, "error": "not_found", "suggestions": ["notes/a.md", "other:b.md"], "tip": "did you mean"}
        out = hints.finalize(reply, tool="read_note")
        self.assertFalse(out["ok"])
        self.assertNotIn("suggestions", out)
        ops = [h["suggested_op"] for h in out["hints"] if h["code"] == "path.did_you_mean"]
        self.assertEqual(ops, [{"tool": "read_note", "path": "notes/a.md"}, {"tool": "read_note", "path": "other:b.md"}])

    def test_query_hint_becomes_a_hint(self):
        out = hints.finalize({"ok": True, "rows": [], "hint": "status holds: open, done"}, tool="query")
        self.assertEqual(out["hints"][0]["code"], "query.hint")

    def test_duplicates_collapse(self):
        out = hints.finalize({"flaws": [_flaw("d.x"), _flaw("d.x")]}, tool="t")
        self.assertEqual(len(out["hints"]), 1)

    def test_list_replies_are_not_capped_and_keep_a_total(self):
        flaws = [_flaw(f"l.{i}") for i in range(6)]
        out = hints.finalize({"ok": True, "action": "lint", "flaws": flaws, "flaws_total": 40}, tool="vault", capped=False)
        self.assertEqual(len(out["hints"]), 6)
        self.assertEqual(out["hints_total"], 40)
        self.assertNotIn("hints_more", out)

    def test_source_follows_the_flaw_family(self):
        codes = {"okf.missing_field": "okf", "type.unregistered": "okf", "field.computed": "okf",
                 "history.sidecar_invalid": "history", "mermaid.parse": "mermaid", "archive.eligible": "lint"}
        out = hints.finalize({"flaws": [_flaw(c) for c in codes]}, tool="t", capped=False)
        self.assertEqual({h["code"]: h["source"] for h in out["hints"]}, codes)


class HookTest(unittest.TestCase):
    def tearDown(self):
        ex.reset()

    def _registry(self, *exts):
        ex.reset(ex.Registry(exts, selection="test"))

    def test_extension_hints_are_added_and_a_failing_hook_is_ignored(self):
        class Good(ex.Extension):
            name = "good"

            def hints(self, ctx):
                return [{"code": "good.x", "why": f"seen {ctx['tool']}", "confidence": "low", "source": "good"}]

        class Bad(ex.Extension):
            name = "bad"

            def hints(self, ctx):
                raise RuntimeError("boom")

        self._registry(Bad(), Good())
        out = hints.finalize({"ok": True, "path": "a.md"}, tool="read_note")
        self.assertEqual(out["hints"], [{"code": "good.x", "why": "seen read_note", "confidence": "low", "source": "good"}])

    def test_core_outranks_extensions_at_equal_confidence(self):
        class Ext(ex.Extension):
            name = "zed"

            def hints(self, ctx):
                return [{"code": "a.first", "why": "w", "confidence": "medium", "source": "zed"}]

        self._registry(Ext())
        out = hints.finalize({"tip": "core says"}, tool="t")
        self.assertEqual([h.get("source", "core") for h in out["hints"]], ["core", "zed"])


class WireTest(unittest.TestCase):
    """Over MCP: write replies carry hints, never flaws or tip."""

    @pytest.mark.extensions("lint")
    def test_write_reply_has_hints_not_flaws(self):
        import asyncio

        from apo_engine.mcp import server

        reply = asyncio.run(server.mcp.call_tool(
            "write_note", {"path": "d25/untidy.md", "content": "# Untidy   \n\nTrailing.   \n"})).structured_content
        self.assertTrue(reply["ok"], reply)
        self.assertFalse({"flaws", "tip", "suggestions"} & set(reply))
        (fixed,) = [h for h in reply["hints"] if h["code"] == "format.trailing_ws"]
        self.assertEqual((fixed["status"], fixed["source"]), ("fixed", "lint"))
        self.assertNotIn("path", fixed)  # same as the reply's path


if __name__ == "__main__":
    unittest.main()
