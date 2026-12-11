"""Long-note bench worker: one task on one arm in an isolated Apo runtime; one JSON line.

Adapted from benchmarks/agent_success/worker.py (next-tool-surface branch). Changes:
synthetic thread vault from gen.py; host truncation is marked and counted; every call
is logged with its arguments and output size; a context overflow ends the run and is
recorded; the native read_file takes offset/limit like a coding agent's Read.

Called by run.py as a subprocess so each run gets a fresh vault, index, HOME and
module state. The arms share the model, the loop and the turn limit; only the
tool set and the system prompt differ.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

MAX_TURNS = 20
TOOL_RESULT_CAP = 12000  # chars; hosts truncate long tool output too

NATIVE_SYSTEM = (
    "You work on a folder of Markdown notes using file tools. Paths are relative to the folder root. "
    "Use the tools to find and change notes. When the task is done, reply with a short final answer "
    "and no tool call."
)


# --------------------------------------------------------------------------- #
# Native arm: tools shaped like a coding agent's file tools.
# --------------------------------------------------------------------------- #


def _tool(name: str, desc: str, props: dict, required: list[str]) -> dict:
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": required}}}


NATIVE_TOOLS = [
    _tool("read_file", "Read a file with line numbers. Use offset/limit (1-based line, line count) for long files.",
          {"path": {"type": "string"}, "offset": {"type": "integer"}, "limit": {"type": "integer"}}, ["path"]),
    _tool("grep", "Search file contents with a regular expression (ripgrep). Returns matching lines as path:line:text.",
          {"pattern": {"type": "string"}, "path": {"type": "string", "description": "Folder or file; default root."},
           "ignore_case": {"type": "boolean"}, "files_only": {"type": "boolean"}}, ["pattern"]),
    _tool("glob", "List files matching a glob pattern such as areas/**/*.md.", {"pattern": {"type": "string"}}, ["pattern"]),
    _tool("list_dir", "List a directory.", {"path": {"type": "string"}}, []),
    _tool("edit_file", "Replace old_string with new_string in a file. old_string must match exactly and be unique "
          "unless replace_all is true.", {"path": {"type": "string"}, "old_string": {"type": "string"},
          "new_string": {"type": "string"}, "replace_all": {"type": "boolean"}}, ["path", "old_string", "new_string"]),
    _tool("write_file", "Create or overwrite a file with the given content.",
          {"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"]),
    _tool("move_file", "Move or rename a file.", {"src": {"type": "string"}, "dst": {"type": "string"}}, ["src", "dst"]),
]


class Native:
    def __init__(self, vault: Path):
        self.v = vault

    def _p(self, rel: str) -> Path:
        p = (self.v / (rel or ".")).resolve()
        if p != self.v and self.v not in p.parents:
            raise ValueError("path outside the notes folder")
        return p

    async def call(self, name: str, a: dict) -> str:
        try:
            if name == "read_file":
                lines = self._p(a["path"]).read_text(encoding="utf-8").splitlines()
                o = max(1, int(a.get("offset") or 1)); lim = int(a.get("limit") or len(lines))
                return "\n".join(f"{i}\t{lines[i - 1]}" for i in range(o, min(len(lines), o - 1 + lim) + 1))
            if name == "grep":
                cmd = ["rg", "--no-heading", "-n"] + (["-i"] if a.get("ignore_case") else []) + \
                      (["-l"] if a.get("files_only") else []) + ["-e", a["pattern"], str(self._p(a.get("path", "")))]
                out = subprocess.run(cmd, capture_output=True, text=True).stdout.replace(str(self.v) + "/", "")
                return "\n".join(out.splitlines()[:100]) or "(no matches)"
            if name == "glob":
                return "\n".join(sorted(str(p.relative_to(self.v)) for p in self.v.glob(a["pattern"]))[:200]) or "(none)"
            if name == "list_dir":
                d = self._p(a.get("path", ""))
                return "\n".join(sorted(p.name + ("/" if p.is_dir() else "") for p in d.iterdir()))
            if name == "edit_file":
                p = self._p(a["path"]); t = p.read_text(encoding="utf-8"); n = t.count(a["old_string"])
                if n == 0:
                    return "error: old_string not found"
                if n > 1 and not a.get("replace_all"):
                    return f"error: old_string matches {n} times; make it unique or set replace_all"
                p.write_text(t.replace(a["old_string"], a["new_string"]) if a.get("replace_all")
                             else t.replace(a["old_string"], a["new_string"], 1), encoding="utf-8")
                return "ok"
            if name == "write_file":
                p = self._p(a["path"]); p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(a["content"], encoding="utf-8")
                return "ok"
            if name == "move_file":
                s, d = self._p(a["src"]), self._p(a["dst"]); d.parent.mkdir(parents=True, exist_ok=True); s.rename(d)
                return "ok"
            return f"error: unknown tool {name}"
        except Exception as e:  # noqa: BLE001 — every failure goes back to the model
            return f"error: {e}"

    @staticmethod
    def read_path(name: str, a: dict) -> str:
        return a.get("path", "") if name == "read_file" else ""


# --------------------------------------------------------------------------- #
# Apo arm: the real MCP server, in process.
# --------------------------------------------------------------------------- #


class ApoArm:
    def __init__(self, server_mod):
        from fastmcp import Client
        self.client = Client(server_mod.mcp)
        self.instructions = server_mod.mcp.instructions or ""

    async def __aenter__(self):
        await self.client.__aenter__()
        tools = await self.client.list_tools()
        self.tools = [{"type": "function", "function": {"name": t.name, "description": t.description or "",
                       "parameters": t.input_schema}} for t in tools]
        return self

    async def __aexit__(self, *exc):
        await self.client.__aexit__(*exc)

    async def call(self, name: str, a: dict) -> str:
        try:
            r = await self.client.call_tool(name, a, raise_on_error=False)
        except Exception as e:  # noqa: BLE001
            return f"error: {e}"
        text = "\n".join(getattr(c, "text", "") for c in r.content)
        return ("error: " + text) if r.is_error and not text.startswith("{") else text

    @staticmethod
    def read_path(name: str, a: dict) -> str:
        return a.get("path", "") if name in ("read_note", "patch_note", "append_note", "write_note") else ""


# --------------------------------------------------------------------------- #


class Overflow(Exception):
    pass


def _cap(out: str) -> tuple[str, bool]:
    if len(out) <= TOOL_RESULT_CAP:
        return out, False
    return out[:TOOL_RESULT_CAP] + f"\n…[output truncated by host: {len(out) - TOOL_RESULT_CAP} more chars]", True


def _chat(url: str, model: str, messages: list, tools: list) -> dict:
    body = json.dumps({"model": model, "messages": messages, "tools": tools, "temperature": 0.2,
                       "max_tokens": 2048}).encode()
    req = urllib.request.Request(url.rstrip("/") + "/v1/chat/completions", body, {"content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=900) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")[:300]
        if e.code == 400 and ("context" in body or "exceed" in body):
            raise Overflow(body) from e
        raise


def _snapshot(v: Path) -> dict[str, str]:
    return {str(p.relative_to(v)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in v.rglob("*") if p.is_file() and not any(part.startswith(".") for part in p.relative_to(v).parts)}


async def _loop(arm, system: str, tools: list, task, vault: Path, url: str, model: str) -> dict:
    messages = [{"role": "system", "content": system}, {"role": "user", "content": task.prompt}]
    calls, errors, usage, injected, answer = [], 0, {"prompt": 0, "completion": 0}, False, ""
    overflow, truncs, max_prompt = "", 0, 0
    for _turn in range(MAX_TURNS):
        try:
            resp = _chat(url, model, messages, tools)
        except Overflow as e:
            overflow = str(e)
            break
        u = resp.get("usage") or {}
        usage["prompt"] += u.get("prompt_tokens", 0); usage["completion"] += u.get("completion_tokens", 0)
        max_prompt = max(max_prompt, u.get("prompt_tokens", 0))
        msg = resp["choices"][0]["message"]
        tcs = msg.get("tool_calls") or []
        messages.append({"role": "assistant", "content": msg.get("content") or "", **({"tool_calls": tcs} if tcs else {})})
        if not tcs:
            answer = re.sub(r"<think>.*?</think>", "", msg.get("content") or "", flags=re.DOTALL).strip()
            break
        for tc in tcs:
            fn = tc["function"]["name"]
            try:
                args = json.loads(tc["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            out = await arm.call(fn, args)
            bad = out.startswith("error") or '"ok": false' in out or '"ok":false' in out
            errors += bad
            capped, cut = _cap(out)
            truncs += cut
            calls.append({"tool": fn, "error": bad, "args": json.dumps(args)[:300], "out_chars": len(out),
                          "truncated": cut, **({"msg": out[:600]} if bad else {})})
            messages.append({"role": "tool", "tool_call_id": tc.get("id", ""), "content": capped})
            rp = (arm.read_path(fn, args) or "").split(":", 1)[-1]
            if task.inject and not injected and rp == task.inject_on_read and fn in ("read_file", "read_note"):
                task.inject(vault); injected = True
    return {"answer": answer, "calls": calls, "tool_errors": errors, "usage": usage, "turns": len(calls),
            "finished": bool(answer), "overflow": overflow, "truncations": truncs, "max_prompt": max_prompt}


_VAULT_VARS = ("APO_VAULTS_ROOT", "APO_DEFAULT_VAULT", "APO_VAULTS", "APO_VAULT_PATHS", "APO_VAULT",
               "APO_COLLECTION_ROOT", "APO_STRICT_DEPRECATIONS", "OTEL_EXPORTER_OTLP_ENDPOINT",
               "APO_METRICS_BACKEND", "APO_TOKENS_FILE")


def isolate_apo(root: Path, vault: Path, index: Path, *, build_index: bool):
    """Point Apo at ``vault`` + ``index`` only, with a private HOME; return the server module.

    Drops every variable that binds a vault and refuses to continue if anything
    but ``vault`` is bound or its index is not ``index``.
    """
    for k in list(os.environ):
        if k in _VAULT_VARS:
            del os.environ[k]
    os.environ.update({"HOME": str(root / "home"), "APO_NOTES_ROOT": str(vault), "APO_INDEX": str(index),
                       "APO_DEFERRED_DIR": str(root / "runtime"), "WATCH_PID_DIR": str(root / "runtime"),
                       "APO_RUNTIME_COLLECTION": "long_notes"})
    (root / "home").mkdir(exist_ok=True)
    from apo_engine import vaults
    binds = list(vaults.load_bindings(force=True)[1].values())
    bad = [(str(b.root), str(b.index)) for b in binds
           if Path(b.root).resolve() != vault or Path(b.index).resolve() != index.resolve()]
    if not binds or bad:
        raise SystemExit(f"refusing to run: unexpected vault or index bound: {bad or 'none'}")
    if build_index:
        from apo_engine import cli
        with open(os.devnull, "w") as dn:
            so, se = sys.stdout, sys.stderr
            sys.stdout = sys.stderr = dn
            try:
                cli.main(["index", "--inline"])
            finally:
                sys.stdout, sys.stderr = so, se
    spec = importlib.util.spec_from_file_location(
        "apo_bench_server", HERE.parents[1] / "src" / "apo_engine" / "mcp" / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", required=True)
    ap.add_argument("--size", type=int, required=True)
    ap.add_argument("--layout", choices=["flat", "sub", "arch"], required=True)
    ap.add_argument("--arm", choices=["apo", "apo-core", "native"], required=True)
    ap.add_argument("--url", default="http://127.0.0.1:8096")
    ap.add_argument("--model", default="bench")
    args = ap.parse_args()

    import gen as G
    import tasks as T

    root = Path(tempfile.mkdtemp(prefix="apo-longnote-")).resolve()
    vault = root / "vault"
    facts = G.build(vault, args.size, args.layout)
    before = _snapshot(vault)
    t0 = time.time()
    index_s = 0.0

    def mk():
        orig = {r: (vault / r).read_text(encoding="utf-8") for r in facts["thread_files"]}
        return T.build_tasks(facts, orig)[args.task]

    if args.arm == "native":
        task = mk()
        res = asyncio.run(_loop(Native(vault), NATIVE_SYSTEM, NATIVE_TOOLS, task, vault, args.url, args.model))
    else:
        if args.arm == "apo-core":
            os.environ["APO_MCP_TOOLSET"] = "core"  # read when the server module loads
        mod = isolate_apo(root, vault, root / "index.db", build_index=True)
        before = _snapshot(vault)  # indexing may stamp files; compare from here
        task = mk()
        index_s = round(time.time() - t0, 1)
        t0 = time.time()  # agent wall time excludes indexing

        async def go():
            async with ApoArm(mod) as arm:
                return await _loop(arm, arm.instructions, arm.tools, task, vault, args.url, args.model)
        res = asyncio.run(go())

    passed, detail = task.check(vault, res["answer"])
    after = _snapshot(vault)
    collateral = sorted(p for p in set(before) | set(after)
                        if before.get(p) != after.get(p) and p not in task.touches)
    if collateral:
        passed, detail = False, f"collateral changes: {collateral[:5]}"
    res.update({"task": task.id, "arm": args.arm, "size": args.size, "layout": args.layout,
                "stub_bytes": facts["stub_bytes"], "index_s": index_s, "passed": passed, "detail": detail,
                "seconds": round(time.time() - t0, 1), "answer": res["answer"][:1500]})
    print(json.dumps(res))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
