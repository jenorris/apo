"""OQ2: a read-only reader on an index that predates a column does not fail."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from unittest import mock

from apo_engine import config, core, index_db
from apo_engine import embeddings


def test_reader_opens_an_unmigrated_index(tmp_path: Path):
    vault = tmp_path / "v"
    vault.mkdir()
    (vault / "a.md").write_text("# A\n\nhello\n", encoding="utf-8")
    db_path = tmp_path / "i.db"
    with mock.patch.object(config, "NOTES_ROOT", vault), mock.patch.object(config, "INDEX_PATH", db_path), \
            mock.patch.object(config, "COLLECTION", "ro_mig"), \
            mock.patch.object(embeddings, "embed", lambda texts, **k: [[1.0] + [0.0] * 15 for _ in texts]):
        core.index_vault(rebuild=True, verbose=False)
        core.writer_close()
        core.reader_close()
        raw = sqlite3.connect(db_path)
        raw.execute("DROP INDEX IF EXISTS chunks_content_hash")
        raw.execute("ALTER TABLE chunks DROP COLUMN content_hash")  # an older engine schema
        raw.commit()
        raw.close()
        index_db._schema_ready.clear()
        db = index_db.connect(read_only=True)  # used to raise "attempt to write a readonly database"
        assert db.execute("SELECT count(*) FROM files").fetchone()[0] == 1
        db.close()
