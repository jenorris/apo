"""Lookup round: agent finds a note for each query of a search-eval fixture.

    cd engine && .venv/bin/python benchmarks/agent_success/lookup.py \\
        --vault ~/Notes/Work --index ~/.apo/index-<id>.db \\
        --fixture ~/.apo/search-eval-work.yaml --out lookup.jsonl

Copies the vault (without .git) and the index (sqlite backup) into a temp dir
once; every run uses the copies, never the originals. Both arms get read-only
tools: Apo's read tools vs read_file/grep/glob/list_dir. A run passes when the
final answer names one of the query's ``expect`` paths (or a path under an
``expect`` folder ending in ``/``).

The fixture holds your vault's paths: keep it outside the repo.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

APO_READ_TOOLS = {"search_notes", "read_note", "filter_notes", "backlinks", "graph_neighbors", "history", "vault"}
APO_CORE_READ_TOOLS = {"search_notes", "read_note", "filter_notes", "more_tools", "call_more"}
NATIVE_READ_TOOLS = {"read_file", "grep", "glob", "list_dir"}
PROMPT = ("Find the note in this notes vault that best matches this request: \"{q}\". "
          "Reply with the note's path (relative to the vault root) and nothing else.")


class _Q:
    inject = None
    inject_on_read = ""

    def __init__(self, q: str):
        self.prompt = PROMPT.format(q=q)


def _hit(answer: str, expect: list[str]) -> bool:
    a = answer.replace("work:", "")
    for e in expect:
        e = str(e).split(":", 1)[-1]
        if (e.endswith("/") and e in a) or (not e.endswith("/") and e in a):
            return True
    return False


def one(args) -> int:
    q = json.loads(args.query_json)
    # Under the copy dir: the metrics writer recreates runtime/ at exit, after our rmtree.
    root = Path(tempfile.mkdtemp(prefix="run-", dir=Path(args.vault_copy).parent)).resolve()
    vault, index = Path(args.vault_copy).resolve(), Path(args.index_copy).resolve()
    t0 = time.time()
    try:
        res = _run(args, q, root, vault, index)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    res.update({"query": q["query"], "set": q.get("set", ""), "arm": args.arm, "passed": _hit(res["answer"], q["expect"]),
                "seconds": round(time.time() - t0, 1), "answer": res["answer"][:400]})
    print(json.dumps(res))
    return 0


def _run(args, q, root, vault, index) -> dict:
    import worker as W

    if args.arm == "native":
        tools = [t for t in W.NATIVE_TOOLS if t["function"]["name"] in NATIVE_READ_TOOLS]
        res = asyncio.run(W._loop(W.Native(vault), W.NATIVE_SYSTEM, tools, _Q(q["query"]), vault, args.url, args.model))
    else:
        if args.arm == "apo-core":
            import os
            os.environ["APO_MCP_TOOLSET"] = "core"
        mod = W.isolate_apo(root, vault, index, build_index=False)
        allowed = APO_CORE_READ_TOOLS if args.arm == "apo-core" else APO_READ_TOOLS

        async def go():
            async with W.ApoArm(mod) as arm:
                tools = [t for t in arm.tools if t["function"]["name"] in allowed]
                return await W._loop(arm, arm.instructions, tools, _Q(q["query"]), vault, args.url, args.model)
        res = asyncio.run(go())
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vault")
    ap.add_argument("--index")
    ap.add_argument("--fixture", action="append", default=[])
    ap.add_argument("--arms", default="apo,native")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--url", default="http://127.0.0.1:8096")
    ap.add_argument("--model", default="bench")
    ap.add_argument("--out", default="")
    # worker mode (internal)
    ap.add_argument("--one", action="store_true")
    ap.add_argument("--arm")
    ap.add_argument("--query-json")
    ap.add_argument("--vault-copy")
    ap.add_argument("--index-copy")
    args = ap.parse_args()
    if args.one:
        return one(args)

    queries = []
    for f in args.fixture:
        spec = yaml.safe_load(Path(f).expanduser().read_text())
        for q in spec.get("queries") or []:
            queries.append({"query": q["query"], "expect": q["expect"], "set": Path(f).stem})

    work = Path(tempfile.mkdtemp(prefix="apo-bench-copy-")).resolve()
    vcopy, icopy = work / "vault", work / "index.db"
    try:
        subprocess.run(["rsync", "-a", "--exclude", ".git", str(Path(args.vault).expanduser()) + "/", str(vcopy) + "/"],
                       check=True)
        src = sqlite3.connect(f"file:{Path(args.index).expanduser()}?mode=ro", uri=True)
        dst = sqlite3.connect(icopy)
        src.backup(dst); dst.close(); src.close()
        out = open(args.out, "a") if args.out else None
        for rep in range(args.repeat):
            for q in queries:
                for arm in args.arms.split(","):
                    p = subprocess.run([sys.executable, __file__, "--one", "--arm", arm, "--query-json", json.dumps(q),
                                        "--vault-copy", str(vcopy), "--index-copy", str(icopy),
                                        "--url", args.url, "--model", args.model],
                                       capture_output=True, text=True, timeout=1800)
                    line = next((ln for ln in reversed(p.stdout.splitlines()) if ln.startswith("{")), "")
                    row = json.loads(line) if line else {"query": q["query"], "set": q["set"], "arm": arm,
                                                         "passed": False, "error": p.stderr.strip()[-300:]}
                    row["rep"] = rep
                    if out:
                        out.write(json.dumps(row) + "\n"); out.flush()
                    print(f"{q['set'][-10:]:10} {arm:6} {'PASS' if row['passed'] else 'FAIL'} calls={row.get('turns', '-'):>2} "
                          f"tok={sum((row.get('usage') or {}).values())} {row.get('seconds', '-')}s  {q['query'][:50]}",
                          flush=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
