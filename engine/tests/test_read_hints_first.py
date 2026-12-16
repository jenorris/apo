"""read_note puts size hints (tip, truncation flags, byte counts) ahead of content.

Hosts cap tool output; a hint serialized after a long body is cut off with it.
"""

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

_DIM = 32


def _fake_embed(texts: list[str], **kwargs) -> list[list[float]]:
    out = []
    for t in texts:
        v = [0.0] * _DIM
        for tok in re.findall(r"\w+", t.lower()):
            v[int(hashlib.md5(tok.encode()).hexdigest(), 16) % _DIM] += 1.0
        norm = sum(x * x for x in v) ** 0.5 or 1.0
        out.append([x / norm for x in v])
    return out


def _thread(n: int) -> str:
    secs = "".join(f"\n## 2026-01-{1 + i % 28:02d} entry {i}\n\n- Note: item {i} " + "word " * 60 + "\n"
                   for i in range(n))
    return "---\ntitle: Long log\n---\n\n# Long log\n" + secs


BIG_SECTION = "---\ntitle: Big\n---\n\n## Big\n\n" + ("A long paragraph line. " * 40 + "\n\n") * 20


class ReadHintsFirstTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.vault = self.tmp / "vault"
        self.vault.mkdir()
        (self.vault / "log.md").write_text(_thread(80), encoding="utf-8")
        (self.vault / "big.md").write_text(BIG_SECTION, encoding="utf-8")
        self._patches = [
            mock.patch.object(config, "NOTES_ROOT", self.vault),
            mock.patch.object(config, "INDEX_PATH", self.tmp / "index.db"),
            mock.patch.object(config, "COLLECTION", "read_hints_first_test"),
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

    def _before_content(self, out: dict, *keys: str) -> None:
        order = list(out)
        for k in keys:
            self.assertIn(k, out, out.keys())
            self.assertLess(order.index(k), order.index("content"), order)
        # A host that keeps only the first part of the serialized reply still sees the hint.
        text = json.dumps(out)
        self.assertLess(text.index('"tip"'), text.index('"content"'))

    def test_large_note_auto_read_tip_before_body(self):
        out = ops.read_note("log.md")
        self.assertTrue(out["ok"], out)
        size_key = "bytes" if "bytes" in out else "size"  # renamed on develop
        self.assertGreater(out[size_key], config.FILE_TIP_BYTES)
        self._before_content(out, "tip", size_key, "truncated")
        self.assertIn("mode=toc", out["tip"])

    def test_large_heading_read_preview_flags_before_body(self):
        out = ops.read_note("big.md", heading="## Big")
        self.assertTrue(out["ok"], out)
        self._before_content(out, "tip", "preview_truncated", "section_bytes")

    def test_large_chunk_read_preview_flags_before_body(self):
        toc = ops.read_note("big.md", mode="toc")["toc"]
        h = next(e["chunk_hash"] for e in toc if e["title"] == "Big")
        out = ops.read_note("", chunk_hash=h)
        self.assertTrue(out["ok"], out)
        self._before_content(out, "tip", "preview_truncated", "section_bytes")

    def test_small_note_keys_unchanged(self):
        (self.vault / "small.md").write_text("---\ntitle: S\n---\n\nShort.\n", encoding="utf-8")
        out = ops.read_note("small.md")
        self.assertTrue(out["ok"], out)
        self.assertNotIn("tip", out)
        self.assertIn("Short.", out["content"])


if __name__ == "__main__":
    unittest.main()
