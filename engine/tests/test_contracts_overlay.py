"""Contracts overlay outside the vault (G1) + folder-scoped link fields."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from apo_engine import config, core, embeddings, links, ops, vault_contracts, vault_remotes, vaults
from apo_engine.okf import contract as okf_contract
from test_search_vaults_fanout import _fake_embed

SCOPED_CONTRACT = """\
okf_contract_version: 1
core_required: []
core_soft: []
link_fields:
  - {key: related, kind: related}
  - {key: app_ids, kind: app, under: apps/}
  - {key: rule_ids, kind: rule, under: rules}
  - {key: track_ids, kind: track, under: tracks/, folder_note: track}
"""


def _write(root: Path, rel: str, text: str) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


class _RegistryCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        vaults._vault_id_cache.clear()
        okf_contract.clear_contract_cache()
        self.root = self.tmp / "product"
        self.root.mkdir()
        self.overlay = self.tmp / "overlay" / "product"
        self.overlay.mkdir(parents=True)
        self.reg = self.tmp / "vaults.json"
        self.reg.write_text(json.dumps({
            "default": "product",
            "vaults": {"product": {
                "root": str(self.root), "index": str(self.tmp / "product.db"),
                "read_only": True, "contracts": str(self.overlay),
            }},
        }), encoding="utf-8")
        self._env = mock.patch.dict(os.environ, {"APO_VAULTS": str(self.reg)}, clear=False)
        self._env.start()
        vaults.invalidate_bindings_cache()

    def tearDown(self):
        self._env.stop()
        vaults.invalidate_bindings_cache()
        okf_contract.clear_contract_cache()
        core.writer_close()
        core.reader_close(index_key="")
        shutil.rmtree(self.tmp, ignore_errors=True)

    def binding(self) -> vaults.VaultBinding:
        _d, bindings = vaults.load_bindings()
        return bindings["product"]


class OverlayLookupTests(_RegistryCase):
    def test_binding_carries_overlay_dir(self):
        self.assertEqual(self.binding().contracts, self.overlay.resolve())

    def test_overlay_wins_per_file_and_repo_fills_the_rest(self):
        _write(self.root, "system/contracts/okf-contract.yaml", "link_fields: []\n")
        _write(self.root, "system/contracts/git-contract.yaml", "enabled: true\n")
        over = _write(self.overlay, "okf-contract.yaml", SCOPED_CONTRACT).resolve()
        root = self.root.resolve()
        self.assertEqual(vault_contracts.contract_path(root, "okf-contract"), over)
        self.assertEqual(vault_contracts.contract_path(root, "git-contract"),
                         root / "system/contracts/git-contract.yaml")
        self.assertEqual(okf_contract.resolve_contract_path(root), over)
        # Same answer inside a bound context (the indexing path).
        with vaults.bind(self.binding()):
            self.assertEqual(okf_contract.resolve_contract_path(root), over)

    def test_overlay_without_repo_contracts(self):
        over = _write(self.overlay, "okf-contract.schema.yaml", SCOPED_CONTRACT).resolve()
        self.assertEqual(okf_contract.resolve_contract_path(self.root.resolve()), over)

    def test_discover_lists_overlay_source(self):
        _write(self.root, "system/contracts/okf-contract.yaml", "link_fields: []\n")
        _write(self.overlay, "okf-contract.yaml", SCOPED_CONTRACT)
        found = vault_contracts.discover_contracts(self.root)
        self.assertEqual(found["okf-contract"]["source"], "overlay")
        self.assertEqual(found["okf-contract"]["overrides"], "system/contracts/okf-contract.yaml")

    def test_get_contract_switches_when_overlay_appears(self):
        _write(self.root, "system/contracts/okf-contract.yaml", "link_fields: []\n")
        root = self.root.resolve()
        self.assertEqual(okf_contract.get_contract(root).link_fields, [])
        _write(self.overlay, "okf-contract.yaml", SCOPED_CONTRACT)
        self.assertIn(("app_ids", "app"), okf_contract.get_contract(root).link_fields)

    def test_unregistered_root_has_no_overlay(self):
        other = self.tmp / "other"
        other.mkdir()
        self.assertIsNone(vault_remotes.contracts_overlay_dir(other))


class ScopeParseTests(unittest.TestCase):
    def _load(self, text: str) -> okf_contract.OkfContract:
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        p = d / "okf-contract.yaml"
        p.write_text(text, encoding="utf-8")
        return okf_contract.load_contract(p)

    def test_under_and_folder_note(self):
        c = self._load(SCOPED_CONTRACT)
        self.assertIn(("app_ids", "app"), c.link_fields)
        self.assertEqual(okf_contract.link_scopes_for(c, "any.md"), {
            "app_ids": ("apps/", None),
            "rule_ids": ("rules/", None),
            "track_ids": ("tracks/", "track"),
        })

    def test_path_rule_scopes_extend_top_level(self):
        c = self._load(SCOPED_CONTRACT + "path_rules:\n  - match: 'tracks/**'\n"
                       "    link_fields:\n      - {key: flow_ids, kind: flow, under: flows/}\n")
        self.assertIn("flow_ids", okf_contract.link_scopes_for(c, "tracks/a/track.md"))
        self.assertNotIn("flow_ids", okf_contract.link_scopes_for(c, "apps/a.md"))

    def test_scope_changes_fingerprint(self):
        a = self._load("link_fields:\n  - {key: app_ids, kind: app}\n")
        b = self._load("link_fields:\n  - {key: app_ids, kind: app, under: apps/}\n")
        self.assertNotEqual(okf_contract.link_fields_fingerprint(a),
                            okf_contract.link_fields_fingerprint(b))

    def test_bad_scope_is_a_finding(self):
        findings = okf_contract.check_contract({"link_fields": [
            {"key": "app_ids", "kind": "app", "under": ["apps"]},
            {"key": "track_ids", "kind": "track", "under": "../x", "folder_note": "Track Note"},
        ]})
        fields = sorted(f["field"] for f in findings)
        self.assertEqual(fields, ["link_fields[0].under", "link_fields[1].folder_note",
                                  "link_fields[1].under"])

    def test_extract_emits_scoped_rows(self):
        fm = {"app_ids": ["billing"], "related": ["[[x]]"]}
        out = links.extract_links(
            "n.md", "---\napp_ids:\n  - billing\n---\n", fm,
            link_fields=(("related", "related"), ("app_ids", "app")),
            link_scopes={"app_ids": ("apps/", None)},
        )
        app = [l for l in out if l.kind == "app"][0]
        self.assertEqual((app.mode, app.target_key, app.scope, app.scope_note),
                         ("scoped", "billing", "apps/", None))
        rel = [l for l in out if l.kind == "related"][0]
        self.assertEqual(rel.mode, "name")


class ScopedResolutionTests(_RegistryCase):
    def setUp(self):
        super().setUp()
        _write(self.overlay, "okf-contract.yaml", SCOPED_CONTRACT)
        r = self.root
        _write(r, "apps/billing/billing.md", "# billing app\n")
        _write(r, "apps/billing/graphql.md", "# graphql\n")
        _write(r, "apps/billing-legacy.md", "# legacy app\n")
        _write(r, "context/repos/billing.md", "# billing repo context\n")
        _write(r, "context/repos/billing-legacy.md", "# legacy repo context\n")
        _write(r, "tracks/t1/track.md", "# t1\n")
        _write(r, "tracks/t1/spec.md", "# t1 spec\n")
        _write(r, "rules/billing/r1.md", "# r1\n")
        _write(r, "flows/signup.md",
               "---\ntitle: Signup\napp_ids:\n  - billing\n  - billing-legacy\n"
               "track_ids:\n  - t1\n  - t2\nrule_ids:\n  - r1\n  - missing\n---\n\n# Signup\n")
        self._patches = [
            mock.patch.object(embeddings, "embed", _fake_embed),
            mock.patch.object(config, "SEARCH_EXCLUDE_DEFAULT", []),
        ]
        for p in self._patches:
            p.start()
        with vaults.bind(self.binding()):
            core.index_vault(rebuild=True, verbose=False)

    def tearDown(self):
        for p in reversed(self._patches):
            p.stop()
        super().tearDown()

    def _out(self) -> dict[str, dict]:
        out = ops.graph_neighbors("flows/signup.md", vault="product", direction="out")
        self.assertTrue(out["ok"], out)
        return {f'{e["kind"]}:{e["to"]}': e["status"] for e in out["edges"]}

    def test_ids_resolve_inside_their_folder(self):
        got = self._out()
        self.assertEqual(got["app:apps/billing/billing.md"], "resolved")
        self.assertEqual(got["app:apps/billing-legacy.md"], "resolved")
        self.assertEqual(got["track:tracks/t1/track.md"], "resolved")
        self.assertEqual(got["rule:rules/billing/r1.md"], "resolved")
        self.assertEqual(got["track:t2.md"], "dangling")
        self.assertEqual(got["rule:missing.md"], "dangling")

    def test_inbound_from_scoped_relation(self):
        out = ops.graph_neighbors("apps/billing/billing.md", vault="product", direction="in")
        self.assertIn(("flows/signup.md", "app"), {(e["from"], e["kind"]) for e in out["edges"]})

    def test_late_folder_note_resolves_on_reindex(self):
        _write(self.root, "tracks/t2/track.md", "# t2\n")
        with vaults.bind(self.binding()):
            core.index_vault(rebuild=False, verbose=False)
        self.assertEqual(self._out()["track:tracks/t2/track.md"], "resolved")

    def _plan(self, src: str, dst: str):
        from apo_engine import link_rewrite

        with vaults.bind(self.binding()):  # the vault is read-only: plan the move, do not apply it
            return link_rewrite.plan_move(self.root, src, dst, reader=None)

    def test_move_rewrites_scoped_id(self):
        # context/repos/billing-legacy.md shares the stem outside apps/: only the scoped id follows.
        plan = self._plan("apps/billing-legacy.md", "apps/billing-old.md")
        self.assertEqual(plan.problems, [])
        after = plan.edits["flows/signup.md"].after
        self.assertIn("  - billing-old\n", after)
        self.assertNotIn("billing-legacy\n", after)

    def test_move_rewrites_folder_note_id(self):
        plan = self._plan("tracks/t1/track.md", "tracks/t9/track.md")
        self.assertEqual(plan.problems, [])
        self.assertIn("  - t9\n", plan.edits["flows/signup.md"].after)

    def test_move_out_of_scope_is_a_problem(self):
        plan = self._plan("apps/billing-legacy.md", "archive/billing-legacy.md")
        self.assertTrue(any("app_ids" in p for p in plan.problems), plan.problems)
        self.assertNotIn("flows/signup.md", plan.edits)

    def test_two_candidates_in_scope_are_ambiguous(self):
        _write(self.root, "rules/other/r1.md", "# r1 again\n")
        with vaults.bind(self.binding()):
            core.index_vault(rebuild=False, verbose=False)
        self.assertEqual(self._out()["rule:r1.md"], "ambiguous")


if __name__ == "__main__":
    unittest.main()
