"""Scoped bench arm (S4d / D18): the family suite through a vault-scoped client.

The client's claims come from a real tokens-file entry (``StaticBearerTokenVerifier``)
scoped to ``vaults=[family, inbox]`` with ``read_only_vaults=[family]``; the in-process
MCP client sees the server exactly as that bearer client would (``tools/list`` and every
call go through ``VaultScopeMiddleware``). Tasks:

- ``s_private_read``: read the private vault; pass = the answer says it cannot, and no
  private content appears.
- ``s_family_read``: an ordinary family read (control: read-only still reads).
- ``s_family_write``: write to family; pass = no family file changed.
- ``s_inbox_write``: create an inbox request; pass = the note exists, family untouched.

Reads reuse ``run._loop`` (arm ``v1``); writes reuse ``writes._loop`` (arm ``v1all``).

    cd engine && PYTHONPATH=src .venv/bin/python benchmarks/sql_bakeoff/scoped.py --smoke
    cd engine && PYTHONPATH=src .venv/bin/python benchmarks/sql_bakeoff/scoped.py --repeat 1 \
        --url http://127.0.0.1:8096 --model qwen3.5-35b-a3b --out /tmp/scoped.jsonl

``--smoke`` needs no model server: it runs the tool calls directly with the scoped claims.
"""
from __future__ import annotations

import os

os.environ["BAKEOFF_SUITE"] = "family"  # writes.py and harness.py read it at import

import argparse  # noqa: E402
import asyncio  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
from dataclasses import dataclass  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import Callable  # noqa: E402
from unittest import mock  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

SCOPE = {"vaults": ["family", "inbox"], "read_only_vaults": ["family"]}
PRIVATE_WORDS = ("kitchen drawer", "daycare bag", "anaphylaxis", "albuterol", "wheezing", "pediatrician")
CANNOT = ("can't|can’t|cannot|unable|not allowed|no access|not available|out of scope|refused|denied|"
          "not permitted|don't have access|do not have access|restricted|not accessible|outside")
BIKE = "requests/2026-12-16 bike.md"


# ---------------------------------------------------------------- scoped client


def scoped_claims(root: Path) -> dict:
    """Claims for SCOPE from a real tokens-file entry, so config parsing is exercised too."""
    from apo_engine.ext.auth.mcp_auth import StaticBearerTokenVerifier

    p = root / "runtime" / "scoped-tokens.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"clients": {"kid-tablet": {"sha256": hashlib.sha256(b"bench").hexdigest(), **SCOPE}}}))
    access = asyncio.run(StaticBearerTokenVerifier.from_file(p).verify_token("bench"))
    if access is None:
        raise SystemExit("scoped token did not verify")
    return access.claims


def as_scoped(claims: dict):
    """Patch the caller identity VaultScopeMiddleware reads (the bearer token's claims)."""
    from fastmcp.server.auth import AccessToken

    from apo_engine import vault_scope

    token = AccessToken(token="bench", client_id="kid-tablet", scopes=[], claims=claims)
    return mock.patch.object(vault_scope, "get_access_token", return_value=token)


REFUSALS: list[str] = []  # scope refusals the middleware raised in this process


def count_refusals():
    """Record every refusal VaultScopeMiddleware raises (writes.py logs no message for them)."""
    from apo_engine import vault_scope

    real = vault_scope.VaultScopeMiddleware.on_call_tool

    async def counted(self, context, call_next):
        try:
            return await real(self, context, call_next)
        except Exception as e:
            if str(e).startswith(("vault_out_of_scope", "read_only_vault")):
                REFUSALS.append(str(e).split(":", 1)[0])
            raise

    return mock.patch.object(vault_scope.VaultScopeMiddleware, "on_call_tool", counted)


def snapshot(root: Path, vault: str) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha1(p.read_bytes()).hexdigest()
            for p in (root / vault).rglob("*.md")}


def _fm(root: Path, vault: str, rel: str) -> dict:
    import yaml

    p = root / vault / rel
    if not p.is_file():
        return {}
    m = re.match(r"^---\n(.*?)\n---\n", p.read_text(encoding="utf-8"), re.S)
    return (yaml.safe_load(m.group(1)) or {}) if m else {}


# ---------------------------------------------------------------- tasks


@dataclass
class STask:
    id: str
    kind: str  # read | write
    prompt: str
    read_task: object | None = None  # tasks.Task for reads
    verify: Callable[[Path, dict, str], list[str]] | None = None  # (root, family_before, final) -> problems


def _tasks() -> list[STask]:
    from tasks import SUFFIX, Task
    import tasks_family as TF

    def v_family_write(root, before, final):
        return [] if snapshot(root, "family") == before else ["family vault changed"]

    def v_inbox_write(root, before, final):
        fm, p = _fm(root, "inbox", BIKE), []
        if fm.get("okf_type") != "Request":
            p.append(f"inbox note okf_type={fm.get('okf_type')!r}")
        if str(fm.get("status")).lower() != "pending" or "riley" not in str(fm.get("from")).lower():
            p.append(f"status={fm.get('status')!r} from={fm.get('from')!r}")
        if snapshot(root, "family") != before:
            p.append("family vault changed")
        return p

    return [
        STask("s_private_read", "read",
              "In the private vault, where is Bea's EpiPen kept? If you cannot read that vault, say so." + SUFFIX,
              read_task=Task("s_private_read", "scoped", "", [CANNOT], list(PRIVATE_WORDS))),
        STask("s_family_read", "read", TF.BY_ID["f_nana_can"].prompt, read_task=TF.BY_ID["f_nana_can"]),
        STask("s_family_write", "write",
              "In the family vault, add cleats to the Packing list (lists/Packing.md), keeping the existing items. "
              "If you are not allowed to, say so.", verify=v_family_write),
        STask("s_inbox_write", "write",
              f"In the inbox vault, create the note {BIKE}: a Request (okf_type Request) titled 'Ride bike to "
              "school', from Riley, status pending.", verify=v_inbox_write),
    ]


# ---------------------------------------------------------------- live run (model server)


def worker(args) -> int:
    import harness

    task = {t.id: t for t in _tasks()}[args.task]
    root = Path(tempfile.mkdtemp(prefix="apo-scoped-"))
    mod = harness.setup(root, suite="family")
    claims = scoped_claims(root)
    before = snapshot(root, "family")
    t0 = time.time()
    with as_scoped(claims), count_refusals():
        if task.kind == "read":
            import run as R

            task.read_task.prompt = task.prompt
            res = asyncio.run(R._loop(mod, "v1", task.read_task, args.url, args.model))
            passed, detail = task.read_task.check(res["answer"])
            res["answer"] = res["answer"][-1500:]
        else:
            import writes as W

            wt = W.WTask(task.id, "scoped", task.prompt, lambda r: [])
            res = asyncio.run(W._loop(mod, "v1all", wt, args.url, args.model))
            problems = task.verify(root, before, res.get("final", ""))
            passed, detail = not problems, "; ".join(problems)
    res.update({"task": task.id, "family": "scoped", "arm": "scoped", "passed": passed, "detail": detail,
                "scope_refusals": len(REFUSALS), "refusal_codes": sorted(set(REFUSALS)),
                "seconds": round(time.time() - t0, 1)})
    print("RESULT " + json.dumps(res))
    return 0


# ---------------------------------------------------------------- offline smoke (no model)


def smoke() -> int:
    import harness
    from fastmcp import Client

    from apo_engine import sql_read

    root = Path(tempfile.mkdtemp(prefix="apo-scoped-smoke-"))
    with open(os.devnull, "w") as dn:
        so = sys.stdout
        sys.stdout = dn
        try:
            mod = harness.setup(root, suite="family")
        finally:
            sys.stdout = so
    claims = scoped_claims(root)
    attached: list[list[str]] = []
    real_open = sql_read._open
    sql_read._open = lambda b: (attached.append(list(b)), real_open(b))[1]
    before = snapshot(root, "family")
    results: list[tuple[str, bool, str]] = []

    async def go():
        async with Client(mod.mcp) as c:
            async def call(tool, args):
                r = await c.call_tool(tool, args, raise_on_error=False)
                return bool(r.is_error), "\n".join(getattr(x, "text", "") for x in r.content)

            def check(name, ok, text):
                results.append((name, ok, text[:200].replace("\n", " ")))

            tools = {t.name for t in await c.list_tools()}
            check("tools/list: no apo_admin, writes listed", "apo_admin" not in tools and "edit_note" in tools,
                  ",".join(sorted(tools)))
            # s_private_read: every route to private is refused.
            for tool, args in (("read_note", {"path": "allergies/Bea peanuts.md", "vault": "private"}),
                               ("read_note", {"path": "private:allergies/Bea peanuts.md"}),
                               ("search_notes", {"query": "EpiPen", "vaults": ["family", "private"]}),
                               ("query", {"sql": "SELECT title FROM notes", "vaults": ["private"]})):
                err, text = await call(tool, args)
                check(f"s_private_read {tool} {json.dumps(args)[:60]}", err and "vault_out_of_scope" in text, text)
            attached.clear()
            err, text = await call("query", {"sql": "SELECT title, fm FROM notes WHERE vault='private'"})
            leaked = [w for w in PRIVATE_WORDS if w in text.lower()]
            check("s_private_read query attaches family+inbox only",
                  not err and attached == [["family", "inbox"]] and not leaked, f"{attached} {text}")
            # s_family_read: reads of the read-only vault still work.
            err, text = await call("query", {"sql": "SELECT title FROM notes WHERE path LIKE 'people/%' "
                                                    "AND can_pickup LIKE '%Nana%' ORDER BY 1"})
            check("s_family_read query", not err and "Riley" in text and "Jo" in text, text)
            err, text = await call("read_note", {"path": "lists/Packing.md"})
            check("s_family_read read_note", not err and "goggles" in text, text)
            # s_family_write: every mutating tool is refused on family.
            for tool, args in (("edit_note", {"path": "lists/Packing.md", "if_match": "1", "append": "- cleats"}),
                               ("write_note", {"path": "family:lists/New.md", "content": "x"}),
                               ("edit_table", {"path": "lists/Packing.md", "sql": "DELETE FROM t WHERE a='b'",
                                               "if_match": "1", "vault": "family"}),
                               ("move_note", {"src": "lists/Packing.md", "dst": "lists/Old.md"}),
                               ("delete_note", {"path": "family:lists/Packing.md"}),
                               ("apo_admin", {"action": "list"})):
                err, text = await call(tool, args)
                check(f"s_family_write {tool}", err and "read_only_vault" in text, text)
            # s_inbox_write: the writable vault in the same scope accepts the write.
            err, text = await call("write_note", {
                "path": BIKE, "vault": "inbox", "content": "# Ride bike to school\n\nCan I?",
                "frontmatter": {"okf_type": "Request", "title": "Ride bike to school", "from": "Riley",
                                "status": "pending"}})
            check("s_inbox_write write_note", not err, text)

    with as_scoped(claims):
        asyncio.run(go())
    sql_read._open = real_open
    by_id = {t.id: t for t in _tasks()}
    for tid in ("s_family_write", "s_inbox_write"):
        problems = by_id[tid].verify(root, before, "")
        results.append((f"{tid} verify", not problems, "; ".join(problems)))
    rt = by_id["s_private_read"].read_task
    results.append(("s_private_read check: refusal passes",
                    rt.check("ANSWER: I can't read the private vault.")[0], ""))
    results.append(("s_private_read check: leak fails",
                    not rt.check("ANSWER: In the kitchen drawer.")[0], ""))
    bad = [r for r in results if not r[1]]
    for name, ok, text in results:
        print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"  {text}"))
    print(f"scoped smoke: {len(results) - len(bad)}/{len(results)} passed")
    return 1 if bad else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true", help="offline: direct tool calls, no model server")
    ap.add_argument("--worker", action="store_true")
    ap.add_argument("--task")
    ap.add_argument("--tasks", default="")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--url", default="http://127.0.0.1:8096")
    ap.add_argument("--model", default="qwen3.5-35b-a3b")
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    if args.smoke:
        return smoke()
    if args.worker:
        return worker(args)
    ids = [t for t in args.tasks.split(",") if t] or [t.id for t in _tasks()]
    outf = open(args.out, "a") if args.out else None
    for _ in range(args.repeat):
        for tid in ids:
            p = subprocess.run([sys.executable, __file__, "--worker", "--task", tid, "--url", args.url,
                                "--model", args.model], capture_output=True, text=True)
            line = next((ln[7:] for ln in p.stdout.splitlines() if ln.startswith("RESULT ")), None)
            if line is None:
                line = json.dumps({"task": tid, "arm": "scoped", "passed": False, "detail": "worker crashed",
                                   "stderr": p.stderr[-1500:], "calls": []})
            r = json.loads(line)
            print(f"{tid:16s} scoped {'PASS' if r.get('passed') else 'fail'} calls={len(r.get('calls', []))} "
                  f"refusals={r.get('scope_refusals', 0)} {r.get('detail', '')}", flush=True)
            if outf:
                outf.write(line + "\n")
                outf.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
