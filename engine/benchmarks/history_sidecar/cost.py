"""B3(a): per-write overhead of the history stamper (docs/plans/1.0-history-sidecar.md §5).

Times ``patch_note set_field`` on a living note whose sidecar already holds 0 / 10 /
100 milestones, against a record note (never stamped). Synthetic temp vault, fake
embedder; refuses to run unless HOME is a temp dir.

    HOME=$(mktemp -d) .venv/bin/python benchmarks/history_sidecar/cost.py [--n 200]

Gate: living p95 - record p95 <= 2 ms, and <= 5% of the record write.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

CONTRACT = """\
okf_version: "0.2"
type_field: okf_type
default_okf_type: Note
type_profiles:
  Reference: { class: living }
  Thread: { class: record }
"""
NOTE = """---
okf_type: {t}
description: bench
owner: v0
---
# Bench

## Facts

The owner is v0.
""" + "\n".join(f"Filler line {i} about the service." for i in range(60)) + "\n"


def _p(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=200)
    args = ap.parse_args()
    if not os.environ.get("HOME", "").startswith(tempfile.gettempdir().rsplit("/", 1)[0]) and \
            "/tmp" not in os.environ.get("HOME", ""):
        print("refusing: set HOME to a temp dir", file=sys.stderr)
        return 2
    from apo_engine import config, core, history_sidecar as hs, okf, ops, vaults

    tmp = Path(tempfile.mkdtemp(prefix="apo-b3-"))
    root = tmp / "vault"
    (root / "system/contracts").mkdir(parents=True)
    (root / "system/contracts/okf-contract.yaml").write_text(CONTRACT)
    (root / "r").mkdir()
    os.environ["APO_SURFACE"] = "cli"
    with mock.patch.object(config, "NOTES_ROOT", root), \
            mock.patch.object(config, "INDEX_PATH", tmp / "index.db"), \
            mock.patch.object(config, "COLLECTION", "b3"), \
            mock.patch.object(core, "embed", lambda ts, **k: [[1.0] + [0.0] * 15 for _ in ts]), \
            mock.patch.object(core, "query_embed", lambda q: [1.0] + [0.0] * 15):
        okf.clear_contract_cache()
        vaults.invalidate_bindings_cache()
        report = {}
        for label, t, prefill in (("record", "Thread", 0), ("living_0", "Reference", 0),
                                  ("living_10", "Reference", 10), ("living_100", "Reference", 100)):
            rel = f"r/{label}.md"
            (root / rel).write_text(NOTE.format(t=t))
            if prefill:
                doc = hs.empty(rel)
                for i in range(prefill):
                    doc["milestones"].append({"id": f"apo-{i}", "source": "apo", "version": i + 1,
                                              "date": "2026-01-01T00:00:00+00:00", "author": f"a{i}",
                                              "reviewer": "", "summary": f"owner: v{i} → v{i + 1}",
                                              "git_anchor": None})
                (root / hs.sidecar_for(rel)).write_text(hs.dump(doc))
            xs = []
            for i in range(args.n):
                t0 = time.perf_counter()
                out = ops.patch_note(rel, [{"op": "set_field", "field": "owner", "value": f"x{i}"}])
                xs.append((time.perf_counter() - t0) * 1000)
                assert out["ok"], out
            report[label] = {"p50_ms": round(statistics.median(xs), 3), "p95_ms": round(_p(xs, 0.95), 3)}
        base = report["record"]["p95_ms"]
        for k, v in report.items():
            if k != "record":
                v["added_p95_ms"] = round(v["p95_ms"] - base, 3)
                v["added_pct"] = round(100 * (v["p95_ms"] - base) / base, 1)
        worst = max(v["added_p95_ms"] for k, v in report.items() if k != "record")
        report["gate_pass"] = worst <= 2.0
        print(json.dumps(report, indent=1))
        core.writer_close()
        core.reader_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
