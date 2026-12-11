"""Agent-success benchmark: every task on each arm, N times; summary per arm.

    cd engine && .venv/bin/python benchmarks/agent_success/run.py --repeat 3 --out results.jsonl

Needs an OpenAI-compatible chat endpoint with tool calls (``--url``) and, for the
Apo arm, the embedder settings in the environment (APO_EMBED_BACKEND, APO_MODEL,
APO_LLAMACPP_URL, ...). Each run is a subprocess with its own temp vault, index
and HOME; real vaults are never bound (worker.py refuses).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def main() -> int:
    import tasks as T

    ap = argparse.ArgumentParser()
    ap.add_argument("--arms", default="apo,native")
    ap.add_argument("--tasks", default=",".join(t.id for t in T.TASKS))
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--url", default="http://127.0.0.1:8096")
    ap.add_argument("--model", default="bench")
    ap.add_argument("--out", default="")
    ap.add_argument("--styles", default="current",
                    help="vault styles for superseded tasks, e.g. inline,current (history-sidecar B2)")
    args = ap.parse_args()

    rows = []
    out = open(args.out, "a") if args.out else None
    for rep in range(args.repeat):
        for tid in args.tasks.split(","):
            sup = "superseded" in T.BY_ID[tid].tags
            for style in (args.styles.split(",") if sup else [""]):
                for arm in args.arms.split(","):
                    p = subprocess.run([sys.executable, str(HERE / "worker.py"), "--task", tid, "--arm", arm,
                                        "--url", args.url, "--model", args.model]
                                       + (["--style", style] if style else []),
                                       capture_output=True, text=True, timeout=1800)
                    line = next((ln for ln in reversed(p.stdout.splitlines()) if ln.startswith("{")), "")
                    row = json.loads(line) if line else {"task": tid, "arm": arm, "passed": False,
                                                         "detail": "worker failed: " + p.stderr.strip()[-300:]}
                    if style:
                        row.setdefault("style", style)
                    row["rep"] = rep
                    rows.append(row)
                    if out:
                        out.write(json.dumps(row) + "\n"); out.flush()
                    print(f"{tid:18} {arm + ('/' + style if style else ''):15} {'PASS' if row['passed'] else 'FAIL'}  calls={row.get('turns', '-'):>2} "
                          f"err={row.get('tool_errors', '-')} tok={sum((row.get('usage') or {}).values())} "
                          f"{row.get('seconds', '-')}s  {row['detail'][:70]}", flush=True)

    agg = defaultdict(lambda: defaultdict(list))
    for r in rows:
        a = agg[r["arm"] + ("/" + r["style"] if r.get("style") else "")]
        a["pass"].append(r["passed"]); a["calls"].append(r.get("turns", 0))
        a["tok"].append(sum((r.get("usage") or {}).values())); a["sec"].append(r.get("seconds", 0))
    print("\narm             pass   mean calls  mean tokens  mean s")
    for arm, a in agg.items():
        n = len(a["pass"])
        print(f"{arm:15} {sum(a['pass'])}/{n:<4} {sum(a['calls'])/n:10.1f} {sum(a['tok'])/n:12.0f} {sum(a['sec'])/n:7.1f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
