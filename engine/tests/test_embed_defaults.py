"""Embedding defaults (0.43): EmbeddingGemma 2 via llama-server, and a query-cache key
that changes with everything that changes the query vector."""
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

from apo_engine import config, embeddings

_PROBE = (
    "import json; from apo_engine import config as c; "
    "print(json.dumps([c.EMBED_BACKEND, c.MODEL_NAME, c.LLAMACPP_URL, c.DOC_PREFIX, c.QUERY_PREFIX, c.EMBED_DIM]))"
)


def _defaults(**env):
    clean = {k: v for k, v in os.environ.items() if not k.startswith("APO_")}
    clean.update(env)
    out = subprocess.run([sys.executable, "-c", _PROBE], env=clean, capture_output=True, text=True, check=True)
    return json.loads(out.stdout.strip().splitlines()[-1])


class EmbedDefaultsTest(unittest.TestCase):
    def test_default_is_embeddinggemma_via_llamacpp(self):
        self.assertEqual(
            _defaults(),
            ["llamacpp", "embeddinggemma-2", "http://127.0.0.1:8099",
             "title: none | text: ", "task: search result | query: ", 0],
        )

    def test_ollama_keeps_bge_m3_without_prefixes(self):
        self.assertEqual(_defaults(APO_EMBED_BACKEND="ollama")[:2] + _defaults(APO_EMBED_BACKEND="ollama")[3:5],
                         ["ollama", "bge-m3", "", ""])

    def test_explicit_empty_prefix_is_respected(self):
        self.assertEqual(_defaults(APO_DOC_PREFIX="", APO_QUERY_PREFIX="")[3:5], ["", ""])


class QueryCacheKeyTest(unittest.TestCase):
    def _key(self, **over):
        base = {"MODEL_NAME": "embeddinggemma-2", "EMBED_BACKEND": "llamacpp", "EMBED_DIM": 768,
                "QUERY_PREFIX": "task: search result | query: "}
        base.update(over)
        with mock.patch.multiple(config, **base):
            return embeddings._query_embed_meta_key("pickup schedule")

    def test_key_changes_with_dim_prefix_and_backend(self):
        k = self._key()
        self.assertEqual(k, self._key())
        self.assertNotEqual(k, self._key(EMBED_DIM=512))
        self.assertNotEqual(k, self._key(QUERY_PREFIX=""))
        self.assertNotEqual(k, self._key(EMBED_BACKEND="ollama"))


if __name__ == "__main__":
    unittest.main()
