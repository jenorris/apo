"""Summarize run.py JSONL: pass rate, calls, tokens, tool latency, failure modes per arm and family."""
from __future__ import annotations

import json
import statistics as st
import sys
from collections import defaultdict


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p * (len(xs) - 1))))] if xs else 0


def main(path: str) -> None:
    rows = [json.loads(ln) for ln in open(path) if ln.strip()]
    sys.path.insert(0, __file__.rsplit("/", 1)[0])

    # Stored answers are cut to 1200 chars (the ANSWER line can be lost), so only
    # rescore tasks whose checker changed after the run: fm_dead (Mira is dead on disk).
    for r in rows:
        if r["task"] == "fm_dead" and "answer" in r:
            r["passed"] = r["passed"] or ("forbidden ['Mira']" in r.get("detail", "") and "missing" not in r.get("detail", ""))
    by = defaultdict(list)
    for r in rows:
        by[r["arm"]].append(r)
    print("| arm | runs | pass | mean calls | tool errors | prompt tok/run | completion tok/run | tool reply tok/run | tool ms p50 | tool ms p95 | run s p50 | run s p95 | empty answers |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for arm, rs in by.items():
        ms = [c["ms"] for r in rs for c in r.get("calls", [])]
        print(f"| {arm} | {len(rs)} | {sum(r['passed'] for r in rs)}/{len(rs)} "
              f"| {st.mean(len(r.get('calls', [])) for r in rs):.1f} "
              f"| {sum(c['error'] for r in rs for c in r.get('calls', []))} "
              f"| {st.mean(r.get('usage', {}).get('prompt', 0) for r in rs):,.0f} "
              f"| {st.mean(r.get('usage', {}).get('completion', 0) for r in rs):,.0f} "
              f"| {st.mean(r.get('reply_chars', 0) for r in rs) / 4:,.0f} "
              f"| {pct(ms, .5):.1f} | {pct(ms, .95):.1f} "
              f"| {pct([r.get('seconds', 0) for r in rs], .5)} | {pct([r.get('seconds', 0) for r in rs], .95)} "
              f"| {sum(1 for r in rs if not r.get('answer'))} |")
    fams = sorted({r.get("family", "?") for r in rows})
    arms = list(by)
    print("\n| family | " + " | ".join(f"{a} pass | {a} calls" for a in arms) + " |")
    print("|---|" + "---|---|" * len(arms))
    for f in fams:
        cells = []
        for a in arms:
            rs = [r for r in by[a] if r.get("family") == f]
            cells += [f"{sum(r['passed'] for r in rs)}/{len(rs)}", f"{st.mean(len(r.get('calls', [])) for r in rs):.1f}" if rs else "-"]
        print(f"| {f} | " + " | ".join(cells) + " |")
    print("\n| task | " + " | ".join(arms) + " |")
    print("|---|" + "---|" * len(arms))
    for t in dict.fromkeys(r["task"] for r in rows):
        cells = []
        for a in arms:
            rs = [r for r in by[a] if r["task"] == t]
            cells.append(" ".join(("P" if r["passed"] else "f") + str(len(r.get("calls", []))) for r in rs))
        print(f"| {t} | " + " | ".join(cells) + " |")
    print("\nSQL-arm tool use:")
    sql = by.get("sql", [])
    q = [c for r in sql for c in r.get("calls", []) if c.get("action") == "query"]
    print(f"  runs using query: {sum(1 for r in sql if any(c.get('action') == 'query' for c in r.get('calls', [])))}/{len(sql)}; "
          f"queries {len(q)}; failed queries {sum(c['error'] for c in q)}")
    errs = defaultdict(int)
    for c in q:
        if c["error"]:
            m = c.get("msg", "")
            key = next((k for k in ("sql_error", "not_allowed", "timeout", "bad_fts", "bad_request", "unknown_vault", "read_only") if k in m), "other")
            errs[key] += 1
    print("  query errors:", dict(errs))
    tool_mix = defaultdict(lambda: defaultdict(int))
    for a, rs in by.items():
        for r in rs:
            for c in r.get("calls", []):
                tool_mix[a][c["tool"] + (("/" + c["action"]) if c.get("action") else "")] += 1
    for a, m in tool_mix.items():
        print(f"  {a} tool mix: " + ", ".join(f"{k}={v}" for k, v in sorted(m.items(), key=lambda kv: -kv[1])))


if __name__ == "__main__":
    main(sys.argv[1])
