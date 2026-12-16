"""read_note mode=toc on a long outline: head + tail + line-range groups, paged by start_line/end_line."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from apo_engine import config, core, ops
from apo_engine import embeddings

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


N = 200


def _log(n: int) -> str:
    return "---\ntitle: Log\n---\n\n# Log\n" + "".join(f"\n## Entry {i:03d}\n\n- item {i}\n" for i in range(n))


class TocCompactTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.vault = self.tmp / "vault"
        self.vault.mkdir()
        (self.vault / "log.md").write_text(_log(N), encoding="utf-8")
        (self.vault / "short.md").write_text(_log(5), encoding="utf-8")
        self._patches = [
            mock.patch.object(config, "NOTES_ROOT", self.vault),
            mock.patch.object(config, "INDEX_PATH", self.tmp / "index.db"),
            mock.patch.object(config, "COLLECTION", "toc_compact_test"),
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

    def test_short_outline_unchanged(self):
        out = ops.read_note("short.md", mode="toc")
        self.assertTrue(out["ok"], out)
        self.assertEqual(len(out["toc"]), 6)
        self.assertNotIn("toc_groups", out)
        self.assertNotIn("toc_total", out)
        self.assertTrue(all(set(e) <= {"level", "title", "chunk_hash", "section_bytes", "chunk_kind"} for e in out["toc"]))

    def test_long_outline_head_tail_groups(self):
        out = ops.read_note("log.md", mode="toc")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["toc_total"], N + 1)  # + the H1
        titles = [e["title"] for e in out["toc"]]
        self.assertEqual(len(titles), 30)
        self.assertEqual(titles[0], "Log")
        self.assertEqual(titles[-1], f"Entry {N - 1:03d}")
        self.assertEqual(sum(g["count"] for g in out["toc_groups"]) + len(titles), N + 1)
        self.assertLess(list(out).index("tip"), list(out).index("toc"))
        self.assertTrue(all("_line" not in e for e in out["toc"]))
        self.assertLess(len(json.dumps(out)), 6000)

    def test_page_by_group_line_range(self):
        g = ops.read_note("log.md", mode="toc")["toc_groups"][0]
        page = ops.read_note("log.md", mode="toc", start_line=g["start_line"], end_line=g["end_line"])
        self.assertTrue(page["ok"], page)
        titles = [e["title"] for e in page["toc"]]
        self.assertEqual(titles[0], g["first"])
        self.assertEqual(titles[-1], g["last"])
        self.assertEqual(page["toc_total"], g["count"])
        self.assertNotIn("toc_groups", page)
        # Every entry still carries a chunk_hash for the follow-up section read.
        sec = ops.read_note("", chunk_hash=page["toc"][0]["chunk_hash"])
        self.assertIn(g["first"], sec["heading"])


if __name__ == "__main__":
    unittest.main()
