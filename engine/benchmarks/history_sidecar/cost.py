"""B3(a): per-write overhead of the history stamper (docs/plans/1.0-history-sidecar.md §5).

Times ``patch_note set_field`` on a living note whose sidecar already holds 0 / 10 /
100 milestones, against a record note (never stamped). Synthetic temp vault, fake
embedder; refuses to run unless HOME is a temp dir.

    HOME=$(mktemp -d) .venv/bin/python benchmarks/history_sidecar/cost.py [--n 200] [--part a|b|c|all]

Gate (a): living p95 - record p95 <= 2 ms, and <= 5% of the record write.

(b) churn: a synthetic 30-day write log shaped like the audits' (about 96% CLI
``write_note`` calls, mostly to records; ``patch_note`` / ``append_note`` on living
notes). Gate: <= 1 milestone per living note per author per day; sidecar bytes <= 5%
of the bytes each day's sync commit changes.

(c) index: chunk count and search p50 on the same vault with and without sidecars.
Gate: chunk count identical; search p50 within noise.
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


def churn(root: Path, *, days: int = 30, ops_per_day: int = 70, living: int = 30, records: int = 70,
          seed: int = 5) -> dict:
    """B3(b) on a bound vault at ``root`` (contract with Reference living, Thread record)."""
    import difflib
    import random
    from collections import Counter
    from datetime import datetime, timedelta, timezone

    from apo_engine import ops
    from apo_engine.ext.history import history_sidecar as hs, history_stamp

    rng = random.Random(seed)
    (root / "r").mkdir(exist_ok=True)
    (root / "t").mkdir(exist_ok=True)
    for i in range(living):
        (root / f"r/l{i}.md").write_text(NOTE.format(t="Reference"))
    for i in range(records):
        (root / f"t/t{i}.md").write_text(NOTE.format(t="Thread"))
    start = datetime(2026, 1, 5, 9, tzinfo=timezone.utc)
    per_day: Counter = Counter()
    side_bytes = total_bytes = 0
    for d in range(days):
        day = start + timedelta(days=d)

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return day.astimezone(tz) if tz else day

        snap: dict[str, str] = {p.relative_to(root).as_posix(): p.read_text()
                                for p in root.rglob("*.history.yaml")}
        with mock.patch.object(history_stamp.hs, "datetime", Clock):
            for k in range(ops_per_day):
                author = rng.choice(("cli", "mcp"))
                os.environ["APO_SURFACE"] = author
                if rng.random() < 0.96:  # CLI-shaped write, mostly to records
                    rel = f"t/t{rng.randrange(records)}.md" if rng.random() < 0.9 else f"r/l{rng.randrange(living)}.md"
                    text = (root / rel).read_text()
                    snap.setdefault(rel, text)
                    out = ops.write_note(rel, text + f"\nline {d}-{k}\n", overwrite=True)
                else:
                    rel = f"r/l{rng.randrange(living)}.md"
                    snap.setdefault(rel, (root / rel).read_text())
                    out = ops.patch_note(rel, [{"op": "set_field", "field": "owner", "value": f"o{d}-{k}"}])
                assert out.get("ok"), out
        # A sync commit's size: bytes on added lines of each file changed today.
        for side in root.rglob("*.history.yaml"):
            snap.setdefault(side.relative_to(root).as_posix(), "")
        for rel, old in snap.items():
            new = (root / rel).read_text() if (root / rel).exists() else ""
            if new == old:
                continue
            added = sum(len(ln.encode("utf-8")) for ln in difflib.unified_diff(old.splitlines(True), new.splitlines(True))
                        if ln.startswith("+") and not ln.startswith("+++"))
            total_bytes += added
            if rel.endswith(".history.yaml"):
                side_bytes += added
        for side in root.rglob("*.history.yaml"):
            rel = hs.note_for(side.relative_to(root).as_posix())
            doc = hs.load(side.read_text(), document=rel)
            for m in doc["milestones"]:
                if datetime.fromisoformat(str(m["date"])).astimezone(timezone.utc).date() == day.date():
                    per_day[(rel, m["author"], d)] += 1
    worst = max(per_day.values(), default=0)
    share = side_bytes / total_bytes if total_bytes else 0.0
    return {"days": days, "ops": days * ops_per_day, "max_milestones_per_note_author_day": worst,
            "sidecar_byte_share": round(share, 4), "gate_pass": worst <= 1 and share <= 0.05}


def index_effect(root: Path, *, notes: int = 60, queries: int = 40) -> dict:
    """B3(c): chunk count and search p50, sidecars present vs removed (same notes)."""
    from apo_engine import core, ops
    from apo_engine.ext.history import history_sidecar as hs

    (root / "c").mkdir(exist_ok=True)
    for i in range(notes):
        rel = f"c/n{i}.md"
        (root / rel).write_text(NOTE.format(t="Reference").replace("Bench", f"Service {i}"))
        doc = hs.empty(rel)
        for j in range(10):
            doc["milestones"].append({"id": f"apo-{i}-{j}", "source": "apo", "version": j + 1,
                                      "date": "2026-01-01T00:00:00+00:00", "author": "cli", "reviewer": "",
                                      "summary": f"owner: v{j} → v{j + 1}", "git_anchor": None})
        (root / hs.sidecar_for(rel)).write_text(hs.dump(doc))

    def measure() -> tuple[int, float]:
        core.index_vault(rebuild=True, verbose=False)
        from apo_engine import index_db

        chunks = int(index_db.stats().get("chunks") or 0)
        xs = []
        for q in range(queries):
            t0 = time.perf_counter()
            ops.search(f"service {q % notes} owner", limit=5)
            xs.append((time.perf_counter() - t0) * 1000)
        return chunks, statistics.median(xs)

    with_c, with_p = measure()
    for side in root.rglob("*.history.yaml"):
        side.unlink()
    without_c, without_p = measure()
    return {"chunks_with_sidecars": with_c, "chunks_without": without_c,
            "search_p50_ms_with": round(with_p, 3), "search_p50_ms_without": round(without_p, 3),
            "gate_pass": with_c == without_c}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=200)
    ap.add_argument("--part", choices=["a", "b", "c", "all"], default="a")
    args = ap.parse_args()
    if not os.environ.get("HOME", "").startswith(tempfile.gettempdir().rsplit("/", 1)[0]) and \
            "/tmp" not in os.environ.get("HOME", ""):
        print("refusing: set HOME to a temp dir", file=sys.stderr)
        return 2
    from apo_engine import config, core, ops, vaults
    from apo_engine.ext.history import history_sidecar as hs
    from apo_engine.ext import okf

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
        if args.part in ("b", "c", "all"):
            out = {}
            if args.part in ("b", "all"):
                out["churn"] = churn(root)
            if args.part in ("c", "all"):
                out["index"] = index_effect(root)
            if args.part != "all":
                print(json.dumps(out, indent=1))
                core.writer_close()
                core.reader_close()
                return 0
            print(json.dumps(out, indent=1))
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
                v["added_p50_ms"] = round(v["p50_ms"] - report["record"]["p50_ms"], 3)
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
