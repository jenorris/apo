"""Tests for the engine core: chunking, indexing, and hybrid search.

Runs against a temp vault with a deterministic bag-of-words embedder — no Ollama
required. Config is patched on the module (core reads it at call time).
"""

from __future__ import annotations

import hashlib
import re
import shutil
import sqlite3
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

import sqlite_vec

from apo_engine import config, core
from apo_engine import embeddings

_DIM = 16


def _fake_embed(texts: list[str], **kwargs) -> list[list[float]]:
    """Deterministic unit-norm bag-of-words vectors: shared tokens ⇒ nearby vectors."""
    out = []
    for t in texts:
        v = [0.0] * _DIM
        for tok in re.findall(r"\w+", t.lower()):
            slot = int(hashlib.md5(tok.encode()).hexdigest(), 16) % _DIM
            v[slot] += 1.0
        norm = sum(x * x for x in v) ** 0.5 or 1.0
        out.append([x / norm for x in v])
    return out


class TestParseFrontmatter(unittest.TestCase):
    def test_invalid_yaml_timestamp_kept_as_string(self):
        # Real vault failure: CU Boulder agreement had effective_date: 2017-00-00.
        # PyYAML matches it as a timestamp then raises ValueError (not YAMLError).
        fm = core._parse_frontmatter(
            "---\ntitle: CU Boulder\neffective_date: 2017-00-00\nstatus: active\n---\n\n# Body\n"
        )
        self.assertEqual(fm.get("title"), "CU Boulder")
        self.assertEqual(fm.get("effective_date"), "2017-00-00")
        self.assertEqual(fm.get("status"), "active")

    def test_valid_yaml_date_still_parses(self):
        fm = core._parse_frontmatter("---\neffective_date: 2017-06-15\n---\n\n# Body\n")
        self.assertEqual(str(fm.get("effective_date")), "2017-06-15")


class TestChunkMarkdown(unittest.TestCase):
    def test_real_heading_levels(self):
        text = "# Alpha\n\nalpha body\n\n### Gamma\n\ngamma body\n"
        chunks = core.section_markdown(text)
        alpha = next(c for c in chunks if c[1] == 1)
        gamma = next(c for c in chunks if c[1] == 3)
        self.assertEqual(alpha[0], "Alpha")
        self.assertEqual(gamma[0], "Alpha › Gamma")
        self.assertIn("alpha body", alpha[2])
        self.assertIn("gamma body", gamma[2])

    def test_preamble_is_level_zero(self):
        chunks = core.section_markdown("preamble text\n\n# Head\n\nbody\n")
        pre = next(c for c in chunks if c[1] == 0)
        self.assertEqual(pre[0], "")
        self.assertIn("preamble text", pre[2])

    def test_frontmatter_stripped(self):
        text = "---\ntitle: T\n---\n\n# Head\n\nbody\n"
        chunks = core.section_markdown(text)
        self.assertNotIn("title: T", "".join(c for _, _, c, *_ in chunks))

    def test_oversized_block_stays_single_section(self):
        body = "x" * 250
        chunks = core.section_markdown(f"## Big\n\n{body}\n")
        self.assertEqual(len(chunks), 1)
        head, level, ctext, *_ = chunks[0]
        self.assertEqual((head, level), ("Big", 2))
        self.assertIn(body, ctext)

    def test_line_spans_skip_frontmatter(self):
        text = "---\ntitle: T\n---\n\n# Head\n\nbody line\n"
        chunks = core.section_markdown(text)
        self.assertTrue(chunks)
        sec = next(c for c in chunks if "body line" in c[2])
        _h, _l, ctext, start, end = sec
        self.assertIn("body line", ctext)
        self.assertGreaterEqual(end, start)


class VaultTestCase(unittest.TestCase):
    """Temp vault + temp index with patched config and embedder."""

    def setUp(self):
        # resolve() matches production config (_path) — macOS tempdirs live behind
        # the /var → /private/var symlink and index_file compares resolved paths.
        self.tmp = Path(tempfile.mkdtemp(prefix="apo-test-")).resolve()
        self.vault = self.tmp / "vault"
        self.vault.mkdir()
        self._saved = {
            k: getattr(config, k)
            for k in ("NOTES_ROOT", "INDEX_PATH", "MAX_CHARS", "OVERLAP", "IGNORE_FILE")
        }
        config.NOTES_ROOT = self.vault
        config.INDEX_PATH = self.tmp / "index.db"
        config.MAX_CHARS = 200
        config.OVERLAP = 20
        config.IGNORE_FILE = self.tmp / "missing-ignore-file"
        self._saved_embed = core.embed
        embeddings.embed = _fake_embed

    def tearDown(self):
        for k, val in self._saved.items():
            setattr(config, k, val)
        embeddings.embed = self._saved_embed
        core.writer_close()
        core.reader_close()
        core._schema_ready.discard(str(config.INDEX_PATH.resolve()))
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, rel: str, text: str) -> Path:
        p = self.vault / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def chunk_paths(self) -> list[str]:
        db = sqlite3.connect(config.INDEX_PATH)
        try:
            return [r[0] for r in db.execute("SELECT DISTINCT path FROM chunks")]
        finally:
            db.close()


class TestIndexAndSearch(VaultTestCase):
    def setUp(self):
        super().setUp()
        self.write("projects/zoo.md", "# Zoo\n\nthe zebra sleeps in the shade\n")
        self.write("project-other/finance.md", "# Finance\n\nquarterly finance report totals\n")
        core.index_vault(verbose=False)

    def test_search_finds_relevant_note(self):
        hits = core.search("zebra", k=2)
        self.assertTrue(hits)
        self.assertEqual(hits[0].path, "projects/zoo.md")
        self.assertTrue(hits[0].chunk_hash)

    def test_scores_monotonic_with_ranking(self):
        hits = core.search("zebra finance", k=10)
        self.assertGreaterEqual(len(hits), 2)
        self.assertEqual(hits[0].score, 1.0)
        for a, b in zip(hits, hits[1:]):
            self.assertGreaterEqual(a.score, b.score)

    def test_folder_filter_is_boundary_aware(self):
        self.assertEqual(core.search("finance report", k=10, folder="proj"), [])
        hits = core.search("zebra", k=10, folder="projects")
        self.assertEqual({h.path for h in hits}, {"projects/zoo.md"})

    def test_exclude_globs(self):
        hits = core.search("zebra finance", k=10, exclude=["projects/*"])
        self.assertNotIn("projects/zoo.md", {h.path for h in hits})

    def test_vault_root_indexignore(self):
        self.write(".indexignore", "private/*\n")
        self.write("private/secret.md", "# Secret\n\nhidden zebra fact\n")
        core.index_vault(verbose=False)
        self.assertNotIn("private/secret.md", self.chunk_paths())


class TestScopedVectorRanges(VaultTestCase):
    """_scoped_vector_hits seeks path ranges but must match ``path LIKE 'folder/%'``."""

    def setUp(self):
        super().setUp()
        self.write("Projects/zoo.md", "# Zoo\n\nthe zebra sleeps\n")
        self.write("projects0/x.md", "# X\n\nzebra next door\n")
        self.write("a_b/one.md", "# One\n\nzebra underscore\n")
        self.write("axb/two.md", "# Two\n\nzebra wildcard bait\n")
        core.index_vault(verbose=False)
        self.db = core.reader_connect()
        self.qvec = _fake_embed(["zebra"])[0]

    def _like_ids(self, folder: str) -> set[int]:
        return {
            r[0]
            for r in self.db.execute(
                "SELECT id FROM chunks WHERE path LIKE ? ESCAPE '\\'",
                (core._escape_like(folder) + "/%",),
            )
        }

    def test_matches_like_semantics(self):
        for folder in ("Projects", "projects", "PROJECTS", "a_b", "axb", "proj", "missing"):
            hits = core._scoped_vector_hits(self.db, self.qvec, folder, 50)
            self.assertEqual({rid for rid, _ in hits}, self._like_ids(folder), folder)
        self.assertTrue(self._like_ids("projects"))
        self.assertEqual(self._like_ids("a_b") & self._like_ids("axb"), set())

    def test_range_predicate_uses_path_index(self):
        sql, params = core._folder_path_ranges(self.db, "projects")
        plan = " ".join(
            r[3]
            for r in self.db.execute(
                f"EXPLAIN QUERY PLAN SELECT id, embedding FROM chunks WHERE {sql}", params
            )
        )
        self.assertIn("chunks_path", plan)
        self.assertEqual(params, ["Projects/", "Projects0"])


class TestIndexLifecycle(VaultTestCase):
    def test_index_vault_survives_invalid_date_frontmatter(self):
        self.write(
            "bad-date.md",
            "---\ntitle: Bad Date\neffective_date: 2017-00-00\n---\n\n# Bad Date\n\nbody zebra\n",
        )
        self.write("ok.md", "---\ntitle: Ok\n---\n\n# Ok\n\nother content\n")
        stats = core.index_vault(verbose=False)
        self.assertGreaterEqual(stats.added, 2)
        self.assertIn("bad-date.md", self.chunk_paths())
        self.assertEqual(core.frontmatter_field("bad-date.md", "effective_date"), "2017-00-00")
        self.assertEqual(core.frontmatter_field("bad-date.md", "title"), "Bad Date")

    def test_embed_drop_does_not_mtime_skip(self):
        """Failed embeds must not stamp files — otherwise the next pass never retries."""
        self.write("good.md", "# Good\n\nstable zebra body\n")
        self.write("bad.md", "# Bad\n\npoisoned wombat body\n")

        real_embed = core.embed

        def flaky(texts, **kwargs):
            out = []
            for t in texts:
                if "poisoned" in t:
                    out.append(None)
                else:
                    out.extend(real_embed([t], **kwargs))
            return out

        embeddings.embed = flaky
        try:
            core.index_vault(verbose=False)
        finally:
            embeddings.embed = real_embed

        paths = set(self.chunk_paths())
        self.assertIn("good.md", paths)
        self.assertNotIn("bad.md", paths)
        db = sqlite3.connect(config.INDEX_PATH)
        try:
            row = db.execute(
                "SELECT mtime, hash FROM files WHERE path='bad.md'"
            ).fetchone()
        finally:
            db.close()
        # Embed-fail tracking may insert a sentinel row (mtime=0, hash='') — not a full stamp.
        self.assertTrue(row is None or (float(row[0]) == 0.0 and row[1] == ""))

        # Healthy reindex picks up the previously dropped note (no mtime-skip trap).
        saved_backoff = config.EMBED_FAIL_BACKOFF
        config.EMBED_FAIL_BACKOFF = 0.0
        try:
            core.index_vault(verbose=False)
        finally:
            config.EMBED_FAIL_BACKOFF = saved_backoff
        self.assertIn("bad.md", self.chunk_paths())

    def test_index_files_skips_unreadable_without_aborting_batch(self):
        good = self.write("good.md", "# Good\n\nbatch zebra\n")
        bad = self.write("bad.md", "# Bad\n\nbatch wombat\n")
        core.index_vault(verbose=False)

        real_read = Path.read_text

        def flaky_read(self, *args, **kwargs):
            if self.name == "bad.md":
                raise OSError("simulated lock")
            return real_read(self, *args, **kwargs)

        # Bump mtimes so index_files doesn't mtime-skip.
        import time as _time
        _time.sleep(0.01)
        good.write_text("# Good\n\nbatch zebra updated\n", encoding="utf-8")
        bad.write_text("# Bad\n\nbatch wombat updated\n", encoding="utf-8")

        with unittest.mock.patch.object(Path, "read_text", flaky_read):
            core.index_files([good, bad], verbose=False)

        hits = core.search("zebra updated", k=3, hybrid=False)
        self.assertTrue(hits)
        self.assertEqual(hits[0].path, "good.md")

    def test_incremental_skips_unchanged_and_prunes_deleted(self):
        note = self.write("a.md", "# A\n\nalpha content\n")
        self.write("b.md", "# B\n\nbeta content\n")
        core.index_vault(verbose=False)

        stats = core.index_vault(verbose=False)
        self.assertEqual((stats.added, stats.changed, stats.chunks), (0, 0, 0))

        note.unlink()
        stats = core.index_vault(verbose=False)
        self.assertEqual(stats.removed, 1)
        self.assertEqual(self.chunk_paths(), ["b.md"])

    def test_index_file_replaces_chunks(self):
        note = self.write("n.md", "# N\n\noriginal wombat text\n")
        core.index_vault(verbose=False)
        note.write_text("# N\n\nupdated aardvark text\n", encoding="utf-8")
        core.index_file(note)
        hits = core.search("aardvark", k=3)
        self.assertEqual(hits[0].path, "n.md")
        self.assertNotIn("wombat", " ".join(h.text for h in core.search("wombat", k=3)))

    def test_index_file_purge_of_deleted_note_persists(self):
        note = self.write("gone.md", "# Gone\n\nephemeral content\n")
        core.index_vault(verbose=False)
        note.unlink()
        self.assertEqual(core.index_file(note), 0)
        # Fresh connection: the purge must have been committed, not rolled back on GC.
        self.assertNotIn("gone.md", self.chunk_paths())
        db = sqlite3.connect(config.INDEX_PATH)
        try:
            n = db.execute("SELECT COUNT(*) FROM files WHERE path='gone.md'").fetchone()[0]
        finally:
            db.close()
        self.assertEqual(n, 0)

    def test_rebuild_clears_backlinks(self):
        self.write(
            "src.md",
            "---\ntitle: Src\n---\n\nSee [[Target Note]] and [[other]].\n",
        )
        core.index_vault(verbose=False)
        db = sqlite3.connect(config.INDEX_PATH)
        try:
            n1 = db.execute("SELECT COUNT(*) FROM backlinks").fetchone()[0]
        finally:
            db.close()
        self.assertGreaterEqual(n1, 2)
        core.index_vault(rebuild=True, verbose=False)
        db = sqlite3.connect(config.INDEX_PATH)
        try:
            n2 = db.execute("SELECT COUNT(*) FROM backlinks").fetchone()[0]
        finally:
            db.close()
        self.assertEqual(n1, n2)

    def test_missing_files_row_does_not_duplicate_backlinks(self):
        """A path with no `files` row (crash/partial-write/legacy-migration residue)
        must still get its stale backlinks cleared before re-insert on the next scan —
        the "added" branch used to skip that delete, since it assumes a missing `files`
        row means "brand new, nothing to clean up," which isn't always true.
        """
        self.write(
            "poison.md",
            "---\ntitle: Poison\n---\n\nSee [[Target Note]] and [[other]].\n\nbody\n",
        )
        core.index_vault(verbose=False)
        db = sqlite3.connect(config.INDEX_PATH)
        try:
            n1 = db.execute(
                "SELECT COUNT(*) FROM backlinks WHERE source='poison.md'"
            ).fetchone()[0]
            self.assertGreaterEqual(n1, 2)
            # Simulate the files row going missing while backlinks/chunks survive —
            # e.g. an interrupted write between the DELETE and the restamping INSERT.
            db.execute("DELETE FROM files WHERE path='poison.md'")
            db.commit()
        finally:
            db.close()

        core.index_vault(verbose=False)

        db = sqlite3.connect(config.INDEX_PATH)
        try:
            n2 = db.execute(
                "SELECT COUNT(*) FROM backlinks WHERE source='poison.md'"
            ).fetchone()[0]
        finally:
            db.close()
        self.assertEqual(n1, n2)

    def test_insert_pending_chunks_skips_orphaned_vec_chunks_rowid(self):
        """vec0 doesn't always honor rollback on a failed batch insert — an aborted
        batch can leave an orphaned row in vec_chunks with no matching chunks row.
        The next batch's id allocation must skip past it, not recompute the same
        start_id from chunks.id alone and collide with the leftover rowid forever.
        """
        self.write("a.md", "# A\n\nalpha content\n")
        core.index_vault(verbose=False)

        db = sqlite3.connect(config.INDEX_PATH)
        db.enable_load_extension(True)
        sqlite_vec.load(db)
        db.enable_load_extension(False)
        try:
            max_id = db.execute("SELECT MAX(id) FROM chunks").fetchone()[0]
            orphan_rowid = max_id + 1  # exactly where the next insert would land
            blob = sqlite_vec.serialize_float32([0.0] * _DIM)
            db.execute(
                "INSERT INTO vec_chunks(rowid, embedding) VALUES (?, ?)",
                (orphan_rowid, blob),
            )
            db.commit()
        finally:
            db.close()

        self.write("b.md", "# B\n\nbeta content\n")
        core.index_vault(verbose=False)  # must not raise sqlite3.IntegrityError

        hits = core.search("beta", k=3, hybrid=False)
        self.assertTrue(hits)
        self.assertEqual(hits[0].path, "b.md")

    def test_index_health_healthy_fixture(self):
        self.write(
            "src.md",
            "---\ntitle: Src\n---\n\nSee [[Target Note]] and [[other]].\n",
        )
        self.write("target-note.md", "# Target Note\n\ntarget body\n")
        core.index_vault(verbose=False)

        health = core.index_health()
        self.assertEqual(health["files"], 2)
        self.assertGreater(health["chunks"], 0)
        self.assertEqual(health["chunks"], health["vec_chunks"])
        self.assertEqual(health["chunks"], health["fts_rows"])
        self.assertGreaterEqual(health["backlinks_rows"], 2)
        self.assertEqual(health["vec_chunks_orphans"], 0)
        self.assertEqual(health["fts_orphans"], 0)
        self.assertEqual(health["quarantined"], 0)
        self.assertLess(health["backlinks_per_file_max"], core.BACKLINKS_PER_FILE_WARN)
        self.assertEqual(health["flags"], [])
        self.assertGreater(health["db_bytes"], 0)
        self.assertIsNotNone(health["last_index_ts"])

    def test_index_health_flags_vec_chunks_orphans(self):
        """Same orphan-construction technique as
        test_insert_pending_chunks_skips_orphaned_vec_chunks_rowid — a row in
        vec_chunks with no matching chunks.id, exactly the v0.28.3 bug shape.
        index_health must count it and raise the vec_orphans flag.
        """
        self.write("a.md", "# A\n\nalpha content\n")
        core.index_vault(verbose=False)

        db = sqlite3.connect(config.INDEX_PATH)
        db.enable_load_extension(True)
        sqlite_vec.load(db)
        db.enable_load_extension(False)
        try:
            max_id = db.execute("SELECT MAX(id) FROM chunks").fetchone()[0]
            orphan_rowid = max_id + 1
            blob = sqlite_vec.serialize_float32([0.0] * _DIM)
            db.execute(
                "INSERT INTO vec_chunks(rowid, embedding) VALUES (?, ?)",
                (orphan_rowid, blob),
            )
            db.commit()
        finally:
            db.close()

        health = core.index_health()
        self.assertGreater(health["vec_chunks_orphans"], 0)
        self.assertIn("vec_orphans", health["flags"])

    def test_index_health_flags_fts_orphans(self):
        """Same shape as the vec_chunks orphan test, for chunks_fts — index_health
        reads chunks_fts_docsize (fts5's own shadow table) rather than the fts5
        vtab itself; this pins that query against the vtab's own ground truth.
        """
        self.write("a.md", "# A\n\nalpha content\n")
        core.index_vault(verbose=False)

        db = sqlite3.connect(config.INDEX_PATH)
        try:
            max_id = db.execute("SELECT MAX(id) FROM chunks").fetchone()[0]
            orphan_rowid = max_id + 1
            db.execute(
                "INSERT INTO chunks_fts(rowid, text) VALUES (?, ?)",
                (orphan_rowid, "orphaned fts row"),
            )
            db.commit()
        finally:
            db.close()

        health = core.index_health()
        self.assertGreater(health["fts_orphans"], 0)
        self.assertIn("fts_orphans", health["flags"])

    def test_index_health_counts_orphan_when_row_counts_match(self):
        """A chunk missing its vector plus an orphan vector keeps the counts equal;
        the id fingerprint must still route to the exact orphan count."""
        self.write("a.md", "# A\n\nalpha content\n\n## Two\n\nmore alpha\n")
        core.index_vault(verbose=False)

        db = sqlite3.connect(config.INDEX_PATH)
        db.enable_load_extension(True)
        sqlite_vec.load(db)
        db.enable_load_extension(False)
        try:
            min_id, max_id = db.execute("SELECT MIN(id), MAX(id) FROM chunks").fetchone()
            db.execute("DELETE FROM vec_chunks WHERE rowid=?", (min_id,))
            db.execute(
                "INSERT INTO vec_chunks(rowid, embedding) VALUES (?, ?)",
                (max_id + 1, sqlite_vec.serialize_float32([0.0] * _DIM)),
            )
            db.commit()
        finally:
            db.close()

        health = core.index_health()
        self.assertEqual(health["chunks"], health["vec_chunks"])
        self.assertEqual(health["vec_chunks_orphans"], 1)
        self.assertIn("vec_orphans", health["flags"])
        self.assertEqual(health["fts_orphans"], 0)

    def test_connection_pragmas_and_files_mtime_index(self):
        self.write("a.md", "# A\n\nalpha content\n")
        core.index_vault(verbose=False)
        w = core.writer_connect()
        self.assertEqual(w.execute("PRAGMA synchronous").fetchone()[0], 1)
        self.assertEqual(w.execute("PRAGMA mmap_size").fetchone()[0], core._MMAP_BYTES)
        names = {r[0] for r in w.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        self.assertIn("files_mtime", names)
        r = core.reader_connect()
        self.assertEqual(r.execute("PRAGMA mmap_size").fetchone()[0], core._MMAP_BYTES)

    def test_reader_does_not_need_files_mtime_index(self):
        """Indexes built before files_mtime existed stay readable (reader is mode=ro)."""
        self.write("a.md", "# A\n\nalpha content\n")
        core.index_vault(verbose=False)
        core.writer_close()
        core.reader_close()
        db = sqlite3.connect(config.INDEX_PATH)
        db.execute("DROP INDEX files_mtime")
        db.commit()
        db.close()
        core._schema_ready.discard(f"{config.INDEX_PATH.resolve()}#ro")
        self.assertEqual(core.recent_notes(limit=5)[0][0], "a.md")

    def test_full_rebuild_analyzes_but_incremental_does_not(self):
        self.write("a.md", "# A\n\nalpha content\n")
        core.index_vault(verbose=False)

        def has_stats() -> bool:
            db = sqlite3.connect(config.INDEX_PATH)
            try:
                return bool(
                    db.execute(
                        "SELECT 1 FROM sqlite_master WHERE name='sqlite_stat1'"
                    ).fetchone()
                )
            finally:
                db.close()

        self.assertFalse(has_stats())
        core.index_vault(rebuild=True, verbose=False)
        self.assertTrue(has_stats())
        self.assertTrue(core.search("alpha", k=1, hybrid=False))

    def test_filter_notes_equality_and_contains(self):
        self.write("a.md", "---\nstatus: active\ntags: [x]\n---\n\n# A\n\nbody a\n")
        self.write("b.md", "---\nstatus: done\ntags: [y]\n---\n\n# B\n\nbody b\n")
        core.index_vault(verbose=False)
        total, rows = core.filter_notes({"status": "active"})
        self.assertEqual(total, 1)
        self.assertEqual(rows[0][1], "a.md")
        total, rows = core.filter_notes({"tags": {"$contains": "y"}})
        self.assertEqual(total, 1)
        self.assertEqual(rows[0][1], "b.md")

    def test_filter_notes_bare_eq_matches_list_tags(self):
        # Bare/eq used to SQL-pushdown and miss array FM; must match like $contains.
        self.write("a.md", "---\nstatus: active\ntags: [apo, vault]\n---\n\n# A\n\nbody a\n")
        self.write("b.md", "---\nstatus: active\ntags: [other]\n---\n\n# B\n\nbody b\n")
        core.index_vault(verbose=False)
        total, rows = core.filter_notes({"tags": "apo"})
        self.assertEqual(total, 1)
        self.assertEqual(rows[0][1], "a.md")
        total, rows = core.filter_notes({"tags": {"$eq": "apo"}})
        self.assertEqual(total, 1)
        self.assertEqual(rows[0][1], "a.md")

    def test_filter_notes_loose_eq_numeric_string(self):
        self.write("a.md", "---\ncount: 5\n---\n\n# A\n\nbody a\n")
        self.write("b.md", "---\ncount: 7\n---\n\n# B\n\nbody b\n")
        core.index_vault(verbose=False)
        total, rows = core.filter_notes({"count": "5"})
        self.assertEqual(total, 1)
        self.assertEqual(rows[0][1], "a.md")

    def test_filter_notes_exists_still_sql_pages(self):
        for i in range(5):
            self.write(
                f"n{i}.md",
                f"---\nstatus: active\nseq: {i}\n---\n\n# N{i}\n\nbody {i}\n",
            )
        core.index_vault(verbose=False)
        total, rows = core.filter_notes({"status": {"$exists": True}}, limit=2)
        self.assertEqual(total, 5)
        self.assertEqual(len(rows), 2)

    def test_filter_notes_in_operator(self):
        self.write("a.md", "---\nstatus: active\ntags: [x, z]\n---\n\n# A\n\nbody a\n")
        self.write("b.md", "---\nstatus: waiting\ntags: [y]\n---\n\n# B\n\nbody b\n")
        self.write("c.md", "---\nstatus: done\ntags: [q]\n---\n\n# C\n\nbody c\n")
        core.index_vault(verbose=False)
        total, rows = core.filter_notes({"status": {"$in": ["active", "waiting"]}})
        self.assertEqual(total, 2)
        self.assertEqual({r[1] for r in rows}, {"a.md", "b.md"})
        total, rows = core.filter_notes({"tags": {"$in": ["z"]}})
        self.assertEqual(total, 1)
        self.assertEqual(rows[0][1], "a.md")
        total, rows = core.filter_notes({"status": {"$in": []}})
        self.assertEqual(total, 0)
        self.assertEqual(rows, [])

    def test_filter_notes_sql_limit_pages(self):
        for i in range(5):
            self.write(
                f"n{i}.md",
                f"---\nstatus: active\nseq: {i}\n---\n\n# N{i}\n\nbody {i}\n",
            )
        core.index_vault(verbose=False)
        total, rows = core.filter_notes({"status": "active"}, limit=2)
        self.assertEqual(total, 5)
        self.assertEqual(len(rows), 2)

    def test_filter_notes_offset_pages(self):
        for i in range(5):
            self.write(
                f"o{i}.md",
                f"---\nstatus: open\nseq: {i}\n---\n\n# O{i}\n\nbody {i}\n",
            )
        core.index_vault(verbose=False)
        total, page0 = core.filter_notes({"status": "open"}, limit=2, offset=0)
        total2, page1 = core.filter_notes({"status": "open"}, limit=2, offset=2)
        self.assertEqual(total, 5)
        self.assertEqual(total2, 5)
        self.assertEqual(len(page0), 2)
        self.assertEqual(len(page1), 2)
        self.assertNotEqual({r[1] for r in page0}, {r[1] for r in page1})
        _, page_tail = core.filter_notes({"status": "open"}, limit=2, offset=4)
        self.assertEqual(len(page_tail), 1)

    def test_filter_notes_sort_last_activity_asc(self):
        self.write(
            "old.md",
            "---\nstatus: active\nlast_activity: '2026-07-10 16:00'\n---\n\n# Old\n\nbody\n",
        )
        self.write(
            "mid.md",
            "---\nstatus: active\nlast_activity: '2026-07-15 08:10'\n---\n\n# Mid\n\nbody\n",
        )
        self.write(
            "new.md",
            "---\nstatus: active\nlast_activity: '2026-08-10 09:46'\n---\n\n# New\n\nbody\n",
        )
        self.write(
            "missing.md",
            "---\nstatus: active\n---\n\n# Missing\n\nbody\n",
        )
        core.index_vault(verbose=False)
        total, rows = core.filter_notes(
            {"status": "active"},
            sort="last_activity",
            order="asc",
        )
        self.assertEqual(total, 4)
        self.assertEqual([r[1] for r in rows], ["old.md", "mid.md", "new.md", "missing.md"])

    def test_filter_notes_sort_last_activity_desc_nulls_last(self):
        self.write(
            "old.md",
            "---\nstatus: open\nlast_activity: '2026-07-10 16:00'\n---\n\n# Old\n\nbody\n",
        )
        self.write(
            "new.md",
            "---\nstatus: open\nlast_activity: '2026-08-10 09:46'\n---\n\n# New\n\nbody\n",
        )
        self.write(
            "missing.md",
            "---\nstatus: open\n---\n\n# Missing\n\nbody\n",
        )
        core.index_vault(verbose=False)
        total, rows = core.filter_notes(
            {"status": "open"},
            sort="last_activity",
            order="desc",
        )
        self.assertEqual(total, 3)
        self.assertEqual([r[1] for r in rows], ["new.md", "old.md", "missing.md"])

    def test_filter_notes_sort_mtime_asc(self):
        self.write("a.md", "---\nstatus: live\n---\n\n# A\n\nbody\n")
        core.index_vault(verbose=False)
        time.sleep(0.02)
        self.write("b.md", "---\nstatus: live\n---\n\n# B\n\nbody\n")
        core.index_vault(verbose=False)
        total, rows = core.filter_notes({"status": "live"}, sort="modified", order="asc")
        self.assertEqual(total, 2)
        self.assertEqual([r[1] for r in rows], ["a.md", "b.md"])

    def test_filter_notes_invalid_sort_raises(self):
        with self.assertRaises(ValueError):
            core.filter_notes({}, sort="bad-key!")
        with self.assertRaises(ValueError):
            core.filter_notes({}, order="sideways")

    def test_filter_notes_elem_match_todos(self):
        self.write(
            "plans/a.md",
            "---\nokf_type: Plan\ntodos:\n"
            "  - id: x\n    status: pending\n"
            "  - id: y\n    status: completed\n"
            "---\n\n# A\n",
        )
        self.write(
            "plans/b.md",
            "---\nokf_type: Plan\ntodos:\n"
            "  - id: z\n    status: completed\n"
            "---\n\n# B\n",
        )
        self.write(
            "plans/c.md",
            "---\nokf_type: Note\ntags: [pending]\n---\n\n# C\n",
        )
        core.index_vault(verbose=False)

        total, rows = core.filter_notes(
            {"okf_type": "Plan", "todos": {"$elemMatch": {"status": "pending"}}}
        )
        self.assertEqual(total, 1)
        self.assertEqual(rows[0][1], "plans/a.md")

        total, rows = core.filter_notes(
            {
                "okf_type": "Plan",
                "todos": {"$elemMatch": {"id": "x", "status": "pending"}},
            }
        )
        self.assertEqual(total, 1)
        self.assertEqual(rows[0][1], "plans/a.md")

        # Correlated: id=y is completed, not pending — no match
        total, rows = core.filter_notes(
            {
                "todos": {"$elemMatch": {"id": "y", "status": "pending"}},
            }
        )
        self.assertEqual(total, 0)

        # Dotted sugar — any element's status
        total, rows = core.filter_notes({"todos.status": "pending"})
        self.assertEqual(total, 1)
        self.assertEqual(rows[0][1], "plans/a.md")

        # $contains on list-of-dicts must not match scalar rhs
        total, rows = core.filter_notes({"todos": {"$contains": "pending"}})
        self.assertEqual(total, 0)

    def test_recent_preview_and_frontmatter_field(self):
        self.write("t.md", "---\ntitle: Hello\n---\n\n# Head\n\npreview body here\n")
        core.index_vault(verbose=False)
        rows = core.recent_notes_preview(limit=5)
        self.assertTrue(rows)
        self.assertEqual(rows[0]["path"], "t.md")
        self.assertIn("preview", rows[0]["first_line"].lower())
        self.assertTrue(rows[0].get("chunk_hash"))
        self.assertEqual(rows[0].get("frontmatter", {}).get("title"), "Hello")
        self.assertEqual(core.frontmatter_field("t.md", "title"), "Hello")

    def test_snippet_chars_and_exclude_compile(self):
        self.write("projects/a.md", "# A\n\nzebra alpha long body text for snippet\n")
        self.write("personal/b.md", "# B\n\nzebra beta\n")
        core.index_vault(verbose=False)
        full = core.search("zebra", k=5, hybrid=False)
        self.assertTrue(full)
        snip = core.search("zebra", k=5, hybrid=False, snippet_chars=12)
        self.assertTrue(all(len(h.text) <= 12 for h in snip))
        prefs, globs = core._compile_excludes(["projects/*", "**/secret*.md"])
        self.assertEqual(prefs, ["projects/"])
        self.assertTrue(globs)
        self.assertTrue(core._path_excluded("projects/a.md", prefs, globs))
        self.assertFalse(core._path_excluded("personal/b.md", prefs, globs))

    def test_lookup_chunk_include_text(self):
        self.write("a.md", "# A\n\nlookup body here\n")
        core.index_vault(verbose=False)
        hits = core.search("lookup body", k=1, hybrid=False)
        self.assertTrue(hits)
        ch = hits[0].chunk_hash
        full = core.lookup_chunk(ch, include_text=True)
        meta = core.lookup_chunk(ch, include_text=False)
        self.assertIsNotNone(full)
        self.assertIsNotNone(meta)
        assert full is not None and meta is not None
        self.assertIn("content", full)
        self.assertNotIn("content", meta)
        self.assertEqual(full["path"], meta["path"])
        self.assertEqual(full["start_line"], meta["start_line"])
        self.assertIn("lookup", (full.get("content") or "").lower())

    def test_iter_notes_prunes_obsidian(self):
        obs = self.vault / ".obsidian" / "plugins"
        obs.mkdir(parents=True)
        (obs / "noise.md").write_text("# noise\n", encoding="utf-8")
        self.write("ok.md", "# Ok\n\nvisible\n")
        paths = list(core._iter_notes(self.vault, core._load_ignore()))
        rels = {p.relative_to(self.vault).as_posix() for p in paths}
        self.assertIn("ok.md", rels)
        self.assertNotIn(".obsidian/plugins/noise.md", rels)

    def test_blake2_hashes_and_migration_without_reembed(self):
        sample = "hello vault\n"
        self.assertEqual(len(core._file_hash(sample)), 64)
        self.assertEqual(len(core._content_hash(sample)), 16)
        self.assertNotEqual(
            core._file_hash(sample),
            hashlib.sha256(sample.encode()).hexdigest(),
        )

        self.write("keep.md", "---\ntitle: Keep\n---\n\n# Keep\n\nstable body zebra\n")
        core.index_vault(verbose=False)
        # Simulate a pre-blake2 index: sha256 digests + stale meta.
        db = core.writer_connect(ensure_hash=False)
        text = (self.vault / "keep.md").read_text(encoding="utf-8")
        db.execute(
            "UPDATE files SET hash=?",
            (hashlib.sha256(text.encode()).hexdigest(),),
        )
        for rid, ctext in db.execute("SELECT id, text FROM chunks"):
            db.execute(
                "UPDATE chunks SET content_hash=? WHERE id=?",
                (hashlib.sha256((ctext or "").encode()).hexdigest()[:16], rid),
            )
        db.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES('hash_algo', 'sha256')"
        )
        db.commit()
        core.writer_close()

        embed_calls = {"n": 0}
        real_embed = core.embed

        def counting(texts, **kwargs):
            embed_calls["n"] += len(texts)
            return real_embed(texts, **kwargs)

        embeddings.embed = counting
        try:
            core.index_vault(verbose=False)
        finally:
            embeddings.embed = real_embed
        self.assertEqual(embed_calls["n"], 0)
        db = core.reader_connect()
        algo = db.execute("SELECT value FROM meta WHERE key='hash_algo'").fetchone()[0]
        self.assertEqual(algo, core.HASH_ALGO)
        stored = db.execute("SELECT hash FROM files WHERE path='keep.md'").fetchone()[0]
        self.assertEqual(stored, core._file_hash(text))
        ch = db.execute("SELECT content_hash, text FROM chunks LIMIT 1").fetchone()
        self.assertEqual(ch[0], core._content_hash(ch[1]))


if __name__ == "__main__":
    unittest.main()
