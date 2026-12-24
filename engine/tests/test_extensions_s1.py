"""D24 S1: auth, rerank, telemetry and projection load as extensions; off means off."""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from unittest import mock

from apo_engine import extensions as ex
from apo_engine import ops


def _with(selection: str):
    """Rebuild the registry from the real entry points under ``APO_EXTENSIONS=selection``."""
    ex.reset()
    with mock.patch.dict(os.environ, {ex.ENV: selection}):
        return ex.registry()


class BuiltinsTest(unittest.TestCase):
    def tearDown(self):
        ex.reset()

    def test_s1_builtins_are_registered_entry_points(self):
        reg = _with("all")
        for name in ("auth", "rerank", "telemetry", "projection"):
            self.assertIn(name, reg, name)

    def test_none_loads_nothing(self):
        self.assertEqual(_with("none").names(), [])


class DisabledSurfaceTest(unittest.TestCase):
    """Frozen surface owned by an unloaded extension refuses, naming the extension."""

    def tearDown(self):
        ex.reset()

    def test_vault_actions_refuse_with_extension_disabled(self):
        _with("none")
        for action, owner in (("stats", "telemetry"), ("merge", "projection"),
                              ("project", "projection"), ("grammar", "projection")):
            out = ops.vault_op(action, op="write")
            self.assertFalse(out["ok"], action)
            self.assertEqual(out["error"], "extension_disabled", action)
            self.assertEqual(out["extension"], owner, action)

    def test_loaded_extension_handles_its_action(self):
        _with("projection")
        out = ops.vault_op("merge")
        self.assertNotEqual(out.get("error"), "extension_disabled")

    def test_core_actions_work_with_nothing_loaded(self):
        _with("none")
        self.assertTrue(ops.vault_op("list")["ok"])

    def test_no_reranker_when_rerank_is_not_loaded(self):
        from apo_engine import config

        with mock.patch.object(config, "RERANK", True):
            _with("none")
            self.assertIsNone(ex.reranker())
            _with("rerank")
            self.assertEqual(ex.reranker().name, "rerank")

    def test_cli_commands_follow_the_extension(self):
        import argparse

        for selection, present in (("rerank,projection", True), ("none", False)):
            _with(selection)
            p = argparse.ArgumentParser()
            sub = p.add_subparsers(dest="cmd")
            ex.cli_commands(sub)
            self.assertEqual({"search-eval", "check-evals", "desk-project"} <= set(sub.choices), present, selection)

    def test_telemetry_event_is_a_no_op_without_telemetry(self):
        _with("none")
        ex.emit("tool_call", {"collection": "x", "tool": "read_note", "ok": True})  # must not raise


class AuthFailsClosedTest(unittest.TestCase):
    """APO_MCP_AUTH set but no auth extension: the server must not start open."""

    def _import_server(self, extensions: str) -> subprocess.CompletedProcess:
        env = {**os.environ, "APO_EXTENSIONS": extensions, "APO_MCP_AUTH": "token",
               "APO_MCP_TOKENS_FILE": os.devnull}
        return subprocess.run(
            [sys.executable, "-c", "import apo_engine.mcp.server"],
            env=env, capture_output=True, text=True, timeout=120,
        )

    def test_refuses_to_start_without_the_auth_extension(self):
        proc = self._import_server("none")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("refusing to start unauthenticated", proc.stderr)


if __name__ == "__main__":
    unittest.main()
