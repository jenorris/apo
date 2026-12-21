"""Cross-repo links: GitHub URLs to registered vaults (G2) + read-time resolution (G3)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from apo_engine import config, core, embeddings, links, ops, sql_read, vault_remotes, vaults
from test_search_vaults_fanout import _fake_embed

REMOTES = {
    "acme/compliance": (("", "compliance"),),
    "acme/catalog": (("", "catalog"),),
    "acme/workbench": (("docs/", "workbench-docs"),),
}
GH = "https://github.com/acme"


def _body(text: str, *, self_vault: str = "catalog") -> list[links.Link]:
    return links.extract_links("notes/src.md", text, None, remotes=REMOTES, self_vault=self_vault)


def _field(value: str, *, self_vault: str = "catalog") -> list[links.Link]:
    fm = {"related": [value]}
    text = f"---\nrelated:\n  - {value}\n---\n\nbody\n"
    return links.extract_links("notes/src.md", text, fm, remotes=REMOTES, self_vault=self_vault)


class GithubUrlMatcherTests(unittest.TestCase):
    def test_blob_url_is_foreign_link_to_registered_vault(self):
        [link] = _body(f"See [x]({GH}/compliance/blob/main/obligations/soc2.md).\n")
        self.assertEqual(link.status, "foreign")
        self.assertEqual(link.target_vault, "compliance")
        self.assertEqual(link.target_key, "obligations/soc2")
        self.assertEqual(link.mode, "path")
        self.assertEqual(link.kind, "md_link")

    def test_tree_url_and_any_ref(self):
        [link] = _body(f"[x]({GH}/compliance/tree/1148a61c/obligations/soc2.md)\n")
        self.assertEqual((link.status, link.target_vault, link.target_key),
                         ("foreign", "compliance", "obligations/soc2"))

    def test_anchor_becomes_heading(self):
        [link] = _body(f"[x]({GH}/compliance/blob/main/obligations/soc2.md#evidence-recipe)\n")
        self.assertEqual(link.heading, "evidence-recipe")
        self.assertEqual(link.target_key, "obligations/soc2")

    def test_query_string_and_percent_encoding(self):
        [link] = _body(f"[x]({GH}/compliance/blob/main/a%20b/c.md?plain=1)\n")
        self.assertEqual(link.target_key, "a b/c")

    def test_owner_and_repo_are_case_insensitive(self):
        [link] = _body("[x](https://github.com/Acme/Compliance/blob/main/x.md)\n")
        self.assertEqual(link.target_vault, "compliance")

    def test_vault_path_prefix_is_stripped(self):
        [link] = _body(f"[x]({GH}/workbench/blob/main/docs/reference/dr.md)\n")
        self.assertEqual((link.target_vault, link.target_key), ("workbench-docs", "reference/dr"))

    def test_url_outside_vault_prefix_is_not_a_note_link(self):
        self.assertEqual(_body(f"[x]({GH}/workbench/blob/main/AGENTS.md)\n"), [])
        [link] = _field(f"{GH}/workbench/blob/main/AGENTS.md")
        self.assertEqual(link.status, "external")

    def test_own_repo_url_is_a_local_path_link(self):
        [link] = _body(f"[x]({GH}/catalog/blob/main/systems/aws.md#top)\n", self_vault="catalog")
        self.assertEqual(link.status, "unresolved")
        self.assertIsNone(link.target_vault)
        self.assertEqual((link.mode, link.target_key, link.heading), ("path", "systems/aws", "top"))

    def test_unregistered_repo_keeps_todays_behavior(self):
        self.assertEqual(_body(f"[x]({GH}/api/blob/main/docs/RULES.md)\n"), [])
        [link] = _field(f"{GH}/api/blob/main/docs/RULES.md")
        self.assertEqual(link.status, "external")
        self.assertEqual(link.target_key, f"{GH}/api/blob/main/docs/RULES.md")

    def test_non_note_suffix_is_not_a_note_link(self):
        self.assertEqual(_body(f"[x]({GH}/compliance/blob/main/scripts/run.py)\n"), [])
        [link] = _field(f"{GH}/compliance/blob/main/scripts/run.py")
        self.assertEqual(link.status, "external")

    def test_urls_in_code_are_ignored(self):
        text = (
            "```md\n"
            f"[x]({GH}/compliance/blob/main/a.md)\n"
            "```\n"
            f"Inline `[x]({GH}/compliance/blob/main/b.md)` too.\n"
        )
        self.assertEqual(_body(text), [])

    def test_field_url_to_registered_vault_is_foreign(self):
        [link] = _field(f"{GH}/compliance/blob/main/obligations/soc2.md")
        self.assertEqual((link.kind, link.status, link.target_vault, link.target_key),
                         ("related", "foreign", "compliance", "obligations/soc2"))

    def test_without_remote_map_urls_behave_as_before(self):
        text = f"[x]({GH}/compliance/blob/main/a.md)\n"
        self.assertEqual(links.extract_links("n.md", text, None), [])

    def test_longest_prefix_wins(self):
        remotes = {"acme/workbench": (("docs/adr/", "adr"), ("docs/", "workbench-docs"))}
        [a] = links.extract_links("n.md", f"[x]({GH}/workbench/blob/main/docs/adr/0001.md)\n",
                                  None, remotes=remotes)
        [b] = links.extract_links("n.md", f"[x]({GH}/workbench/blob/main/docs/x.md)\n",
                                  None, remotes=remotes)
        self.assertEqual((a.target_vault, a.target_key), ("adr", "0001"))
        self.assertEqual((b.target_vault, b.target_key), ("workbench-docs", "x"))


class NormalizeRemoteTests(unittest.TestCase):
    def test_forms(self):
        for url in (
            "https://github.com/acme/compliance.git",
            "https://github.com/acme/compliance",
            "git@github.com:acme/compliance.git",
            "ssh://git@github.com/acme/compliance.git",
            "Acme/Compliance",
        ):
            self.assertEqual(vault_remotes.normalize_remote(url), "acme/compliance", url)
        self.assertEqual(vault_remotes.normalize_remote("https://gitlab.com/a/b.git"), "")
        self.assertEqual(vault_remotes.normalize_remote(""), "")


def _usage(root: Path, vid: str) -> None:
    cdir = root / "system" / "contracts"
    cdir.mkdir(parents=True)
    (cdir / "usage-contract.schema.yaml").write_text(f"vault_id: {vid}\n", encoding="utf-8")


class RemoteMapTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        vaults._vault_id_cache.clear()

    def tearDown(self):
        vaults.invalidate_bindings_cache()
        vaults._vault_id_cache.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _git(self, *args: str, cwd: Path) -> None:
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)

    def test_remote_from_git_origin_and_prefix_from_toplevel(self):
        repo = self.tmp / "workbench"
        (repo / "docs").mkdir(parents=True)
        (repo / "docs" / "a.md").write_text("# a\n", encoding="utf-8")
        self._git("init", "-q", cwd=repo)
        self._git("remote", "add", "origin", "git@github.com:acme/workbench.git", cwd=repo)
        plain = self.tmp / "plain"
        plain.mkdir()
        (plain / "b.md").write_text("# b\n", encoding="utf-8")
        reg = self.tmp / "vaults.json"
        reg.write_text(json.dumps({"default": "pinned", "vaults": {
            "workbench-docs": {"root": str(repo / "docs"), "read_only": True},
            "pinned": {"root": str(plain), "read_only": True, "remote": "https://github.com/acme/pinned"},
        }}), encoding="utf-8")
        with mock.patch.dict(os.environ, {"APO_VAULTS": str(reg)}):
            vaults.invalidate_bindings_cache()
            remotes = vault_remotes.remote_map()
        self.assertEqual(remotes, {
            "acme/workbench": (("docs/", "workbench-docs"),),
            "acme/pinned": (("", "pinned"),),
        })

    def test_single_root_mode_has_no_remote_map(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            for k in ("APO_VAULTS", "APO_VAULTS_ROOT", "APO_VAULT_PATHS", "APO_COLLECTION_ROOT"):
                os.environ.pop(k, None)
            self.assertEqual(vault_remotes.remote_map(), {})


class CrossVaultGraphTests(unittest.TestCase):
    """catalog → compliance over GitHub URLs, resolved and fanned in at read time."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        vaults._vault_id_cache.clear()
        self.catalog = self.tmp / "catalog"
        self.compliance = self.tmp / "compliance"
        self.work = self.tmp / "work"
        for d in (self.catalog, self.compliance, self.work):
            d.mkdir()
        _usage(self.work, "work")
        (self.compliance / "obligations").mkdir()
        (self.compliance / "obligations" / "soc2.md").write_text(
            "---\ntitle: SOC 2 obligation\n---\n\n# SOC 2\n\nBack to "
            f"[aws]({GH}/catalog/blob/main/systems/aws.md).\n",
            encoding="utf-8",
        )
        (self.compliance / "obligations" / "pci.md").write_text("# PCI\n", encoding="utf-8")
        (self.catalog / "systems").mkdir()
        (self.catalog / "systems" / "aws.md").write_text(
            "---\ntitle: AWS\nrelated:\n"
            f"  - {GH}/compliance/blob/main/obligations/pci.md\n---\n\n# AWS\n\n"
            f"Covered by [soc2]({GH}/compliance/blob/abc123/obligations/soc2.md#scope) and "
            f"[gone]({GH}/compliance/blob/main/obligations/gone.md); "
            "see also [[local]] and [[work:hub]].\n",
            encoding="utf-8",
        )
        (self.catalog / "systems" / "local.md").write_text("# local\n", encoding="utf-8")
        (self.work / "hub.md").write_text("# hub\n", encoding="utf-8")
        self.reg = self.tmp / "vaults.json"
        self._write_registry()
        self._env = mock.patch.dict(os.environ, {"APO_VAULTS": str(self.reg)}, clear=False)
        self._env.start()
        self._patches = [
            mock.patch.object(embeddings, "embed", _fake_embed),
            mock.patch.object(config, "SEARCH_EXCLUDE_DEFAULT", []),
        ]
        for p in self._patches:
            p.start()
        vaults.invalidate_bindings_cache()
        _default, self.bindings = vaults.load_bindings()
        for b in self.bindings.values():
            with vaults.bind(b):
                core.index_vault(rebuild=True, verbose=False)

    def _write_registry(self, extra: dict | None = None) -> None:
        reg = {
            "default": "work",
            "vaults": {
                "work": {"root": str(self.work), "index": str(self.tmp / "work.db")},
                "catalog": {"root": str(self.catalog), "index": str(self.tmp / "catalog.db"),
                            "read_only": True, "remote": "acme/catalog"},
                "compliance": {"root": str(self.compliance), "index": str(self.tmp / "compliance.db"),
                               "read_only": True, "remote": "acme/compliance"},
                **(extra or {}),
            },
        }
        self.reg.write_text(json.dumps(reg), encoding="utf-8")

    def tearDown(self):
        for p in reversed(self._patches):
            p.stop()
        self._env.stop()
        vaults.invalidate_bindings_cache()
        core.writer_close()
        core.reader_close(index_key="")
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _edges(self, out: dict) -> dict[tuple[str, str, str], dict]:
        self.assertTrue(out["ok"], out)
        return {(e["from"], e["to"], e["kind"]): e for e in out["edges"]}

    def test_out_resolves_foreign_links_in_target_vault(self):
        edges = self._edges(ops.graph_neighbors("systems/aws.md", vault="catalog", direction="out"))
        soc2 = edges[("systems/aws.md", "compliance:obligations/soc2.md", "md_link")]
        self.assertEqual(soc2["status"], "resolved")
        self.assertEqual(soc2["qualified_to"], "compliance:obligations/soc2.md")
        pci = edges[("systems/aws.md", "compliance:obligations/pci.md", "related")]
        self.assertEqual(pci["status"], "resolved")
        gone = edges[("systems/aws.md", "compliance:obligations/gone.md", "md_link")]
        self.assertEqual(gone["status"], "dangling")
        hub = edges[("systems/aws.md", "work:hub.md", "wikilink")]
        self.assertEqual(hub["status"], "resolved")
        local = edges[("systems/aws.md", "systems/local.md", "wikilink")]
        self.assertEqual((local["status"], local["qualified_to"]), ("resolved", "catalog:systems/local.md"))

    def test_in_fans_in_from_other_vault_indexes(self):
        out = ops.graph_neighbors("obligations/soc2.md", vault="compliance", direction="in")
        edges = self._edges(out)
        e = edges[("catalog:systems/aws.md", "obligations/soc2.md", "md_link")]
        self.assertEqual(e["qualified_from"], "catalog:systems/aws.md")
        self.assertEqual(e["status"], "resolved")
        self.assertIn("catalog:systems/aws.md", out["nodes"])

    def test_in_fan_in_works_by_stem_when_unique(self):
        edges = self._edges(ops.graph_neighbors("hub", vault="work", direction="in"))
        self.assertIn(("catalog:systems/aws.md", "hub.md", "wikilink"), edges)

    def test_both_directions_and_kind_filter(self):
        edges = self._edges(ops.graph_neighbors(
            "obligations/pci.md", vault="compliance", direction="in", kinds=["related"]))
        self.assertEqual(list(edges), [("catalog:systems/aws.md", "obligations/pci.md", "related")])
        none = self._edges(ops.graph_neighbors(
            "obligations/pci.md", vault="compliance", direction="in", kinds=["md_link"]))
        self.assertEqual(none, {})

    def test_reverse_direction_links_back(self):
        edges = self._edges(ops.graph_neighbors("obligations/soc2.md", vault="compliance", direction="out"))
        self.assertEqual(edges[("obligations/soc2.md", "catalog:systems/aws.md", "md_link")]["status"],
                         "resolved")

    def test_foreign_nodes_are_not_traversed_at_depth(self):
        out = ops.graph_neighbors("systems/aws.md", vault="catalog", direction="out", depth=2)
        self.assertTrue(out["ok"], out)
        self.assertFalse(any(e["from"].startswith("compliance:") for e in out["edges"]), out["edges"])

    def _links(self, vaults_: list[str], where: str = "target_vault IS NOT NULL") -> set[tuple]:
        out = sql_read.query(
            f"SELECT vault, source, target, target_name, target_vault, status, kind FROM links WHERE {where}",
            vaults=vaults_)
        self.assertTrue(out["ok"], out)
        return {tuple(r) for r in out["rows"]}

    def test_query_resolves_foreign_targets_in_attached_vaults(self):
        rows = self._links(["catalog", "compliance", "work"], "vault = 'catalog'")
        self.assertIn(("catalog", "systems/aws.md", "obligations/soc2.md", "soc2", "compliance", "foreign", "md_link"),
                      rows)
        self.assertIn(("catalog", "systems/aws.md", "obligations/pci.md", "pci", "compliance", "foreign", "related"),
                      rows)
        self.assertIn(("catalog", "systems/aws.md", "hub.md", "hub", "work", "foreign", "wikilink"), rows)
        # A missing target keeps its link key; an in-vault link is untouched.
        self.assertIn(("catalog", "systems/aws.md", "obligations/gone", "gone", "compliance", "foreign", "md_link"),
                      rows)
        self.assertIn(("catalog", "systems/aws.md", "systems/local.md", "local", None, "resolved", "wikilink"), rows)

    def test_query_inbound_across_vaults(self):
        rows = self._links(["catalog", "compliance"], "target_vault = 'compliance' AND target = 'obligations/pci.md'")
        self.assertEqual({(r[0], r[1], r[6]) for r in rows}, {("catalog", "systems/aws.md", "related")})

    def test_query_without_target_vault_keeps_the_key(self):
        rows = self._links(["catalog"])
        self.assertIn(("catalog", "systems/aws.md", "obligations/soc2", "soc2", "compliance", "foreign", "md_link"),
                      rows)

    def test_query_stem_resolves_only_when_unique(self):
        for rel in ("a/dup.md", "b/dup.md", "c/solo.md"):
            (self.work / rel).parent.mkdir(exist_ok=True)
            (self.work / rel).write_text("# n\n", encoding="utf-8")
        (self.catalog / "systems" / "more.md").write_text("[[work:dup]] [[work:solo]]\n", encoding="utf-8")
        for name in ("work", "catalog"):
            with vaults.bind(self.bindings[name]):
                core.index_vault(rebuild=True, verbose=False)
        rows = self._links(["catalog", "work"], "source = 'systems/more.md'")
        self.assertEqual({r[2] for r in rows}, {"dup", "c/solo.md"})

    def test_read_only_vault_refuses_writes(self):
        out = ops.write_note("obligations/new.md", "# new\n", vault="compliance")
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["error"], "read_only_vault")
        self.assertFalse((self.compliance / "obligations" / "new.md").exists())

    def test_remote_map_change_needs_link_backfill_without_reembed(self):
        b = self.bindings["catalog"]
        with vaults.bind(b):
            db = core.writer_connect()
            self.assertFalse(core.links_backfill_needed(db))
            chunks_before = db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        other = self.tmp / "other"
        other.mkdir()
        self._write_registry({"other": {"root": str(other), "index": str(self.tmp / "other.db"),
                                        "read_only": True, "remote": "acme/other"}})
        vaults.invalidate_bindings_cache()
        with vaults.bind(b):
            db = core.writer_connect()
            self.assertTrue(core.links_backfill_needed(db))
            core.backfill_links()
            self.assertFalse(core.links_backfill_needed(db))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0], chunks_before)


if __name__ == "__main__":
    unittest.main()
