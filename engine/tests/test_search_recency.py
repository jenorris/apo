"""Search puts a note's newer dated sections first when the query names no date."""

from __future__ import annotations

import hashlib
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from apo_engine import config, core, ops
from apo_engine.search_recency import newest_dated_first, query_names_date

_DIM = 16


def _fake_embed(texts: list[str], **kwargs) -> list[list[float]]:
    out = []
    for t in texts:
        v = [0.0] * _DIM
        for tok in re.findall(r"\w+", t.lower()):
            v[int(hashlib.md5(tok.encode()).hexdigest(), 16) % _DIM] += 1.0
        norm = sum(x * x for x in v) ** 0.5 or 1.0
        out.append([x / norm for x in v])
    return out


def _row(path, title, score):
    return {"path": path, "heading": f"Log › {title}", "score": score}


class NewestDatedFirstUnitTest(unittest.TestCase):
    def test_reorders_close_dated_hits_of_one_note(self):
        rows = [_row("a.md", "2025-01-02", 1.0), _row("b.md", "Intro", 0.95),
                _row("a.md", "2026-03-04", 0.9), _row("a.md", "2025-06-01", 0.85)]
        out = newest_dated_first(rows, "audit log retention")
        self.assertEqual([r["heading"] for r in out],
                         ["Log › 2026-03-04", "Log › Intro", "Log › 2025-06-01", "Log › 2025-01-02"])
        self.assertEqual([r["score"] for r in out], [1.0, 0.95, 0.9, 0.85])
        self.assertEqual(out[1]["path"], "b.md")

    def test_query_with_date_is_untouched(self):
        rows = [_row("a.md", "2025-01-02", 1.0), _row("a.md", "2026-03-04", 0.9)]
        self.assertEqual(newest_dated_first(rows, "what was decided on 2025-01-02"), rows)
        self.assertTrue(query_names_date("decisions in 2025"))

    def test_far_lower_hit_keeps_its_place(self):
        rows = [_row("a.md", "2025-01-02", 1.0), _row("a.md", "2026-03-04", 0.5)]
        self.assertEqual(newest_dated_first(rows, "retention"), rows)

    def test_other_notes_not_mixed(self):
        rows = [_row("a.md", "2025-01-02", 1.0), _row("b.md", "2026-03-04", 0.99)]
        self.assertEqual(newest_dated_first(rows, "retention"), rows)


class SupersededFactSearchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.vault = self.tmp / "vault"
        self.vault.mkdir()
        filler = "".join(f"\n## 2025-{m:02d}-15\n\n- Note: data export backlog review {m}.\n" for m in range(2, 12))
        (self.vault / "thread.md").write_text(
            "---\ntitle: Thread\n---\n\n# Thread\n\n## 2025-01-10\n\n- Decision: set the audit log retention window to 90 days.\n"
            + filler + "\n## 2026-02-01\n\n- Decision: audit log retention changed from 90 to 400 days.\n",
            encoding="utf-8")
        self._patches = [
            mock.patch.object(config, "NOTES_ROOT", self.vault),
            mock.patch.object(config, "INDEX_PATH", self.tmp / "index.db"),
            mock.patch.object(config, "COLLECTION", "recency_test"),
            mock.patch.object(core, "embed", _fake_embed),
            mock.patch.object(core, "query_embed", lambda q: _fake_embed([q])[0]),
        ]
        for p in self._patches:
            p.start()
        core.index_vault(rebuild=True, verbose=False)

    def tearDown(self):
        for p in self._patches:
            p.stop()
        core.writer_close()
        core.reader_close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_newest_restatement_ranks_first(self):
        out = ops.search("audit log retention window", limit=3)
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["results"][0]["heading"].endswith("2026-02-01"), out["results"][0]["heading"])

    def test_dated_query_keeps_its_section(self):
        out = ops.search("audit log retention 2025-01-10", limit=3)
        self.assertTrue(out["results"][0]["heading"].endswith("2025-01-10"), out["results"][0]["heading"])


if __name__ == "__main__":
    unittest.main()
