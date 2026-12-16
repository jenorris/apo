"""Mermaid chunk indexing + search (table analog)."""

from __future__ import annotations

import hashlib
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from apo_engine import config, core, ops
from apo_engine import embeddings

_DIM = 32
FIX = Path(__file__).parent / "fixtures" / "standard-data-flow.mmd"
FIX_CHD = Path(__file__).parent / "fixtures" / "cardholder-data-flow.mmd"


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


class MermaidIndexTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.vault = self.tmp / "vault"
        catalog_dir = self.vault / "diagrams/mermaid-catalog/standard-data-flow"
        catalog_dir.mkdir(parents=True)
        (catalog_dir / "diagram.mmd").write_text(FIX.read_text(encoding="utf-8"), encoding="utf-8")
        (self.vault / "diagrams/mermaid-catalog/catalog.yaml").write_text(
            yaml.dump(
                {
                    "diagrams": [
                        {
                            "slug": "standard-data-flow",
                            "title": "DFD — Standard Data Flow",
                            "type": "flowchart",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        (self.vault / "system/contracts").mkdir(parents=True, exist_ok=True)
        (self.vault / "system/contracts/mermaid-contract.schema.yaml").write_text(
            (Path(__file__).resolve().parents[2] / "docs/contracts/mermaid-contract.schema.yaml").read_text(
                encoding="utf-8"
            )
            if (Path(__file__).resolve().parents[2] / "docs/contracts/mermaid-contract.schema.yaml").is_file()
            else "mermaid_contract_version: '0.1'\ndiagrams:\n  - match: 'diagrams/mermaid-catalog/**/diagram.mmd'\n    chunk_strategy: nodes_and_edges\n",
            encoding="utf-8",
        )
        self.index = self.tmp / "index.db"
        self._patches = [
            mock.patch.object(config, "NOTES_ROOT", self.vault),
            mock.patch.object(config, "INDEX_PATH", self.index),
            mock.patch.object(config, "COLLECTION", "mermaid_index_test"),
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

    def _rows(self):
        db = core.reader_connect()
        return db.execute(
            "SELECT chunk_kind, row_key, text FROM chunks "
            "WHERE path='diagrams/mermaid-catalog/standard-data-flow/diagram.mmd' ORDER BY ord"
        ).fetchall()

    def test_emits_mermaid_chunks(self):
        kinds = [r[0] for r in self._rows()]
        self.assertIn("mermaid_file", kinds)
        self.assertIn("mermaid_node", kinds)
        self.assertGreaterEqual(kinds.count("mermaid_node"), 5)

    def test_node_flatten_contains_stripe(self):
        nodes = [r for r in self._rows() if r[0] == "mermaid_node" and r[1] == "P"]
        self.assertTrue(nodes)
        self.assertIn("Stripe", nodes[0][2])

    def test_search_finds_stripe_node(self):
        out = ops.search("Stripe payment processor standard data flow", limit=10)
        self.assertTrue(out["ok"], out)
        hits = [r for r in out["results"] if r.get("chunk_kind") == "mermaid_node"]
        self.assertTrue(hits, out["results"])


class CardholderMermaidIndexTest(unittest.TestCase):
    """Index real cardholder-data-flow.mmd and check policy-relevant flatten text."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.vault = self.tmp / "vault"
        catalog_dir = self.vault / "diagrams/mermaid-catalog/cardholder-data-flow"
        catalog_dir.mkdir(parents=True)
        (catalog_dir / "diagram.mmd").write_text(FIX_CHD.read_text(encoding="utf-8"), encoding="utf-8")
        (self.vault / "diagrams/mermaid-catalog/catalog.yaml").write_text(
            yaml.dump(
                {
                    "diagrams": [
                        {
                            "slug": "cardholder-data-flow",
                            "title": "DFD — Cardholder Data Flow",
                            "type": "flowchart",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        (self.vault / "system/contracts").mkdir(parents=True, exist_ok=True)
        contract = (
            Path(__file__).resolve().parents[2] / "docs/contracts/mermaid-contract.schema.yaml"
        )
        (self.vault / "system/contracts/mermaid-contract.schema.yaml").write_text(
            contract.read_text(encoding="utf-8")
            if contract.is_file()
            else (
                "mermaid_contract_version: '0.1'\n"
                "diagrams:\n"
                "  - match: 'diagrams/mermaid-catalog/**/diagram.mmd'\n"
                "    chunk_strategy: nodes_and_edges\n"
                "    flatten_template: '{title} > {subgraph} > {node} — {label}'\n"
            ),
            encoding="utf-8",
        )
        self.index = self.tmp / "index.db"
        self._patches = [
            mock.patch.object(config, "NOTES_ROOT", self.vault),
            mock.patch.object(config, "INDEX_PATH", self.index),
            mock.patch.object(config, "COLLECTION", "mermaid_chd_index_test"),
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

    def _rows(self):
        db = core.reader_connect()
        return db.execute(
            "SELECT chunk_kind, row_key, text FROM chunks "
            "WHERE path='diagrams/mermaid-catalog/cardholder-data-flow/diagram.mmd' ORDER BY ord"
        ).fetchall()

    def test_stripe_node_flatten_and_entity_tokens(self):
        nodes = [r for r in self._rows() if r[0] == "mermaid_node" and r[1] == "STR"]
        self.assertTrue(nodes, self._rows())
        text = nodes[0][2]
        self.assertIn("Stripe", text)
        self.assertIn("STR", text)
        self.assertIn("card", text)
        self.assertNotIn("subgraph PAY", text)
        self.assertNotIn("subgraph", text.lower())

    def test_ledger_node_flatten(self):
        nodes = [r for r in self._rows() if r[0] == "mermaid_node" and r[1] == "SKY"]
        self.assertTrue(nodes, self._rows())
        text = nodes[0][2]
        self.assertIn("ledger", text)
        self.assertIn("SKY", text)
        self.assertNotIn("subgraph", text.lower())

    def test_ledger_node_flatten_has_relational_context(self):
        # SKY's meaning is 1-hop relational: fed by Core API, feeds Stripe/Auth.net.
        nodes = [r for r in self._rows() if r[0] == "mermaid_node" and r[1] == "SKY"]
        self.assertTrue(nodes, self._rows())
        text = nodes[0][2]
        self.assertIn("from:", text)
        self.assertIn("to:", text)
        self.assertIn("Core API", text)
        self.assertIn("Stripe", text)
        self.assertIn("Authorize.net", text)

    def test_edge_chunk_uses_resolved_labels_not_raw_ids(self):
        edges = [r for r in self._rows() if r[0] == "mermaid_edge" and r[1] == "SKY->STR"]
        self.assertTrue(edges, self._rows())
        text = edges[0][2]
        self.assertIn("ledger", text.lower())
        self.assertIn("stripe", text.lower())
        self.assertNotIn("SKY --> STR", text)

    def test_file_chunk_has_catalog_prefix(self):
        files = [r for r in self._rows() if r[0] == "mermaid_file"]
        self.assertTrue(files)
        text = files[0][2]
        self.assertIn("cardholder-data-flow", text)
        self.assertIn("cardholder", text)

    def test_read_note_format_node_returns_in_out_labels(self):
        db = core.reader_connect()
        row = db.execute(
            "SELECT chunk_hash FROM chunks WHERE path=? AND chunk_kind='mermaid_node' AND row_key='SKY'",
            ("diagrams/mermaid-catalog/cardholder-data-flow/diagram.mmd",),
        ).fetchone()
        self.assertIsNotNone(row)
        out = ops.read_note(chunk_hash=row[0], format="node")
        self.assertTrue(out.get("ok", True), out)
        node = out.get("node") or {}
        self.assertEqual(node.get("id"), "SKY")
        self.assertIn("Core API", node.get("in_labels") or [])
        self.assertIn("Stripe — card", node.get("out_labels") or [])
        self.assertIn("Authorize.net — ACH", node.get("out_labels") or [])


class DefaultIncludeEdgeChunksTest(unittest.TestCase):
    """No explicit ``include_edge_chunks`` in the contract → no mermaid_edge
    chunks, since nodes now carry their own 1-hop relational context."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.vault = self.tmp / "vault"
        catalog_dir = self.vault / "diagrams/mermaid-catalog/standard-data-flow"
        catalog_dir.mkdir(parents=True)
        (catalog_dir / "diagram.mmd").write_text(FIX.read_text(encoding="utf-8"), encoding="utf-8")
        (self.vault / "diagrams/mermaid-catalog/catalog.yaml").write_text(
            yaml.dump(
                {"diagrams": [{"slug": "standard-data-flow", "title": "DFD", "type": "flowchart"}]}
            ),
            encoding="utf-8",
        )
        (self.vault / "system/contracts").mkdir(parents=True, exist_ok=True)
        (self.vault / "system/contracts/mermaid-contract.schema.yaml").write_text(
            "mermaid_contract_version: '0.1'\n"
            "diagrams:\n"
            "  - match: 'diagrams/mermaid-catalog/**/diagram.mmd'\n"
            "    chunk_strategy: nodes_and_edges\n",
            encoding="utf-8",
        )
        self.index = self.tmp / "index.db"
        self._patches = [
            mock.patch.object(config, "NOTES_ROOT", self.vault),
            mock.patch.object(config, "INDEX_PATH", self.index),
            mock.patch.object(config, "COLLECTION", "mermaid_default_edges_test"),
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

    def test_no_edge_chunks_by_default(self):
        db = core.reader_connect()
        rows = db.execute(
            "SELECT chunk_kind FROM chunks WHERE path='diagrams/mermaid-catalog/standard-data-flow/diagram.mmd'"
        ).fetchall()
        kinds = [r[0] for r in rows]
        self.assertIn("mermaid_node", kinds)
        self.assertNotIn("mermaid_edge", kinds)


if __name__ == "__main__":
    unittest.main()
