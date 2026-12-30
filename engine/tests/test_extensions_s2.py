"""D24 S2: Mermaid and git load as extensions; off means off."""

from __future__ import annotations

import os
import unittest
from types import SimpleNamespace
from unittest import mock

from apo_engine import chunking, content, ops, ops_admin
from apo_engine import extensions as ex

MMD = "graph TD\n  A[Start] --> B[End]\n"
MD_WITH_FENCE = "# Note\n\nText.\n\n```mermaid\ngraph TD\n  A[Start] --> B[End]\n```\n"


def _with(selection: str):
    ex.reset()
    with mock.patch.dict(os.environ, {ex.ENV: selection}):
        return ex.registry()


class MermaidOffTest(unittest.TestCase):
    def tearDown(self):
        ex.reset()

    def test_service_follows_the_extension(self):
        _with("mermaid")
        self.assertIsNotNone(ex.service("mermaid"))
        _with("none")
        self.assertIsNone(ex.service("mermaid"))

    def test_mmd_note_is_plain_text_without_mermaid(self):
        _with("none")
        self.assertEqual(content.note_catalog_json(MMD, "d/diagram.mmd"), "{}")
        self.assertEqual(chunking._mmd_chunk_rows(MMD, "d/diagram.mmd"), chunking._markdown_chunk_rows(MMD, "d/diagram.mmd"))

    def test_mmd_note_gets_a_catalog_and_node_rows_with_mermaid(self):
        _with("mermaid")
        self.assertNotEqual(content.note_catalog_json(MMD, "d/diagram.mmd"), "{}")
        self.assertNotEqual(chunking._mmd_chunk_rows(MMD, "d/diagram.mmd"), chunking._markdown_chunk_rows(MMD, "d/diagram.mmd"))

    def test_fence_adds_diagram_rows_only_with_mermaid(self):
        _with("none")
        plain = chunking._markdown_chunk_rows(MD_WITH_FENCE, "n.md")
        _with("mermaid")
        with_diagram = chunking._markdown_chunk_rows(MD_WITH_FENCE, "n.md")
        self.assertGreater(len(with_diagram), len(plain))
        self.assertEqual(with_diagram[: len(plain)], plain)


class GitOffTest(unittest.TestCase):
    def tearDown(self):
        ex.reset()

    def test_admin_git_ops_refuse_without_git(self):
        _with("none")
        for out, name in ((ops_admin.list_refs_op(), "list_refs"), (ops_admin.git_sync_op(), "git_sync")):
            self.assertFalse(out["ok"], name)
            self.assertEqual(out["error"], "extension_disabled", name)
            self.assertEqual(out["extension"], "git", name)

    def test_ref_reads_and_searches_refuse_without_git(self):
        _with("none")
        for out in (ops.read_note("x.md", ref="HEAD"), ops.search("anything", ref="HEAD")):
            self.assertEqual(out.get("error"), "extension_disabled", out)
            self.assertEqual(out.get("extension"), "git")

    def test_no_git_sync_watch_hook_without_git(self):
        binding = SimpleNamespace(name="v", root="/tmp/v")
        _with("none")
        self.assertEqual(ex.watch_hooks(binding), [])

    def test_apo_writes_reaches_the_vaults_sync_controller(self):
        from apo_engine.ext.git import GitExtension

        ext = GitExtension()
        ctl = mock.Mock()
        with mock.patch("apo_engine.ext.git.git_sync.VaultSyncController", return_value=ctl):
            names = [n for n, _ in ext.watch_hooks(SimpleNamespace(name="v", root="/tmp/v"))]
        self.assertEqual(names, ["git_sync"])
        ext.on_event("apo_writes", {"root": "/tmp/other"})
        ctl.note_apo_writes.assert_not_called()
        ext.on_event("apo_writes", {"root": "/tmp/v"})
        ctl.note_apo_writes.assert_called_once()


if __name__ == "__main__":
    unittest.main()
