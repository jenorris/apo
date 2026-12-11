"""Summarise long-note bench jsonl: pass rate and cost per (size, layout, arm), per task, read modes.

    .venv/bin/python benchmarks/long_notes/report.py runs.jsonl
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from statistics import mean, median


def read_mode(c: dict) -> str | None:
    if c["tool"] == "read_file":
        a = json.loads(c["args"]) if c["args"].endswith("}") else {}
        return "native_range" if a.get("offset") or a.get("limit") else "native_full"
    if c["tool"] != "read_note":
        return None
    a = c["args"]
    if '"chunk_hash"' in a:
        return "chunk_hash"
    if '"toc"' in a:
        return "toc"
    if '"heading"' in a:
        return "heading"
    if "start_line" in a or "max_chars" in a:
        return "range"
    return "full"


def main(path: str) -> None:
    rows = [json.loads(ln) for ln in open(path)]
    cell = defaultdict(list)
    for r in rows:
        cell[(r["size"], r["layout"], r["arm"])].append(r)

    print("## By size x layout x arm\n")
    print("| size | layout | arm | pass | calls (mean) | prompt tok (median) | max prompt | trunc/run | overflow | agent s (mean) |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for (s, lay, arm), rs in sorted(cell.items(), key=lambda k: (k[0][0], k[0][1], k[0][2])):
        n = len(rs)
        print(f"| {s} | {lay} | {arm} | {sum(r['passed'] for r in rs)}/{n} | {mean(r.get('turns', 0) for r in rs):.1f} | "
              f"{median((r.get('usage') or {}).get('prompt', 0) for r in rs):.0f} | "
              f"{max(r.get('max_prompt', 0) for r in rs)} | {mean(r.get('truncations', 0) for r in rs):.2f} | "
              f"{sum(bool(r.get('overflow')) for r in rs)} | {mean(r.get('seconds', 0) for r in rs):.1f} |")

    print("\n## Pass by task (all arms pooled per size x layout)\n")
    tasks = sorted({r["task"] for r in rows})
    print("| size | layout | arm | " + " | ".join(tasks) + " |")
    print("|---|---|---|" + "---|" * len(tasks))
    tc = defaultdict(lambda: defaultdict(list))
    for r in rows:
        tc[(r["size"], r["layout"], r["arm"])][r["task"]].append(r["passed"])
    for k in sorted(tc):
        print(f"| {k[0]} | {k[1]} | {k[2]} | " + " | ".join(
            f"{sum(tc[k][t])}/{len(tc[k][t])}" if tc[k][t] else "-" for t in tasks) + " |")

    print("\n## Read modes (count of read calls) by size x layout x arm\n")
    modes = ["full", "toc", "heading", "chunk_hash", "range", "native_full", "native_range"]
    print("| size | layout | arm | " + " | ".join(modes) + " | search calls |")
    print("|---|---|---|" + "---|" * (len(modes) + 1))
    for k in sorted(cell):
        cnt, srch = Counter(), 0
        for r in cell[k]:
            for c in r.get("calls", []):
                m = read_mode(c)
                if m:
                    cnt[m] += 1
                srch += c["tool"] in ("search_notes", "grep")
        print(f"| {k[0]} | {k[1]} | {k[2]} | " + " | ".join(str(cnt[m]) for m in modes) + f" | {srch} |")

    print("\n## Failures\n")
    for r in rows:
        if not r["passed"]:
            print(f"- {r['size']} {r['layout']} {r['arm']} {r['task']} r{r.get('rep')}: {r['detail'][:90]}")


if __name__ == "__main__":
    main(sys.argv[1])
