"""S2a: search_eval `stale:` / `current:` → stale_snippet_rate and contradiction_rate."""

from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path
from unittest import mock

import pytest
import yaml

from apo_engine import config, core, vaults
from apo_engine.ext import okf
from apo_engine.ext.rerank import search_eval
from apo_engine import embeddings

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks" / "history_sidecar"))
import superseded as b1  # noqa: E402


def _fake_embed(texts, **kwargs):
    out = []
    for t in texts:
        v = [0.0] * 16
        for tok in re.findall(r"\w+", t.lower()):
            v[int(hashlib.md5(tok.encode()).hexdigest(), 16) % 16] += 1.0
        n = sum(x * x for x in v) ** 0.5 or 1.0
        out.append([x / n for x in v])
    return out


FACTS = b1.make_facts(12)


def _bind(tmp: Path, style: str):
    root = tmp / style
    b1.write_vault(root, FACTS, style, n_filler=10)
    patches = [
        mock.patch.object(config, "NOTES_ROOT", root),
        mock.patch.object(config, "INDEX_PATH", tmp / f"{style}.db"),
        mock.patch.object(config, "COLLECTION", f"s2a_{style}"),
        mock.patch.object(embeddings, "embed", _fake_embed),
        mock.patch.object(embeddings, "query_embed", lambda q: _fake_embed([q])[0]),
    ]
    for p in patches:
        p.start()
    okf.clear_contract_cache()
    vaults.invalidate_bindings_cache()
    core.index_vault(rebuild=True, verbose=False)
    return patches


def _unbind(patches):
    for p in patches:
        p.stop()
    core.writer_close()
    core.reader_close()
    okf.clear_contract_cache()
    vaults.invalidate_bindings_cache()


def _fixture(tmp: Path, *, with_stale: bool, with_current: bool = True) -> Path:
    queries = []
    for f in FACTS:
        q = {"query": f.query, "expect": [f.path]}
        if with_stale:
            q["stale"] = [f.old]
            if with_current:
                q["current"] = [f.new]
        queries.append(q)
    p = tmp / f"eval-{with_stale}-{with_current}.yaml"
    p.write_text(yaml.safe_dump({"k": 5, "queries": queries}), encoding="utf-8")
    return p


@pytest.mark.parametrize("style", ["inline", "current"])
def test_rates_separate_the_two_body_styles(tmp_path, style):
    fixture = _fixture(tmp_path, with_stale=True)
    patches = _bind(tmp_path, style)
    try:
        report = search_eval.run_eval(fixture)
    finally:
        _unbind(patches)
    sup = report["superseded"]
    assert sup["queries"] == len(FACTS) and sup["notes_read"] == len(FACTS)
    if style == "inline":
        assert sup["stale_snippet_rate"] > 0.9 and sup["contradiction_rate"] == 1.0
        assert all(r["contradiction"] for r in report["rows"])
    else:
        assert sup["stale_snippets"] == 0 and sup["contradictions"] == 0
        assert sup["snippets"] > 0
    assert "superseded" in search_eval.format_report(report)


def test_without_current_any_old_value_contradicts(tmp_path):
    fixture = _fixture(tmp_path, with_stale=True, with_current=False)
    patches = _bind(tmp_path, "inline")
    try:
        report = search_eval.run_eval(fixture)
    finally:
        _unbind(patches)
    assert report["superseded"]["contradiction_rate"] == 1.0


def test_fixture_without_stale_reports_nothing_new(tmp_path):
    fixture = _fixture(tmp_path, with_stale=False)
    patches = _bind(tmp_path, "inline")
    try:
        report = search_eval.run_eval(fixture)
    finally:
        _unbind(patches)
    assert "superseded" not in report
    assert all("stale_snippets" not in r and "contradiction" not in r for r in report["rows"])
    assert "superseded" not in search_eval.format_report(report)


def test_values_accepts_scalar_and_list():
    assert search_eval._values("x") == ["x"]
    assert search_eval._values(["a", " ", 3]) == ["a", "3"]
    assert search_eval._values(None) == []
