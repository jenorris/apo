"""read_note(path) on a note past FILE_PREVIEW_BYTES: intro + newest sections, no write proof."""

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
from apo_engine import ops_guard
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


def _log(n: int, newest_first: bool = False) -> str:
    days = [f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}" for i in range(n)]
    if newest_first:
        days.reverse()
    secs = "".join(f"\n## {d}\n\n- entry for {d}: " + "word " * 80 + "\n" for d in days)
    return "---\ntitle: Log\n---\n\n# Log\n\nIntro line for the log.\n" + secs


class BigPreviewTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.vault = self.tmp / "vault"
        self.vault.mkdir()
        (self.vault / "log.md").write_text(_log(120), encoding="utf-8")
        (self.vault / "rlog.md").write_text(_log(120, newest_first=True), encoding="utf-8")
        (self.vault / "prose.md").write_text("# Prose\n\n" + "plain words here. " * 3000, encoding="utf-8")
        self._patches = [
            mock.patch.object(config, "NOTES_ROOT", self.vault),
            mock.patch.object(config, "INDEX_PATH", self.tmp / "index.db"),
            mock.patch.object(config, "COLLECTION", "big_preview_test"),
            mock.patch.object(embeddings, "embed", _fake_embed),
            mock.patch.object(embeddings, "query_embed", lambda q: _fake_embed([q])[0]),
        ]
        for p in self._patches:
            p.start()
        ops_guard._recent_touches.clear()
        core.index_vault(rebuild=True, verbose=False)

    def tearDown(self):
        for p in self._patches:
            p.stop()
        core.writer_close()
        core.reader_close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_blind_overwrite_refusal_gives_no_proof_for_a_note_shown_in_part(self):
        before = (self.vault / "log.md").read_text(encoding="utf-8")
        preview = ops.read_note("log.md")
        out = ops.write_note("log.md", preview["content"])
        self.assertEqual(out["error"], "overwrite_unconfirmed", out)
        for key in ("actual_modified", "frontmatter_hash", "body_hash", "content_hash"):
            self.assertNotIn(key, out)
        self.assertIn("force=true", out["message"])
        self.assertEqual((self.vault / "log.md").read_text(encoding="utf-8"), before)
        stale = ops.write_note("log.md", preview["content"], expected_modified=1.0)
        self.assertEqual(stale["error"], "stale_write", stale)
        for key in ("actual_modified", "frontmatter_hash", "body_hash", "content_hash", "tip"):
            self.assertNotIn(key, stale)
        self.assertIn("force=true", stale["message"])
        self.assertEqual((self.vault / "log.md").read_text(encoding="utf-8"), before)
        full = ops.read_note("log.md", force=True)
        out = ops.write_note("log.md", full["content"] + "\nmore\n", expected_modified=full["modified"])
        self.assertTrue(out["ok"], out)

    def test_oldest_first_log_shows_newest_tail(self):
        out = ops.read_note("log.md")
        self.assertTrue(out["ok"], out)
        self.assertGreater(out["bytes"], config.FILE_PREVIEW_BYTES)
        self.assertTrue(out["preview_truncated"])
        self.assertEqual(out["sections_total"], 120)
        self.assertLess(out["sections_shown"], 120)
        self.assertIn("Intro line for the log.", out["content"])
        self.assertIn("## 2026-05-08", out["content"])  # newest (index 119)
        self.assertNotIn("## 2026-01-01", out["content"])
        self.assertLessEqual(len(out["content"]), config.FILE_TIP_BYTES + 2500)
        self.assertIn("force=true", out["tip"])
        self.assertLess(json.dumps(out).index('"tip"'), json.dumps(out).index('"content"'))

    def test_newest_first_log_shows_head(self):
        out = ops.read_note("rlog.md")
        self.assertIn("## 2026-05-08", out["content"])
        self.assertNotIn("## 2026-01-01", out["content"])
        self.assertIn("first", out["tip"])

    def test_preview_is_no_write_proof(self):
        out = ops.read_note("log.md")
        for k in ("modified", "body_hash", "content_hash", "frontmatter_hash"):
            self.assertNotIn(k, out)
        self.assertEqual(ops_guard._recent_touches, {})

    def test_force_returns_whole_body_with_proof(self):
        out = ops.read_note("log.md", force=True)
        self.assertNotIn("preview_truncated", out)
        self.assertIn("## 2026-01-01", out["content"])
        self.assertIn("modified", out)
        self.assertIn("body_hash", out)

    def test_note_without_sections_unchanged(self):
        out = ops.read_note("prose.md")
        self.assertNotIn("preview_truncated", out)
        self.assertIn("modified", out)

    def test_append_after_preview_needs_no_read(self):
        ops.read_note("log.md")
        r = ops.append_note(path="log.md", text="## 2026-06-01\n\n- new entry")
        self.assertTrue(r["ok"], r)
        self.assertTrue((self.vault / "log.md").read_text().rstrip().endswith("- new entry"))



class SectionPreviewProofTest(BigPreviewTest):
    """F10: a truncated section read is no write proof (heading= and chunk_hash= alike)."""

    def setUp(self):
        super().setUp()
        big = "## Big\n\n" + "section words here. " * 2000 + "\n"
        (self.vault / "sec.md").write_text("# Sec\n\n" + big + "\n## Small\n\nshort\n", encoding="utf-8")
        core.index_vault(verbose=False)
        ops_guard._recent_touches.clear()

    def _assert_no_proof(self, out):
        self.assertTrue(out["preview_truncated"], out)
        for key in ("modified", "content_hash", "body_hash", "frontmatter_hash"):
            self.assertNotIn(key, out)
        # No read record either, so later writes cannot cite this read as proof.
        self.assertFalse([k for k in ops_guard._recent_touches if "sec.md" in str(k)], ops_guard._recent_touches)

    def test_heading_preview_gives_no_proof(self):
        self._assert_no_proof(ops.read_note("sec.md", heading="Big"))

    def test_chunk_preview_gives_no_proof(self):
        hit = next(r for r in ops.search("section words here", limit=10)["results"] if r["path"] == "sec.md")
        self._assert_no_proof(ops.read_note("", chunk_hash=hit["chunk_hash"]))

    def test_force_read_is_a_proof(self):
        out = ops.read_note("sec.md", heading="Big", force=True)
        self.assertIn("modified", out)
        self.assertIn("content_hash", out)

if __name__ == "__main__":
    unittest.main()
