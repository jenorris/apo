"""Offline check of the vault CLI (``cli/apo.py``) against the bench's base fixture. Not an LLM bench.

The CLI reaches the engine through ``apo_call`` (apo-remote or HTTP). Here ``apo_call`` is pointed at the
in-process MCP server built on a temp copy of the base fixture, so ``apo --vault campaign …`` runs for real
against the same vaults the bench uses, with no server, no network and no model. The remote paths
(``apo-remote`` and the HTTP client themselves) are not covered: they need a running engine.

    cd engine && PYTHONPATH=src .venv/bin/python benchmarks/sql_bakeoff/cli_offline.py

3 read cases and 2 write cases; the write cases reuse the bench's on-disk verifiers and untouched-file check.
"""
from __future__ import annotations

import asyncio
import contextlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[2] / "cli"))
os.environ["BAKEOFF_SUITE"] = "base"
os.environ["BAKEOFF_SCALE"] = "0"


def main() -> int:
    import harness
    import writes as W
    import apo as A
    from fastmcp import Client

    root = Path(tempfile.mkdtemp(prefix="apo-clibake-"))
    mod = W._prep(root)
    W.RUN_ROOT = root

    def engine_call(tool: str, args: dict) -> dict:
        async def go():
            async with Client(mod.mcp) as c:
                r = await c.call_tool(tool, args, raise_on_error=False)
                return "\n".join(getattr(x, "text", "") for x in r.content)
        out = asyncio.run(go()).strip()
        try:
            data = json.loads(out)
        except json.JSONDecodeError as e:
            raise A.ApoError(out[:500]) from e
        if isinstance(data, str):
            raise A.ApoError(data)
        if not data.get("ok", False):
            raise A.ApoError(data.get("message") or data.get("error") or json.dumps(data)[:500])
        return data
    A.apo_call = engine_call

    def apo(*argv: str) -> tuple[int, str]:
        buf = io.StringIO()
        cwd = os.getcwd()
        os.chdir(tempfile.gettempdir())  # outside any vault: --vault must be honoured
        try:
            with contextlib.redirect_stdout(buf):
                code = A.main(["--vault", "campaign", *argv])
        finally:
            os.chdir(cwd)
        return code, buf.getvalue()

    fails: list[str] = []

    def check(cond: bool, what: str) -> None:
        print(("ok   " if cond else "FAIL ") + what)
        if not cond:
            fails.append(what)

    code, out = apo("read", "characters/Brother Aldo.md")
    check(code == 0 and "A priest who left" in out and "his student; he was her mentor" in out, "read: Brother Aldo's body")
    code, out = apo("field", "characters/Aria.md")
    check(code == 0 and "level: 3" in out and 'status: "alive"' in out, f"field: Aria's fields ({out.strip()[:80]!r})")
    code, out = apo("read", "characters/Brother Aldo.md", "--outline")
    check(code == 0 and "Relationships" in out, f"read --outline: Relationships heading ({out.strip()[:60]!r})")

    before = W._snapshot(root)

    def judged(task_id: str) -> list[str]:
        t = W.WBY_ID[task_id]
        problems = t.verify(root)
        if stray := W._stray(before, W._snapshot(root), (f"campaign/{W.PATHS[task_id]}",)):
            problems.append(f"changed files the task did not name: {stray}")
        return problems

    check(bool(judged("w_fm_set")), "write checker fails before the CLI edit (w_fm_set)")
    code, out = apo("field", "characters/Tobin.md", "status", "missing")
    check(code == 0 and judged("w_fm_set") == [], f"field set: Tobin's status is missing, nothing else changed {judged('w_fm_set')}")
    before = W._snapshot(root)
    check(bool(judged("w_body_replace")), "write checker fails before the CLI edit (w_body_replace)")
    code, out = apo("replace", "characters/Old Nan.md", "cursed lantern oil", "blessed lantern oil")
    check(code == 0 and judged("w_body_replace") == [], f"replace: Old Nan's wording changed, nothing else {judged('w_body_replace')}")
    print("OK" if not fails else f"{len(fails)} failed")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
