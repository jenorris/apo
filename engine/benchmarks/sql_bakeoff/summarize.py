"""Per-task table from bench-off result files: passes, call median and p90, repeated calls, prompt tokens.

    python benchmarks/sql_bakeoff/summarize.py results/a.jsonl [results/b.jsonl ...]

When the rows carry ``model`` or ``desc_variant`` (every row written since the description A/B work) and
more than one value is present, the output adds a breakout by model, by description variant, and by both,
plus a per-task pass pivot so a difference between groups shows up task by task. Rows without those fields
(older result files) count as model ``?`` / variant ``full``.
"""
from __future__ import annotations

import json
import statistics
import sys
from collections import defaultdict


def _p(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))] if xs else 0


def load(paths: list[str]) -> list[dict]:
    rows = []
    for path in paths:
        for line in open(path, encoding="utf-8"):
            if line.strip():
                rows.append(json.loads(line))
    return rows


def is_crash(r: dict) -> bool:
    return "crash" in (r.get("detail") or "")


def stats(rows: list[dict]) -> dict:
    """Numbers for one group of rows. Crashes are counted separately and left out of ``runs``."""
    ok = [r for r in rows if "usage" in r]
    calls = [len(r["calls"]) for r in ok]
    dups = [r.get("dup_calls", 0) for r in ok]
    tok = [r["usage"]["prompt"] for r in ok]
    crashes = sum(is_crash(r) for r in rows)
    return {"rows": len(rows), "runs": len(rows) - crashes, "passed": sum(bool(r["passed"]) for r in rows),
            "crashes": crashes, "calls": calls, "calls_p50": _p(calls, .5), "calls_p90": _p(calls, .9),
            "dup_runs": sum(d > 0 for d in dups), "dup_total": len(dups),
            "tokens_mean": statistics.mean(tok) if tok else 0}


def per_task(rows: list[dict]) -> str:
    by: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by[r["task"]].append(r)
    out = ["| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |",
           "|---|---|---|---|---|---|---|"]
    for task, rs in by.items():
        s = stats(rs)
        ok = [r for r in rs if "usage" in r]
        dups = [r.get("dup_calls", 0) for r in ok]
        out.append(f"| {task} | {s['passed']}/{s['runs']} | {s['calls_p50']:.0f} | {s['calls_p90']:.0f} | "
                   f"{_p(dups, .5):.0f} | {s['tokens_mean']:,.0f} | {s['crashes'] or ''} |")
    t = stats(rows)
    out.append(f"\n**Total:** {t['passed']}/{t['runs']} passed (crashes excluded: {t['crashes']}); "
               f"calls p50 {t['calls_p50']:.0f}, p90 {t['calls_p90']:.0f}; "
               f"runs with repeated calls {t['dup_runs']}/{t['dup_total']}; "
               f"prompt tokens mean {t['tokens_mean']:,.0f}.")
    return "\n".join(out)


def _group_table(rows: list[dict], keys: tuple[str, ...]) -> str:
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        groups[tuple(str(r.get(k) or ("?" if k == "model" else "full")) for k in keys)].append(r)
    out = ["| " + " | ".join(keys) + " | pass | crashes | calls p50 | calls p90 | runs with repeats | prompt tok mean |",
           "|" + "---|" * (len(keys) + 6)]
    for g in sorted(groups):
        s = stats(groups[g])
        out.append("| " + " | ".join(g) + f" | {s['passed']}/{s['runs']} | {s['crashes'] or ''} | {s['calls_p50']:.0f} | "
                   f"{s['calls_p90']:.0f} | {s['dup_runs']}/{s['dup_total']} | {s['tokens_mean']:,.0f} |")
    return "\n".join(out)


def _pivot(rows: list[dict], keys: tuple[str, ...]) -> str:
    cols = sorted({tuple(str(r.get(k) or ("?" if k == "model" else "full")) for k in keys) for r in rows})
    by: dict[str, dict[tuple, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for r in rows:
        by[r["task"]][tuple(str(r.get(k) or ("?" if k == "model" else "full")) for k in keys)].append(r)
    out = ["| task | " + " | ".join("/".join(c) for c in cols) + " |", "|---|" + "---|" * len(cols)]
    for task, g in by.items():
        cells = []
        for c in cols:
            s = stats(g.get(c, []))
            cells.append(f"{s['passed']}/{s['runs']} ({s['calls_p50']:.0f})" if g.get(c) else "")
        out.append(f"| {task} | " + " | ".join(cells) + " |")
    return "\n".join(out) + "\n\nCells: passes/runs (calls p50)."


def render(rows: list[dict]) -> str:
    parts = [per_task(rows)]
    models = {r.get("model") for r in rows}
    variants = {r.get("desc_variant") for r in rows}
    split = [k for k, vals in (("model", models), ("desc_variant", variants)) if len(vals) > 1]
    if "model" in split:
        parts += ["\n### By model\n", _group_table(rows, ("model",))]
    if "desc_variant" in split:
        parts += ["\n### By description variant\n", _group_table(rows, ("desc_variant",))]
    if len(split) == 2:
        parts += ["\n### By model and variant\n", _group_table(rows, ("model", "desc_variant"))]
    if split:
        parts += ["\n### Pass by task and group\n", _pivot(rows, tuple(split))]
    return "\n".join(parts)


def main(paths: list[str]) -> int:
    print(render(load(paths)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
