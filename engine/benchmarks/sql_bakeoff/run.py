"""SQL read bake-off: same model, same loop; arms differ only in read tools.

- ``tools``: read_note, search_notes, filter_notes, graph_neighbors, history, vault
  (vault without the query/schema actions) — Apo's current read surface.
- ``sql``: vault limited to query/schema, plus read_note and search_notes.

    cd engine && PYTHONPATH=src .venv/bin/python benchmarks/sql_bakeoff/run.py --repeat 1 --out /tmp/r.jsonl
    cd engine && PYTHONPATH=src .venv/bin/python benchmarks/sql_bakeoff/run.py --tool-sizes

Each run is a subprocess with a temp HOME, two temp vaults and their indexes.
"""
from __future__ import annotations

import argparse
import asyncio
import copy
import json
import os
import re
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

MAX_TURNS = 16
NUDGE = os.environ.get("BAKEOFF_NUDGE", "1") != "0"  # final turn: no tools, "answer now"
TOOL_RESULT_CAP = 12000
ARM_TOOLS = {
    "tools": {"read_note", "search_notes", "filter_notes", "graph_neighbors", "history", "vault"},  # 0.x; tools removed in 1.0
    "sql": {"read_note", "search_notes", "vault"},
    "v1": {"read_note", "search_notes", "query"},  # the shipped 1.0 read surface, descriptions as registered
}
SQL_ACTIONS = {"query", "schema"}
_SQL_WORDS = {"FROM", "TO", "ORDER", "GROUP", "WHERE", "SELECT", "INDEX", "KEY", "TABLE", "LIMIT", "DEFAULT"}
SYSTEM_SUFFIX = {
    "tools": "",
    "sql": ("\n\nReads: vault(request={action: schema}) lists the SQL views; "
            "vault(request={action: query, sql: 'SELECT …'}) runs one read-only SELECT across vaults. "
            "Use read_note for full note text and search_notes for meaning-based search."),
    "v1": "",
}


def _filter_vault_schema(schema: dict, arm: str) -> dict:
    s = copy.deepcopy(schema)
    defs = s.get("$defs") or s.get("definitions") or {}

    def act(ref_or_obj):
        o = ref_or_obj
        if "$ref" in o:
            o = defs.get(o["$ref"].split("/")[-1], {})
        a = (o.get("properties") or {}).get("action") or {}
        return a.get("const") or (a.get("enum") or [None])[0]

    def walk(node):
        if isinstance(node, dict):
            for key in ("oneOf", "anyOf"):
                if key in node and all(act(x) for x in node[key]):
                    keep = [x for x in node[key] if (act(x) in SQL_ACTIONS) == (arm == "sql")]
                    node[key] = keep
                    if "discriminator" in node and "mapping" in node["discriminator"]:
                        node["discriminator"]["mapping"] = {
                            k: v for k, v in node["discriminator"]["mapping"].items() if (k in SQL_ACTIONS) == (arm == "sql")}
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(s)
    for k in list(defs):
        if k.startswith("Vault") and k.endswith("Request"):
            name = re.sub(r"(?<!^)([A-Z])", r"_\1", k[5:-7]).lower()
            if (name in SQL_ACTIONS) != (arm == "sql"):
                del defs[k]
    return s


async def arm_tools(mod, arm: str) -> tuple[list[dict], str]:
    from fastmcp import Client
    async with Client(mod.mcp) as c:
        tools = await c.list_tools()
    out = []
    for t in tools:
        if t.name not in ARM_TOOLS[arm]:
            continue
        params = t.input_schema
        desc = t.description or ""
        if t.name == "vault":
            params = _filter_vault_schema(params, arm)
            if arm == "sql":
                from apo_engine import sql_read
                sch = sql_read.schema()
                fmc = sch.get("frontmatter_columns") or []
                desc = ("Read-only SQLite (query | schema). Views: "
                        + "; ".join(f"{v}({', '.join(c for c in cols if c not in ('q', '<key>'))}"
                                    + (", " + ", ".join(f'"{c}"' if c.upper() in _SQL_WORDS else c for c in fmc) if v == "notes" and fmc else "") + ")"
                                    for v, cols in sql_read.VIEWS.items())
                        + ". Frontmatter keys are notes columns ([[links]] unwrapped, case-insensitive); list items"
                          " are props rows; fm is the raw JSON. fts needs WHERE q='term'. Prefer one SQL query over"
                          " search_notes for lists, counts, links, history. Examples: " + sql_read.EXAMPLES)
                desc = _sql_desc_variant(desc, sql_read, fmc)
        if t.name == "query" or (t.name == "vault" and arm == "sql"):
            desc = query_desc_variant(desc)
        out.append({"type": "function", "function": {"name": t.name, "description": desc, "parameters": params}})
    return out, (mod.mcp.instructions or "") + SYSTEM_SUFFIX[arm]


SQL_DESC = os.environ.get("BAKEOFF_SQL_DESC", "full")
THINKING = os.environ.get("BAKEOFF_THINKING", "0") == "1"  # reasoning models: 1 lets the model think (more tokens)
EFFORT = os.environ.get("BAKEOFF_REASONING_EFFORT", "")  # sent as reasoning_effort when set (low|medium|high|xhigh)

# A/B variants of the live `query` description (P1.2, P1.3; stop: 2026-12-16 stop rule). Join with "+": "noverify+viewhints" == "both".
NOVERIFY = "Rows are current unless a warning names a path; do not re-read notes to confirm a query."
VIEWHINTS = ("within example: SELECT name FROM within WHERE ancestor_name='<place>'. "
             "edges example: SELECT from_name, to_name FROM edges WHERE from_name='<place>'.")
# STOP is in the live description since 2026-12-16; the variant stays so the A/B tags replay on older builds.
STOP = ("Answer once each claim is backed by a returned row; "
        "if two different lookups return nothing, say it is not recorded.")
VIEW_RENAMES = {"within": "contained_in", "edges": "routes"}  # viewnames: the model sees the new names


def variant_set(variant: str | None = None) -> set[str]:
    out: set[str] = set()
    for v in re.split(r"[+,]", variant or SQL_DESC):
        out |= {"noverify", "viewhints"} if v == "both" else {v}
    return out


def query_desc_variant(desc: str, variant: str | None = None) -> str:
    """Apply noverify / viewhints / viewnames to a `query` description (other variant names change nothing)."""
    vs = variant_set(variant)
    if "noverify" in vs:
        desc += " " + NOVERIFY
    if "viewhints" in vs:
        desc += " " + VIEWHINTS
    if "stop" in vs:
        desc += " " + STOP
    if "viewnames" in vs:
        for old, new in VIEW_RENAMES.items():
            desc = re.sub(rf"\b{old}\b", new, desc)
    return desc


def unrename_sql(sql: str, variant: str | None = None) -> str:
    """viewnames: put the engine's view names back in SQL the model wrote with the renamed ones.

    Text inside '…' literals is left alone. A name the SQL also defines as a CTE is left alone too.
    """
    if "viewnames" not in variant_set(variant):
        return sql
    parts = re.split(r"('(?:[^']|'')*')", sql)
    code = "".join(p for i, p in enumerate(parts) if i % 2 == 0)
    for old, new in VIEW_RENAMES.items():
        if re.search(rf"(?i)\b{new}\s*(\([^)]*\))?\s+AS\s*\(", code):
            continue
        parts = [p if i % 2 else re.sub(rf"\b{new}\b", old, p) for i, p in enumerate(parts)]
    return "".join(parts)


def _sql_desc_variant(full: str, sql_read, fmc: list[str]) -> str:
    """Instruction ablation: full | noexamples | minimal | ddl."""
    q = lambda c: f'"{c}"' if c.upper() in _SQL_WORDS else c  # noqa: E731
    if SQL_DESC == "noexamples":
        return full.split(" Examples: ")[0]
    if SQL_DESC == "minimal":
        return ("Read-only SQLite over views " + ", ".join(sql_read.VIEWS)
                + ". Call action=schema first for columns.")
    if SQL_DESC in ("ddl", "ddl_lag"):
        ddl = []
        for v, cols in sql_read.VIEWS.items():
            names = [c for c in cols if c not in ("<key>",)]
            if v == "notes":
                names += [q(c) for c in fmc]
            ddl.append(f"CREATE VIEW {v}({', '.join(names)});")
        ex = sql_read.EXAMPLES.split("; ")
        return ("Read-only SQLite. " + " ".join(ddl)
                + " -- [[links]] unwrapped, text compares case-insensitive; fts needs WHERE q='term'. -- "
                + ("; ".join(ex[:3]) if SQL_DESC == "ddl" else
                   "If a reply has index_lag/warning, the index is behind the disk: confirm those notes with read_note."))
    return full


def _chat(url: str, model: str, messages: list, tools: list) -> dict:
    payload = {"model": model, "messages": messages, "temperature": 0.2,
               "max_tokens": 16384 if THINKING else 4096, "chat_template_kwargs": {"enable_thinking": THINKING}}
    if EFFORT:
        payload["reasoning_effort"] = EFFORT
    if tools:
        payload["tools"] = tools
    body = json.dumps(payload).encode()
    req = urllib.request.Request(url.rstrip("/") + "/v1/chat/completions", body, {"content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=900) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:  # e.g. context overflow: keep the server's reason in the record
        raise SystemExit(f"model server HTTP {e.code}: {e.read()[:500].decode(errors='replace')}") from None


async def _loop(mod, arm: str, task, url: str, model: str) -> dict:
    from fastmcp import Client
    tools, system = await arm_tools(mod, arm)
    allowed = ARM_TOOLS[arm]
    messages = [{"role": "system", "content": system}, {"role": "user", "content": task.prompt}]
    followups = list(getattr(task, "followups", []))  # multi-turn tasks: later user turns (tasks_multiturn.py)
    answers: list[str] = []
    calls, usage, answer, reply_chars = [], {"prompt": 0, "completion": 0}, "", 0
    answer_meta: dict = {}
    seen: set = set()
    dups = 0
    async with Client(mod.mcp) as client:
        for ui in range(1 + len(followups)):
            if ui:
                messages.append({"role": "user", "content": followups[ui - 1]})
                answer_meta.pop("reprompted", None)
            answer = ""
            for turn in range(MAX_TURNS):
                last = turn == MAX_TURNS - 1
                if last and NUDGE:
                    answer_meta["nudged"] = True
                    messages.append({"role": "user", "content": "Out of tool calls. Answer now from what you have,"
                                     " ending with the ANSWER: line."})
                resp = _chat(url, model, messages, [] if (last and NUDGE) else tools)
                u = resp.get("usage") or {}
                usage["prompt"] += u.get("prompt_tokens", 0)
                usage["completion"] += u.get("completion_tokens", 0)
                msg = resp["choices"][0]["message"]
                tcs = [] if (last and NUDGE) else (msg.get("tool_calls") or [])
                messages.append({"role": "assistant", "content": msg.get("content") or "", **({"tool_calls": tcs} if tcs else {})})
                if not tcs:
                    answer = re.sub(r"<think>.*?</think>", "", msg.get("content") or "", flags=re.S).strip()
                    if not answer and not answer_meta.get("reprompted"):
                        answer_meta["reprompted"] = True
                        messages.append({"role": "user", "content": "Give your final reply now, ending with the ANSWER: line."})
                        continue
                    finish = resp["choices"][0].get("finish_reason")
                    if not answer:
                        reason_len = len(msg.get("reasoning_content") or "")
                        answer_meta.update({"finish_reason": finish, "reasoning_chars": reason_len})
                    break
                for tc in tcs:
                    fn = tc["function"]["name"]
                    sig = (fn, tc["function"].get("arguments") or "")
                    dups += sig in seen  # same tool, same arguments: a loop, not progress
                    seen.add(sig)
                    try:
                        args = json.loads(tc["function"].get("arguments") or "{}")
                    except json.JSONDecodeError:
                        args = {}
                    req = args.get("request") if isinstance(args.get("request"), dict) else {}
                    model_sql = args.get("sql") if fn == "query" else None
                    if isinstance(model_sql, str):
                        args = {**args, "sql": unrename_sql(model_sql)}  # viewnames: the engine sees its own view names
                    t0 = time.perf_counter()
                    if fn not in allowed or (fn == "vault" and arm != "v1" and ((req.get("action") in SQL_ACTIONS) != (arm == "sql"))):
                        out = f"error: tool {fn}{'/' + str(req.get('action')) if fn == 'vault' else ''} is not available"
                    else:
                        try:
                            r = await client.call_tool(fn, args, raise_on_error=False)
                            out = "\n".join(getattr(c, "text", "") for c in r.content)
                            if r.is_error and not out.startswith("{"):
                                out = "error: " + out
                        except Exception as e:  # noqa: BLE001
                            out = f"error: {e}"
                    ms = (time.perf_counter() - t0) * 1000
                    bad = out.startswith("error") or '"ok": false' in out or '"ok":false' in out
                    reply_chars += len(out)
                    if fn == "query":
                        req = {"action": "query", "sql": (model_sql if isinstance(model_sql, str) else args.get("sql")) or ""}
                    calls.append({"tool": fn, "action": req.get("action"), "ms": round(ms, 1), "chars": len(out),
                                  "error": bad, **({"msg": out[:300]} if bad else {}),
                                  # every call's arguments (query: its SQL), so a run's path can be read back
                                  **({"sql": req.get("sql")[:400]} if req.get("sql")
                                     else {"args": json.dumps(args, ensure_ascii=False)[:300]})})
                    messages.append({"role": "tool", "tool_call_id": tc.get("id", ""), "content": out[:TOOL_RESULT_CAP]})
            answers.append(answer)
    return {"answer": answer, "calls": calls, "usage": usage, "reply_chars": reply_chars, "empty": answer_meta,
            "dup_calls": dups, **({"answers": [a[-600:] for a in answers]} if followups else {})}


def run_meta(args) -> dict:
    """Fields every result row carries so summaries can split by model, suite, description variant and scale."""
    return {"model": args.model, "suite": os.environ.get("BAKEOFF_SUITE") or "base",
            "desc_variant": SQL_DESC, "scale": int(os.environ.get("BAKEOFF_SCALE") or 0), "thinking": THINKING, "effort": EFFORT or "server"}


def worker(args) -> int:
    import harness
    import importlib
    T = importlib.import_module({"hard": "tasks_hard", "family": "tasks_family", "history": "tasks_history", "multi": "tasks_multiturn"}.get(os.environ.get("BAKEOFF_SUITE", ""), "tasks"))
    task = T.BY_ID[args.task]
    root = Path(tempfile.mkdtemp(prefix="apo-sqlbake-"))
    mod = harness.setup(root)
    t0 = time.time()
    res = asyncio.run(_loop(mod, args.arm, task, args.url, args.model))
    passed, detail = task.check(res["answer"])
    res.update({"task": task.id, "family": task.family, "arm": args.arm, "passed": passed, "detail": detail,
                "seconds": round(time.time() - t0, 1), "answer": res["answer"][-1500:], **run_meta(args)})
    if res.get("answers"):
        res["first_passed"] = task.check_first(res["answers"][0])
    print("RESULT " + json.dumps(res))
    return 0


def tool_sizes() -> None:
    import harness
    root = Path(tempfile.mkdtemp(prefix="apo-sqlbake-"))
    with open(os.devnull, "w") as dn:
        so = sys.stdout
        sys.stdout = dn
        try:
            mod = harness.setup(root)
        finally:
            sys.stdout = so
    out = {}
    for arm in ARM_TOOLS:
        tools, system = asyncio.run(arm_tools(mod, arm))
        per = {t["function"]["name"]: {"desc_chars": len(t["function"]["description"]),
                                       "schema_chars": len(json.dumps(t["function"]["parameters"], separators=(",", ":")))}
               for t in tools}
        out[arm] = {"tools": per,
                    "total_desc_chars": sum(v["desc_chars"] for v in per.values()),
                    "total_schema_chars": sum(v["schema_chars"] for v in per.values()),
                    "total_json_chars": len(json.dumps(tools, separators=(",", ":"))),
                    "system_chars": len(system)}
    print(json.dumps(out, indent=1))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--worker", action="store_true")
    ap.add_argument("--tool-sizes", action="store_true")
    ap.add_argument("--task")
    ap.add_argument("--arm")
    ap.add_argument("--arms", default="tools,sql")
    ap.add_argument("--tasks", default="")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--url", default="http://127.0.0.1:8096")
    ap.add_argument("--model", default="qwen3.5-35b-a3b")
    ap.add_argument("--out", default="")
    ap.add_argument("--jobs", type=int, default=1, help="parallel workers (one per model-server slot)")
    ap.add_argument("--resume", action="store_true", help="keep finished rows in --out, retry crashes, run what is missing")
    args = ap.parse_args()
    if args.tool_sizes:
        tool_sizes()
        return 0
    if args.worker:
        return worker(args)
    import importlib
    T = importlib.import_module({"hard": "tasks_hard", "family": "tasks_family", "history": "tasks_history", "multi": "tasks_multiturn"}.get(os.environ.get("BAKEOFF_SUITE", ""), "tasks"))
    ids = [t for t in args.tasks.split(",") if t] or [t.id for t in T.TASKS]
    import jobs as J
    jobs = J.plan(args.out, ids, args.arms.split(","), args.repeat, args.resume)
    outf = open(args.out, "a") if args.out else None
    lock = threading.Lock()

    def one(job):
        tid, arm = job
        p = subprocess.run([sys.executable, __file__, "--worker", "--task", tid, "--arm", arm,
                            "--url", args.url, "--model", args.model], capture_output=True, text=True)
        line = next((ln[7:] for ln in p.stdout.splitlines() if ln.startswith("RESULT ")), None)
        if line is None:
            line = json.dumps(J.no_result_row(tid, arm, p.stderr, run_meta(args)))
        r = json.loads(line)
        with lock:
            print(f"{tid:28s} {arm:6s} {'PASS' if r.get('passed') else 'fail'} "
                  f"calls={len(r.get('calls', []))} {r.get('detail', '')}", flush=True)
            if outf:
                outf.write(line + "\n")
                outf.flush()

    # --jobs N: N workers at once (each has its own temp vault); match the model server's slots.
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        list(pool.map(one, jobs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
