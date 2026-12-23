"""Single-backend search primitives: core.search_lex_only (FTS only) and
core.search_vector_only (dense KNN only)."""

from __future__ import annotations

import hashlib
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from apo_engine import config, core
from apo_engine import embeddings

_DIM = 16


def _fake_embed(texts: list[str], **kwargs) -> list[list[float]]:
    out = []
    for t in texts:
        v = [0.0] * _DIM
        for tok in re.findall(r"\w+", t.lower()):
            slot = int(hashlib.md5(tok.encode()).hexdigest(), 16) % _DIM
            v[slot] += 1.0
        norm = sum(x * x for x in v) ** 0.5 or 1.0
        out.append([x / norm for x in v])
    return out


class SearchPrimitivesIndexedTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.vault = self.tmp / "vault"
        self.vault.mkdir()
        # gribblefrotz: keyword-only match (BM25 should find it, embed vector won't
        # unless the exact token is present — _fake_embed is token-hash based).
        (self.vault / "kw.md").write_text(
            "---\ntitle: KW\n---\n\n# KW\n\ngribblefrotz appears here only.\n",
            encoding="utf-8",
        )
        (self.vault / "other.md").write_text(
            "---\ntitle: Other\n---\n\n# Other\n\nunrelated content about widgets.\n",
            encoding="utf-8",
        )
        self.index = self.tmp / "index.db"
        self._patches = [
            mock.patch.object(config, "NOTES_ROOT", self.vault),
            mock.patch.object(config, "INDEX_PATH", self.index),
            mock.patch.object(config, "COLLECTION", "search_primitives_test"),
            mock.patch.object(embeddings, "embed", _fake_embed),
            mock.patch.object(embeddings, "query_embed", lambda q: _fake_embed([q])[0]),
        ]
        for patch in self._patches:
            patch.start()
        core.index_vault(rebuild=True, verbose=False)

    def tearDown(self):
        for patch in self._patches:
            patch.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_search_lex_only_finds_keyword_hit(self):
        hits = core.search_lex_only("gribblefrotz")
        self.assertTrue(any(h.path == "kw.md" for h in hits))

    def test_search_vector_only_returns_hits(self):
        qvec = core.query_embed("gribblefrotz")
        hits = core.search_vector_only(qvec)
        self.assertTrue(hits)


if __name__ == "__main__":
    unittest.main()
