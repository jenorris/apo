"""Measure what Apo's published MCP surface costs in every system prompt.

    cd engine && .venv/bin/python benchmarks/tool_surface.py [--toolset full|core] \\
        [--tokenize-url http://127.0.0.1:8099]

Runs the server from this checkout in a subprocess with a temp HOME, vault,
index and runtime dir (nothing real is bound or written). Prints per-tool
tokens of ``{name, description, input_schema}`` as compact JSON, plus the
handshake instructions. With ``--tokenize-url`` it counts with a llama-server
``/tokenize`` endpoint (the embedder on :8099 is EmbeddingGemma: a proxy, about
0.78x the bench model's chat-template count); otherwise it estimates chars/3.6.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "src"

_CHILD = r"""
import asyncio, json, sys
sys.path.insert(0, sys.argv[1])
from importlib.util import spec_from_file_location, module_from_spec
s = spec_from_file_location("apo_surface_server", sys.argv[1] + "/apo_engine/mcp/server.py")
m = module_from_spec(s); s.loader.exec_module(m)
from fastmcp import Client
async def go():
    async with Client(m.mcp) as c:
        return [{"name": t.name, "description": t.description or "", "input_schema": t.input_schema} for t in await c.list_tools()]
print(json.dumps({"tools": asyncio.run(go()), "instructions": m.mcp.instructions or ""}))
"""


def _list(toolset: str) -> dict:
    root = Path(tempfile.mkdtemp(prefix="apo-surface-")).resolve()
    (root / "vault").mkdir()
    (root / "home").mkdir()
    env = {"PATH": "/usr/bin:/bin", "HOME": str(root / "home"), "APO_NOTES_ROOT": str(root / "vault"),
           "APO_INDEX": str(root / "index.db"), "APO_DEFERRED_DIR": str(root / "runtime"),
           "WATCH_PID_DIR": str(root / "runtime"), "APO_RUNTIME_COLLECTION": "surface",
           "APO_QUERY_EMBED_WARM_ON_START": "0", "APO_MCP_TOOLSET": toolset}
    out = subprocess.run([sys.executable, "-c", _CHILD, str(SRC)], env=env, capture_output=True, text=True, check=True)
    return json.loads(out.stdout.strip().splitlines()[-1])


def _counter(url: str):
    if not url:
        return lambda s: round(len(s) / 3.6)

    def tok(s: str) -> int:
        req = urllib.request.Request(url.rstrip("/") + "/tokenize", json.dumps({"content": s}).encode(),
                                     {"content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return len(json.load(r)["tokens"])
    return tok


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--toolset", default="full")
    ap.add_argument("--tokenize-url", default="")
    args = ap.parse_args()
    tok = _counter(args.tokenize_url)
    d = _list(args.toolset)
    rows = [(t["name"], tok(json.dumps(t, separators=(",", ":"))), len(t["input_schema"].get("properties") or {}))
            for t in d["tools"]]
    for name, n, params in sorted(rows, key=lambda r: -r[1]):
        print(f"{name:18} {n:6d} tok  {params:2d} params")
    total, instr = sum(r[1] for r in rows), tok(d["instructions"])
    print(f"{'tools':18} {total:6d}\n{'instructions':18} {instr:6d}\n{'TOTAL':18} {total + instr:6d}  ({len(rows)} tools)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
