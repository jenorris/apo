"""Refusals say how to recover: suggestions for missing notes, column hints for query, milestones for ref=."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from apo_engine import config, core, embeddings, ops, ops_edit, ops_edit_batch, sql_read, vault_scope, vaults
from test_search_vaults_fanout import _fake_embed

NOTE = "---\ntitle: {title}\nstatus: open\n---\n\n# {title}\n\nbody\n"


class RefusalHintTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        vaults._vault_id_cache.clear()
        self.family = self.tmp / "family"
        self.inbox = self.tmp / "inbox"
        for root, vid in ((self.family, "family"), (self.inbox, "inbox")):
            (root / "system" / "contracts").mkdir(parents=True)
            (root / "system" / "contracts" / "usage-contract.schema.yaml").write_text(
                f"vault_id: {vid}\n", encoding="utf-8")
        (self.family / "chores").mkdir()
        (self.family / "chores" / "Feed the cat.md").write_text(NOTE.format(title="Feed the cat"), encoding="utf-8")
        (self.inbox / "done").mkdir()
        (self.inbox / "done" / "fed.md").write_text(NOTE.format(title="Fed"), encoding="utf-8")
        reg = self.tmp / "vaults.json"
        reg.write_text(json.dumps({"default": "family", "vaults": {
            "family": {"root": str(self.family), "index": str(self.tmp / "family.db")},
            "inbox": {"root": str(self.inbox), "index": str(self.tmp / "inbox.db")},
        }}), encoding="utf-8")
        self._patches = [
            mock.patch.dict(os.environ, {"APO_VAULTS": str(reg)}, clear=False),
            mock.patch.object(embeddings, "embed", _fake_embed),
            mock.patch.object(config, "SEARCH_EXCLUDE_DEFAULT", []),
        ]
        for p in self._patches:
            p.start()
        vaults.invalidate_bindings_cache()
        _default, bindings = vaults.load_bindings()
        for b in bindings.values():
            with vaults.bind(b):
                core.index_vault(rebuild=True, verbose=False)

    def tearDown(self):
        for p in reversed(self._patches):
            p.stop()
        vaults.invalidate_bindings_cache()
        core.writer_close()
        core.reader_close(index_key="")
        shutil.rmtree(self.tmp, ignore_errors=True)

    # -- missing notes ---------------------------------------------------------------

    def test_missing_note_in_another_vault_is_suggested_as_vault_path(self):
        out = ops.read_note("done/fed.md", vault="family")
        self.assertEqual(out["error"], "not_found")
        self.assertEqual(out["suggestions"], ["inbox:done/fed.md"])
        self.assertIn("vault:path", out["tip"])

    def test_missing_note_matches_title_or_stem(self):
        out = ops.read_note("feed the cat.md", vault="family")
        self.assertEqual(out["suggestions"], ["chores/Feed the cat.md"])

    def test_nothing_close_gives_a_query_tip_only(self):
        out = ops.read_note("lists/Nothing like it.md", vault="family")
        self.assertNotIn("suggestions", out)
        self.assertIn("FROM notes WHERE title LIKE '%Nothing like it%'", out["tip"])

    def test_scoped_client_is_not_shown_other_vaults(self):
        scope = vault_scope.Scope(["family"], "family", frozenset())
        with mock.patch.object(vault_scope, "_scope", return_value=scope):
            out = ops.read_note("done/fed.md", vault="family")
        self.assertNotIn("suggestions", out)
        self.assertNotIn("inbox", json.dumps(out))

    def test_edit_note_and_edit_notes_suggest_too(self):
        one = ops_edit.edit_note("done/fed.md", if_match="1.0", frontmatter_patch={"status": "x"}, vault="family")
        self.assertEqual((one["error"], one["suggestions"]), ("not_found", ["inbox:done/fed.md"]))
        many = ops_edit_batch.edit_notes([{"path": "done/fed.md", "if_match": "1.0",
                                           "frontmatter_patch": {"status": "x"}}], vault="family")
        (item,) = [f for f in many["failed"] if f["error"] == "not_found"]
        self.assertEqual(item["suggestions"], ["inbox:done/fed.md"])

    # -- query column hints ------------------------------------------------------------

    def _hint(self, sql: str) -> str:
        out = sql_read.query(sql, vaults=["family"])
        self.assertEqual(out["error"], "sql_error", out)
        return out["hint"]

    def test_name_points_at_title(self):
        self.assertIn("notes.title", self._hint("SELECT name FROM notes"))
        self.assertIn("notes.title", self._hint("SELECT n.name FROM notes n"))

    def test_text_columns_point_at_chunks_and_fts(self):
        for col in ("content", "text", "body"):
            self.assertIn("chunks.text", self._hint(f"SELECT path FROM notes WHERE {col} LIKE '%x%'"))

    def test_column_of_another_view_names_the_view(self):
        self.assertIn("from_name is a column of edges", self._hint("SELECT from_name FROM notes"))

    def test_props_title_says_to_join_notes(self):
        self.assertIn("JOIN notes USING (path)", self._hint("SELECT path, title FROM props"))

    def test_typo_gets_a_close_match(self):
        self.assertIn("did you mean status", self._hint("SELECT statsu FROM notes"))

    def test_bare_keyword_column_says_to_quote_it(self):
        self.assertIn('write "from"', self._hint("SELECT path, from FROM notes"))

    # -- ref= without the ref ----------------------------------------------------------

    def test_missing_ref_points_at_milestones(self):
        out = ops.read_note("chores/Feed the cat.md", vault="family", ref="main")
        self.assertEqual(out["error"], "not_found", out)
        self.assertIn("FROM milestones WHERE path='chores/Feed the cat.md'", out["tip"])


if __name__ == "__main__":
    unittest.main()
