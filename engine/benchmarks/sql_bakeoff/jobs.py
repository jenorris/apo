"""Job planning shared by run.py (reads) and writes.py: --resume, and what a worker without a result means.

A row whose ``detail`` contains "crash" is a crash: the run did not finish (worker died, server went away).
``--resume`` keeps every finished row in ``--out``, drops crash rows, and schedules only the repeats still
missing per (task, arm), so a paused or crashed run continues under the same tag.

A model server that answers HTTP 4xx (context overflow, a malformed request the model produced) finished the
run: that is a failure of the run, not a crash, and is never retried.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

_HTTP = re.compile(r"model server HTTP (\d{3}): ?(.*)", re.S)


def is_crash(row: dict) -> bool:
    return "crash" in str(row.get("detail", "")).lower()


def plan(out: str, ids: list[str], arms: list[str], repeat: int, resume: bool) -> list[tuple[str, str]]:
    """Jobs to run, round by round. With ``resume``, rewrite ``out`` without crash rows first."""
    done: Counter = Counter()
    if resume and out and Path(out).exists():
        keep = []
        for line in Path(out).read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if is_crash(row):
                continue
            keep.append(line)
            done[(row.get("task"), row.get("arm"))] += 1
        Path(out).write_text("".join(ln + "\n" for ln in keep), encoding="utf-8")
    jobs = []
    for rnd in range(repeat):
        for tid in ids:
            for arm in arms:
                if done[(tid, arm)] > rnd:
                    continue
                jobs.append((tid, arm))
    return jobs


def no_result_row(tid: str, arm: str, stderr: str, meta: dict) -> dict:
    """The row for a worker that printed no RESULT: a failure on HTTP 4xx, else a crash."""
    m = _HTTP.search(stderr or "")
    if m and m.group(1).startswith("4"):
        return {"task": tid, "arm": arm, "passed": False, "detail": f"model server HTTP {m.group(1)} (run failed)",
                "http_status": int(m.group(1)), "stderr": stderr[-1500:], "calls": [], **meta}
    return {"task": tid, "arm": arm, "passed": False, "detail": "worker crashed",
            "stderr": (stderr or "")[-1500:], "calls": [], **meta}
