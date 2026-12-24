"""D24 S4: OKF (typed notes, type profiles, link fields) is an extension; off means off."""

from __future__ import annotations

import argparse
import os
import unittest
from pathlib import Path
from unittest import mock

from apo_engine import concepts, links, ops
from apo_engine import extensions as ex

TYPED = "---\ntitle: T\nokf_type: Thread\n---\n\n# T\n"


def _with(selection: str):
    ex.reset()
    with mock.patch.dict(os.environ, {ex.ENV: selection}):
        return ex.registry()


class OkfOffTest(unittest.TestCase):
    def tearDown(self):
        ex.reset()

    def test_concepts_fall_back_without_okf(self):
        _with("none")
        res = concepts.process_concept(vault_root=Path("/nonexistent"), rel_path="t.md", content=TYPED)
        self.assertTrue(res.ok)
        self.assertEqual(res.content, TYPED)
        self.assertEqual(res.as_response_fields(), {})
        self.assertIsNone(concepts.get_contract(Path("/nonexistent")))
        self.assertEqual(concepts.link_fields_for(None, "t.md"), links.DEFAULT_LINK_FIELDS)
        self.assertEqual(concepts.link_scopes_for(None, "t.md"), {})
        self.assertEqual(concepts.registered_types(None), set())
        ops_in = [{"op": "set_field", "field": "status", "value": "open"}]
        self.assertIs(concepts.prepare_ops(None, TYPED, ops_in), ops_in)

    def test_fingerprint_without_okf_matches_okf_for_no_contract(self):
        _with("okf")
        with_okf = concepts.link_fields_fingerprint(None)
        _with("none")
        self.assertEqual(concepts.link_fields_fingerprint(None), with_okf)

    def test_vault_and_admin_surface_refuse_without_okf(self):
        _with("none")
        for action in ("types", "okf_dry_run"):
            out = ops.vault_op(action, contract="x: 1")
            self.assertEqual((out["error"], out["extension"]), ("extension_disabled", "okf"), action)
        from apo_engine.mcp import server

        out = server._okf_types_admin({})
        self.assertEqual((out["error"], out["extension"]), ("extension_disabled", "okf"))

    def test_okf_cli_follows_the_extension(self):
        for selection, present in (("okf", True), ("none", False)):
            _with(selection)
            sub = argparse.ArgumentParser().add_subparsers(dest="cmd")
            ex.cli_commands(sub)
            self.assertEqual("okf" in sub.choices, present, selection)

    def test_okf_service_is_present_by_default(self):
        _with("all")
        self.assertIsNotNone(ex.service("okf"))


if __name__ == "__main__":
    unittest.main()
