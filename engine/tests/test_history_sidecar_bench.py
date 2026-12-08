"""Feasibility check for the superseded-facts bench (plan B1). Synthetic data, temp vault."""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from unittest import mock

import pytest

from apo_engine import config, core, vaults
from apo_engine.okf.contract import clear_contract_cache

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks" / "history_sidecar"))
import superseded  # noqa: E402

_DIM = 32


def _fake_embed(texts, **kwargs):
    out = []
    for t in texts:
        v = [0.0] * _DIM
        for tok in re.findall(r"\w+", t.lower()):
            v[int(hashlib.md5(tok.encode()).hexdigest(), 16) % _DIM] += 1.0
        norm = sum(x * x for x in v) ** 0.5 or 1.0
        out.append([x / norm for x in v])
    return out


def _run(tmp_path: Path, style: str) -> dict:
    vault = tmp_path / style / "vault"
    vault.mkdir(parents=True)
    facts = superseded.make_facts()
    superseded.write_vault(vault, facts, style)
    with mock.patch.object(config, "NOTES_ROOT", vault), \
            mock.patch.object(config, "INDEX_PATH", tmp_path / style / "index.db"), \
            mock.patch.object(config, "COLLECTION", f"hs_{style}"), \
            mock.patch.object(core, "embed", _fake_embed), \
            mock.patch.object(core, "query_embed", lambda q: _fake_embed([q])[0]):
        vaults.invalidate_bindings_cache()
        clear_contract_cache()
        try:
            core.index_vault(rebuild=True, verbose=False)
            return superseded.evaluate(facts)
        finally:
            vaults.invalidate_bindings_cache()


def test_bench_runs_and_separates_styles(tmp_path):
    inline = _run(tmp_path, "inline")
    current = _run(tmp_path, "current")
    print("\nB1 inline ", json.dumps(inline))
    print("B1 current", json.dumps(current))
    assert inline["queries"] == current["queries"] == 32
    # The metric sees the debt: inline bodies carry both values.
    assert inline["contradiction_rate"] == pytest.approx(1.0)
    assert current["contradiction_rate"] == 0.0
    assert current["stale_snippet_rate"] < inline["stale_snippet_rate"]
    assert current["hit_at_k"] >= inline["hit_at_k"] - 0.05


def test_sidecars_are_indexed_today(tmp_path):
    """Baseline for S0: sidecars reach search until the default ignore lands.

    Flip this assertion to ``== 0`` in the S0 PR.
    """
    current = _run(tmp_path, "current")
    assert current["sidecar_hits"] > 0
