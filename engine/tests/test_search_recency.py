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
from apo_engine import embeddings
from apo_engine.index_models import Hit
from apo_engine.search_recency import admit_newest_capped, newest_dated_first, query_names_date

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


def _hit(path, title, score):
    return Hit(path=path, heading=title, text=title, score=score, chunk_hash=f"{path}:{title}",
               heading_level=2, start_line=1, end_line=1, source=path)


class AdmitNewestCappedUnitTest(unittest.TestCase):
    """The diversity cap must not hide a capped note's newest dated section."""

    def _run(self, hits, overflow, query="audit log retention"):
        texts, otexts = [h.heading for h in hits], [h.heading for h in overflow]
        admit_newest_capped(hits, texts, overflow, otexts, query)
        self.assertEqual(texts, [h.heading for h in hits])  # stays aligned
        return [(h.path, h.heading) for h in hits], [h.heading for h in overflow]

    def test_newest_overflow_section_joins_after_best_held(self):
        hits = [_hit("a.md", "2025-01-02", 1.0), _hit("a.md", "Thread", 0.99), _hit("b.md", "Other", 0.8)]
        overflow = [_hit("a.md", "2025-06-01", 0.95), _hit("a.md", "2026-03-04", 0.9)]
        got, left = self._run(hits, overflow)
        self.assertEqual(got, [("a.md", "2025-01-02"), ("a.md", "2026-03-04"), ("a.md", "Thread"), ("b.md", "Other")])
        self.assertEqual(left, ["2025-06-01"])

    def test_query_with_date_admits_nothing(self):
        hits, overflow = [_hit("a.md", "2025-01-02", 1.0)], [_hit("a.md", "2026-03-04", 0.95)]
        got, left = self._run(hits, overflow, "retention on 2025-01-02")
        self.assertEqual(len(got), 1)
        self.assertEqual(left, ["2026-03-04"])

    def test_out_of_band_or_older_stays_in_overflow(self):
        hits = [_hit("a.md", "2025-06-01", 1.0)]
        overflow = [_hit("a.md", "2026-03-04", 0.5), _hit("a.md", "2025-01-02", 0.99)]
        got, left = self._run(hits, overflow)
        self.assertEqual(len(got), 1)
        self.assertEqual(left, ["2026-03-04", "2025-01-02"])

    def test_note_without_held_dated_hit_is_untouched(self):
        hits = [_hit("a.md", "Thread", 1.0), _hit("b.md", "2025-01-02", 0.9)]
        overflow = [_hit("a.md", "2026-03-04", 0.95)]
        got, _ = self._run(hits, overflow)
        self.assertEqual(got, [("a.md", "Thread"), ("b.md", "2025-01-02")])

    def test_two_notes_each_admit_one(self):
        hits = [_hit("a.md", "2025-01-02", 1.0), _hit("b.md", "2025-02-02", 0.98), _hit("c.md", "Other", 0.5)]
        overflow = [_hit("b.md", "2026-01-01", 0.97), _hit("a.md", "2026-03-04", 0.96)]
        got, left = self._run(hits, overflow)
        self.assertEqual([h for _, h in got], ["2025-01-02", "2026-03-04", "2025-02-02", "2026-01-01", "Other"])
        self.assertEqual(left, [])


class PagingTest(unittest.TestCase):
    """Every page sees the same order: no hit repeats, none is lost, and a newer dated section shows."""

    def _pages(self, ranked, limit, offsets):
        from apo_engine import ops_search

        def one_vault(query, b, *, k, **kw):
            return [dict(r) for r in ranked[:k]], [], False, None

        out = []
        with mock.patch.object(ops_search, "_search_one_vault", one_vault):
            for offset in offsets:
                r = ops.search("audit log retention", limit=limit, offset=offset)
                self.assertTrue(r["ok"], r)
                self.assertEqual(r["has_more"], len(ranked) > offset + limit)
                out += [h["heading"] for h in r["results"]]
        return out

    def test_pages_partition_the_results(self):
        # Oldest first, scores close: the reorder wants to move every row.
        ranked = [_row("a.md", f"2025-{1 + i // 28:02d}-{1 + i % 28:02d}", 1.0 - i / 1000) for i in range(60)]
        titles = sorted(r["heading"] for r in ranked)
        for limit in (1, 3, 5, 7):
            with self.subTest(limit=limit):
                self.assertEqual(sorted(self._pages(ranked, limit, range(0, 60, limit))), titles)

    def test_the_first_page_shows_a_newer_section_from_the_next_page(self):
        ranked = [_row("a.md", "2025-01-02", 1.0), _row("b.md", "Intro", 0.99), _row("c.md", "Intro", 0.98),
                  _row("a.md", "2026-03-04", 0.97)] + [_row("d.md", f"P{i}", 0.5) for i in range(6)]
        self.assertEqual(self._pages(ranked, 3, [0])[0], "Log › 2026-03-04")
        self.assertEqual(self._pages(ranked, 3, [0, 3]).count("Log › 2026-03-04"), 1)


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
            mock.patch.object(embeddings, "embed", _fake_embed),
            mock.patch.object(embeddings, "query_embed", lambda q: _fake_embed([q])[0]),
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
