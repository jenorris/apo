"""vec0 point ops on the reindex path.

sqlite-vec runs ``MAX(rowid)`` and ``DELETE ... WHERE rowid IN (...)`` on a vec0
table as full scans, so one note's reindex cost grew with the whole index. The
write path now probes and deletes vec rows by ``rowid = ?`` only.
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import sqlite_vec

from apo_engine import config, core, index_db

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
from test_core import _DIM, VaultTestCase  # noqa: E402


def _raw_db() -> sqlite3.Connection:
    db = sqlite3.connect(config.INDEX_PATH)
    db.enable_load_extension(True)
    sqlite_vec.load(db)
    db.enable_load_extension(False)
    return db


class VecFreeBaseTest(VaultTestCase):
    def test_scattered_debris_inside_the_target_range_is_skipped(self):
        self.write("a.md", "# A\n\nalpha content\n")
        core.index_vault(verbose=False)
        db = _raw_db()
        try:
            max_id = db.execute("SELECT MAX(id) FROM chunks").fetchone()[0]
            blob = sqlite_vec.serialize_float32([0.0] * _DIM)
            # Debris not at max+1: a gap, then two more leftovers further up.
            for rid in (max_id + 2, max_id + 4, max_id + 5):
                db.execute("INSERT INTO vec_chunks(rowid, embedding) VALUES (?, ?)", (rid, blob))
            db.commit()
            self.assertEqual(index_db._vec_free_base(db, max_id, 1), max_id)
            self.assertEqual(index_db._vec_free_base(db, max_id, 2), max_id + 5)
        finally:
            db.close()

        self.write("b.md", "# B\n\nbeta content\n\n## B2\n\nbeta two\n\n## B3\n\nbeta three\n")
        core.index_vault(verbose=False)  # must not raise sqlite3.IntegrityError

        hits = core.search("beta", k=3, hybrid=False)
        self.assertTrue(hits)
        self.assertEqual(hits[0].path, "b.md")

    def test_missing_vec_table_returns_the_base(self):
        db = sqlite3.connect(":memory:")
        self.assertEqual(index_db._vec_free_base(db, 7, 3), 7)


class ReindexAvoidsVecScansTest(VaultTestCase):
    def test_reindex_issues_no_vec0_full_scans(self):
        self.write("a.md", "# A\n\nalpha\n\n## Two\n\nsecond\n")
        core.index_vault(verbose=False)
        self.write("a.md", "# A\n\nalpha changed\n\n## Two\n\nsecond\n\n## Three\n\nthird\n")

        statements: list[str] = []
        db = core.writer_connect()
        db.set_trace_callback(statements.append)
        try:
            core.index_file(self.vault / "a.md")
        finally:
            db.set_trace_callback(None)

        vec_sql = [s for s in statements if "vec_chunks" in s]
        self.assertTrue(vec_sql, "expected vec_chunks statements on reindex")
        for sql in vec_sql:
            self.assertNotIn("MAX(rowid)", sql)
            self.assertNotIn("rowid IN", sql)
        health = core.index_health()
        self.assertEqual(health["chunks"], health["vec_chunks"])
        self.assertEqual(health["vec_chunks_orphans"], 0)
