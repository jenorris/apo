"""Per-task table from bake-off result files: passes, call median and p90, repeated calls, prompt tokens.

    python benchmarks/sql_bakeoff/summarize.py results/a.jsonl [results/b.jsonl ...]
"""
from __future__ import annotations

import json
import statistics
import sys
from collections import defaultdict


def _p(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))] if xs else 0


def main(paths: list[str]) -> int:
    by: dict[str, list[dict]] = defaultdict(list)
    for path in paths:
        for line in open(path, encoding="utf-8"):
            r = json.loads(line)
            by[r["task"]].append(r)
    print("| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |")
    print("|---|---|---|---|---|---|---|")
    tot = defaultdict(list)
    for task, rs in by.items():
        ok = [r for r in rs if "usage" in r]
        calls = [len(r["calls"]) for r in ok]
        dups = [r.get("dup_calls", 0) for r in ok]
        tok = [r["usage"]["prompt"] for r in ok]
        crash = sum("crash" in (r.get("detail") or "") for r in rs)
        passed = sum(r["passed"] for r in rs)
        tot["pass"].append(passed), tot["runs"].append(len(rs) - crash), tot["calls"].extend(calls)
        tot["tok"].extend(tok), tot["crash"].append(crash), tot["dups"].extend(dups)
        print(f"| {task} | {passed}/{len(rs) - crash} | {_p(calls, .5):.0f} | {_p(calls, .9):.0f} | "
              f"{_p(dups, .5):.0f} | {statistics.mean(tok) if tok else 0:,.0f} | {crash or ''} |")
    print(f"\n**Total:** {sum(tot['pass'])}/{sum(tot['runs'])} passed (crashes excluded: {sum(tot['crash'])}); "
          f"calls p50 {_p(tot['calls'], .5):.0f}, p90 {_p(tot['calls'], .9):.0f}; "
          f"runs with repeated calls {sum(d > 0 for d in tot['dups'])}/{len(tot['dups'])}; "
          f"prompt tokens mean {statistics.mean(tot['tok']) if tot['tok'] else 0:,.0f}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
