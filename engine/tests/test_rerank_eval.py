"""Cross-encoder rerank hook + search-eval harness (no Ollama, no fastembed)."""

from __future__ import annotations

import hashlib
import re
import shutil
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from apo_engine import config, core, ops
from apo_engine.ext.rerank import rerank, search_eval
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


class _StubEncoder:
    """Scores docs by count of a marker token — deterministic reorder."""

    def __init__(self, marker: str) -> None:
        self.marker = marker

    def rerank(self, query: str, docs: list[str]):
        return [float(d.lower().count(self.marker)) for d in docs]


class RerankVaultTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="apo-rerank-"))
        self.vault = self.tmp / "vault"
        self.vault.mkdir()
        # Both notes mention "alpha"; only the second contains the stub marker.
        (self.vault / "first.md").write_text(
            "# First\n\nalpha alpha alpha common words\n", encoding="utf-8"
        )
        (self.vault / "second.md").write_text(
            "# Second\n\nalpha zebra marker body\n", encoding="utf-8"
        )
        self._patches = [
            mock.patch.object(config, "NOTES_ROOT", self.vault),
            mock.patch.object(config, "INDEX_PATH", self.tmp / "index.db"),
            mock.patch.object(config, "COLLECTION", "rerank_test"),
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

    def test_rerank_reorders_and_flags_response(self):
        with (
            mock.patch.object(config, "RERANK", True),
            mock.patch.object(rerank, "_get_encoder", lambda: (_StubEncoder("zebra"), None)),
        ):
            out = ops.search("alpha", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertTrue(out.get("reranked"), out)
        self.assertEqual(out["results"][0]["path"], "second.md")
        # Position-aware blend (search-quality.md eval, 2026-08-27: rerank + blend
        # beat rerank-alone by +0.031 MRR@5 on a 24-query labeled set, recovering a
        # miss the full-override reranker introduced) — no longer a flat re-normalize
        # to exactly 1.0. Top retrieval rank blends at 75% retrieval / 25% reranker,
        # so a reranker-favored doc that wasn't already the #1 retrieval hit lands
        # just under 1.0, not at it.
        self.assertGreaterEqual(out["results"][0]["score"], 0.9)
        self.assertLess(out["results"][0]["score"], 1.0)

    def test_rerank_missing_dep_falls_back_with_warning(self):
        with (
            mock.patch.object(config, "RERANK", True),
            mock.patch.object(
                rerank, "_get_encoder", lambda: (None, "fastembed not installed — pip install …")
            ),
        ):
            out = ops.search("alpha", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertNotIn("reranked", out)
        self.assertIn("rerank unavailable", out.get("warning", ""))
        self.assertTrue(out["results"])  # fused order still returned

    def test_rerank_off_by_default(self):
        out = ops.search("alpha", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertNotIn("reranked", out)

    def test_default_exclude_applies_to_unscoped_search_only(self):
        (self.vault / "noise").mkdir()
        (self.vault / "noise" / "log.md").write_text(
            "# Log\n\nalpha alpha alpha alpha noise entry\n", encoding="utf-8"
        )
        core.index_vault(verbose=False)
        contract_dir = self.vault / "system" / "contracts"
        contract_dir.mkdir(parents=True)
        (contract_dir / "search-contract.schema.yaml").write_text(
            "search_contract_version: '0.1'\ndefault_exclude:\n  - noise/*\n",
            encoding="utf-8",
        )
        from apo_engine import search_contract

        search_contract.clear_default_exclude_cache()
        unscoped = ops.search("alpha", limit=5)
        scoped = ops.search("alpha", folder="noise", limit=5)
        explicit = ops.search("alpha", limit=5, exclude=["first*"])
        search_contract.clear_default_exclude_cache()
        self.assertEqual(unscoped.get("default_exclude"), ["noise/*"])
        self.assertNotIn("noise/log.md", [r["path"] for r in unscoped["results"]])
        self.assertIn("noise/log.md", [r["path"] for r in scoped["results"]])
        self.assertNotIn("default_exclude", scoped)
        self.assertNotIn("default_exclude", explicit)
        self.assertIn("noise/log.md", [r["path"] for r in explicit["results"]])

    def test_search_eval_reports_hit_and_miss(self):
        eval_file = self.tmp / "eval.yaml"
        eval_file.write_text(
            textwrap.dedent(
                """
                k: 3
                queries:
                  - query: "zebra marker"
                    expect: ["second.md"]
                  - query: "alpha"
                    expect: ["does-not-exist.md"]
                """
            ),
            encoding="utf-8",
        )
        report = search_eval.run_eval(eval_file)
        self.assertTrue(report["ok"])
        self.assertEqual(report["queries"], 2)
        self.assertEqual(report["hit_at_k"], 0.5)
        self.assertGreater(report["mrr_at_k"], 0.0)
        # `does-not-exist.md` isn't in the fixture vault at all — the staleness
        # gate (search_eval.check_stale_expects) correctly flags this as STALE,
        # not an ordinary ranking MISS (see test_search_eval_staleness.py for the
        # gate's own tests).
        self.assertEqual(report["stale_expect_count"], 1)
        text = search_eval.format_report(report)
        self.assertIn("STALE", text)


if __name__ == "__main__":
    unittest.main()
