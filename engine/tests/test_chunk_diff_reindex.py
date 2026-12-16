"""Chunk-diff reindex: a changed note keeps its unchanged chunk rows.

``index_files`` matches old and new chunks by ``(content_hash, chunk_kind)``. Matched
rows keep their id, vector and FTS row; only ``ord`` / lines / ``chunk_hash`` and other
position columns are rewritten in place. Removed chunks are deleted, new ones inserted.
The result must equal a full rebuild, row for row (ids aside).
"""

from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

import sqlite_vec

from apo_engine import config, core
from apo_engine import embeddings

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
from test_core import VaultTestCase, _fake_embed  # noqa: E402

_ROW_COLS = (
    "ord, heading, text, start_line, end_line, heading_level, chunk_hash, content_hash, "
    "COALESCE(chunk_kind, 'section'), parent_chunk_hash, table_id, table_schema_hash, "
    "row_index, row_key, section_bytes"
)


def _section(n: int, body: str | None = None) -> str:
    return f"## Entry {n}\n\n{body or f'entry {n} body words token{n}'}\n\n"


def _note(entries: list[str], *, table: bool = True) -> str:
    head = "---\ntitle: Thread\n---\n\n# Thread\n\nintro paragraph\n\n"
    tbl = "## Table\n\n| key | val |\n| --- | --- |\n| a | one |\n| b | two |\n\n" if table else ""
    return head + tbl + "".join(entries)


class ChunkDiffReindexTest(VaultTestCase):
    REL = "thread.md"

    def setUp(self):
        super().setUp()
        self.embedded: list[str] = []
        self._fail_embed_for: str | None = None

        def _counting_embed(texts, **kwargs):
            self.embedded.extend(texts)
            out = _fake_embed(texts)
            if self._fail_embed_for is not None:
                out = [None if self._fail_embed_for in t else v for t, v in zip(texts, out)]
            return out

        embeddings.embed = _counting_embed

    # -- helpers ---------------------------------------------------------------

    def _db(self) -> sqlite3.Connection:
        db = sqlite3.connect(config.INDEX_PATH)
        db.enable_load_extension(True)
        sqlite_vec.load(db)
        db.enable_load_extension(False)
        return db

    def _index(self, text: str) -> None:
        p = self.write(self.REL, text)
        st = p.stat()
        # A same-second rewrite must not look unchanged to the mtime check.
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
        self.embedded.clear()
        core.index_file(p)

    def _ids_by_content(self) -> dict[tuple[str, str], int]:
        """Chunk ids by match key, without the H1 section.

        The H1 section's text rolls up the whole note, so any edit changes it.
        """
        db = self._db()
        try:
            return {
                (r[1], r[2]): r[0]
                for r in db.execute(
                    "SELECT id, content_hash, COALESCE(chunk_kind,'section') FROM chunks "
                    "WHERE path=? AND heading != 'Thread'",
                    (self.REL,),
                )
            }
        finally:
            db.close()

    def _snapshot(self) -> list[tuple]:
        """Rows (no ids) plus each row's FTS text and vector, in ord order."""
        db = self._db()
        try:
            out = []
            for row in db.execute(
                f"SELECT id, {_ROW_COLS} FROM chunks WHERE path=? ORDER BY ord", (self.REL,)
            ):
                cid = row[0]
                fts = db.execute("SELECT text FROM chunks_fts WHERE rowid=?", (cid,)).fetchone()
                vec = db.execute("SELECT embedding FROM vec_chunks WHERE rowid=?", (cid,)).fetchone()
                self.assertIsNotNone(fts, f"chunk {cid} has no FTS row")
                self.assertIsNotNone(vec, f"chunk {cid} has no vec row")
                out.append((*row[1:], fts[0], bytes(vec[0])))
            return out
        finally:
            db.close()

    def _assert_matches_rebuild(self) -> None:
        diffed = self._snapshot()
        core.writer_close()
        core.reader_close()
        core.index_vault(rebuild=True, verbose=False)
        self.assertEqual(diffed, self._snapshot())

    def _assert_healthy(self) -> None:
        health = core.index_health()
        self.assertEqual(health["vec_chunks_orphans"], 0)
        self.assertEqual(health["fts_orphans"], 0)
        self.assertEqual(health["duplicate_chunks"], 0)
        self.assertEqual(health["chunks"], health["vec_chunks"])
        self.assertEqual(health["chunks"], health["fts_rows"])

    def _assert_anchors_resolve(self) -> None:
        lines = (self.vault / self.REL).read_text(encoding="utf-8").split("\n")
        order = core.note_chunk_order(self.REL)
        self.assertTrue(order)
        for cur in order:
            hit = core.lookup_chunk(cur["chunk_hash"])
            self.assertIsNotNone(hit, cur)
            self.assertEqual(hit["path"], self.REL)
            if hit["chunk_kind"] == "section":
                span = "\n".join(lines[hit["start_line"] - 1 : hit["end_line"]])
                self.assertIn(hit["content"].strip().split("\n")[-1], span)

    # -- tests -----------------------------------------------------------------

    def test_append_keeps_unchanged_rows(self):
        entries = [_section(i) for i in range(1, 6)]
        self._index(_note(entries))
        before = self._ids_by_content()

        self._index(_note(entries + [_section(6)]))
        after = self._ids_by_content()

        for key, cid in before.items():
            self.assertEqual(after.get(key), cid, "unchanged chunk lost its row")
        self.assertEqual(len(after), len(before) + 1)
        # Only the new section and the H1 roll-up are embedded.
        self.assertEqual(len(self.embedded), 2)
        self.assertTrue(any("token6" in t and "token1" not in t for t in self.embedded))
        self._assert_healthy()
        self._assert_anchors_resolve()
        self._assert_matches_rebuild()

    def test_mid_note_insert_shifts_lines_but_keeps_rows(self):
        entries = [_section(i) for i in range(1, 6)]
        self._index(_note(entries))
        before = self._ids_by_content()
        db = self._db()
        old_lines = dict(
            db.execute("SELECT id, start_line FROM chunks WHERE path=?", (self.REL,)).fetchall()
        )
        old_hashes = {r[0] for r in db.execute("SELECT chunk_hash FROM chunks WHERE path=?", (self.REL,))}
        db.close()

        self._index(_note(entries[:2] + [_section(99, "inserted middle words")] + entries[2:]))
        after = self._ids_by_content()

        for key, cid in before.items():
            self.assertEqual(after.get(key), cid, "shifted chunk lost its row")
        self.assertEqual(len(after), len(before) + 1)
        self.assertEqual(len(self.embedded), 2)

        db = self._db()
        try:
            rows = db.execute(
                "SELECT id, start_line, chunk_hash, heading FROM chunks WHERE path=?", (self.REL,)
            ).fetchall()
        finally:
            db.close()
        shifted = [r for r in rows if r[0] in old_lines and r[1] != old_lines[r[0]]]
        self.assertTrue(shifted, "sections after the insert should move down")
        for _cid, _start, chash, _heading in shifted:
            self.assertNotIn(chash, old_hashes, "chunk_hash must follow the new start_line")
        self._assert_healthy()
        self._assert_anchors_resolve()
        self._assert_matches_rebuild()

    def test_deleted_section_removes_its_rows(self):
        entries = [_section(i) for i in range(1, 6)]
        self._index(_note(entries))
        before = self._ids_by_content()
        db = self._db()
        doomed = [
            r[0]
            for r in db.execute(
                "SELECT id FROM chunks WHERE path=? AND heading LIKE '%Entry 3'", (self.REL,)
            )
        ]
        db.close()
        self.assertTrue(doomed)

        self._index(_note(entries[:2] + entries[3:]))
        after = self._ids_by_content()
        self.assertEqual(len(after), len(before) - len(doomed))
        self.assertEqual(len(self.embedded), 1)  # the H1 roll-up
        db = self._db()
        try:
            for cid in doomed:
                self.assertIsNone(db.execute("SELECT 1 FROM chunks WHERE id=?", (cid,)).fetchone())
                self.assertIsNone(db.execute("SELECT 1 FROM chunks_fts WHERE rowid=?", (cid,)).fetchone())
                self.assertIsNone(db.execute("SELECT 1 FROM vec_chunks WHERE rowid=?", (cid,)).fetchone())
            self.assertFalse(
                db.execute(
                    "SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH 'token3'"
                ).fetchall()
            )
            self.assertTrue(
                db.execute(
                    "SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH 'token4'"
                ).fetchall()
            )
        finally:
            db.close()
        self._assert_healthy()
        self._assert_anchors_resolve()
        self._assert_matches_rebuild()

    def test_duplicate_bodies_and_table_edits_match_rebuild(self):
        same = "repeated body text"
        entries = [_section(1, same), _section(2), _section(3, same), _section(4)]
        self._index(_note(entries))
        # Swap order, drop one duplicate, edit the table.
        text = _note([_section(4), _section(3, same), _section(2)]).replace("| b | two |", "| b | TWO |")
        self._index(text)
        self._assert_healthy()
        self._assert_anchors_resolve()
        self._assert_matches_rebuild()

    def test_embed_drop_keeps_the_old_rows(self):
        entries = [_section(i) for i in range(1, 4)]
        self._index(_note(entries))
        before = self._snapshot()
        self._fail_embed_for = "token9"
        self._index(_note(entries[:1] + [_section(9)]))
        self.assertEqual(before, self._snapshot())
        self._assert_healthy()

    def test_unchanged_body_heading_rename_updates_in_place(self):
        entries = [_section(i) for i in range(1, 4)]
        self._index(_note(entries))
        before = self._ids_by_content()
        self._index(_note(entries).replace("## Entry 2", "## Renamed two"))
        after = self._ids_by_content()
        # The section text includes its heading line, so only that section changes.
        self.assertEqual(len(set(before) & set(after)), len(before) - 1)
        for key in set(before) & set(after):
            self.assertEqual(before[key], after[key])
        self._assert_healthy()
        self._assert_anchors_resolve()
        self._assert_matches_rebuild()


class CleanShortcutTest(VaultTestCase):
    """The reindex shortcuts must not change what gets embedded or indexed."""

    SAMPLES = (
        "## H\n\n**bold** and *it* with [link](http://x.example/a)\n\n> quote\n- item\n\n\n\nend",
        "# T\n\n" + "- [ ] task **x**\n" * 40,
        "plain words only",
        "\n\n\n",
    )

    def test_pipe_free_text_never_grows_when_cleaned(self):
        from apo_engine.chunking import _fits_uncleaned
        from apo_engine.retrieval import _index_text_for_embedding

        for raw in self.SAMPLES:
            self.assertLessEqual(len(_index_text_for_embedding(raw, "section")), len(raw), raw)
            self.assertTrue(_fits_uncleaned(raw, len(raw)))
        # A tiny table can clean to a longer marker, so pipes always take the slow path.
        self.assertFalse(_fits_uncleaned("| a |\n| - |\n", 1000))

    def test_cached_clean_matches_uncached(self):
        from apo_engine.chunking import _CLEAN_CACHE_MIN_CHARS, index_text
        from apo_engine.retrieval import _index_text_for_embedding

        big = ("## Day\n\n**note** text [l](http://x.example)\n\n" * 2000)[: _CLEAN_CACHE_MIN_CHARS * 2]
        for kind in ("section", "section_part", "table_row"):
            for text in (big, self.SAMPLES[0]):
                self.assertEqual(index_text(text, kind), _index_text_for_embedding(text, kind))
                self.assertEqual(index_text(text, kind), _index_text_for_embedding(text, kind))
