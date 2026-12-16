"""B4 replay (plan §5) at CI size: contract arm stays clean, legacy arm accumulates stale text."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest import mock

from apo_engine import core
from apo_engine import embeddings

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks" / "history_sidecar"))
import replay  # noqa: E402


def test_replay_small(tmp_path, monkeypatch):
    monkeypatch.setenv("APO_SURFACE", "cli")
    kw = dict(notes=12, threads=4, weeks=3, per_day=2)
    with mock.patch.object(embeddings, "embed", replay.fake_embed), \
            mock.patch.object(embeddings, "query_embed", lambda q: replay.fake_embed([q])[0]):
        legacy = replay.run_arm(tmp_path, "legacy", **kw)
        contract = replay.run_arm(tmp_path, "contract", **kw)
    assert len(legacy) == len(contract) == 3
    g = replay.gate(legacy, contract)
    assert g["pass"], g
    assert all(w["contradiction_rate"] == 0 for w in contract)
    assert legacy[-1]["history_in_body"] > 0 and legacy[-1]["contradiction_rate"] > 0
    assert contract[-1]["milestones_per_note"] > 0


def test_stream_is_seeded():
    assert replay.stream(5, 1, 2, 3) == replay.stream(5, 1, 2, 3)
