"""Long-note bench: tasks x sizes x layouts x arms, N reps; one JSON line per run.

    cd engine && .venv/bin/python benchmarks/long_notes/run.py --sizes 5,25,50,100,200 \\
        --layouts flat,sub --arms apo-core,apo --repeat 3 --out /path/outside/repo/runs.jsonl

Rolled layouts are identical to flat below the 32 KB trigger, so (size, sub|arch)
cells under it are skipped. Each run is an isolated subprocess (worker.py).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def main() -> int:
    import gen as G
    import tasks as T

    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", default="5,25,50,100,200")
    ap.add_argument("--layouts", default="flat,sub")
    ap.add_argument("--arms", default="apo-core,apo")
    ap.add_argument("--tasks", default=",".join(T.TASK_IDS))
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--url", default="http://127.0.0.1:8096")
    ap.add_argument("--model", default="bench")
    ap.add_argument("--out", required=True)
    ap.add_argument("--skip-done", action="store_true", help="skip (rep,size,layout,task,arm) already in --out")
    args = ap.parse_args()

    done = set()
    if args.skip_done and Path(args.out).exists():
        for ln in open(args.out):
            r = json.loads(ln)
            done.add((r["rep"], r["size"], r["layout"], r["task"], r["arm"]))
    out = open(args.out, "a")
    for rep in range(args.repeat):
        for size in map(int, args.sizes.split(",")):
            for layout in args.layouts.split(","):
                if layout != "flat" and size * 1024 <= G.ROLL_AT:
                    continue
                for tid in args.tasks.split(","):
                    for arm in args.arms.split(","):
                        key = (rep, size, layout, tid, arm)
                        if key in done:
                            continue
                        p = subprocess.run([sys.executable, str(HERE / "worker.py"), "--task", tid, "--arm", arm,
                                            "--size", str(size), "--layout", layout, "--url", args.url,
                                            "--model", args.model], capture_output=True, text=True, timeout=3600)
                        line = next((ln for ln in reversed(p.stdout.splitlines()) if ln.startswith("{")), "")
                        row = json.loads(line) if line else {
                            "task": tid, "arm": arm, "size": size, "layout": layout, "passed": False,
                            "detail": "worker failed: " + p.stderr.strip()[-400:]}
                        row["rep"] = rep
                        out.write(json.dumps(row) + "\n"); out.flush()
                        print(f"r{rep} {size:>3}K {layout:4} {tid:13} {arm:8} {'PASS' if row['passed'] else 'FAIL'} "
                              f"calls={row.get('turns', '-'):>2} trunc={row.get('truncations', '-')} "
                              f"ptok={(row.get('usage') or {}).get('prompt', 0):>6} "
                              f"{'OVF ' if row.get('overflow') else ''}{row.get('seconds', '-')}s  {row['detail'][:60]}",
                              flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
