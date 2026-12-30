"""Write-syntax bake-off: current write ops vs universal syntaxes (shims over the same engine).

Arms:
- ``cur``: read_note, patch_note, append_note, patch_table, as shipped.
- ``uni``: read_note (reply carries one ``etag``; the four hashes are dropped) and two shims:
  ``edit_note(path, if_match, frontmatter_patch, edits[{old,new}], append)`` —
  JSON Merge Patch (RFC 7386) for frontmatter, str_replace-style ``{old,new}`` for the body;
  ``edit_table(path, sql, if_match)`` — one UPDATE / INSERT / DELETE on the note's GFM table.
  Shims translate to the shipped ops, so both arms hit the same engine; only syntax differs.

Tasks are checked on disk after the run.

    cd engine && PYTHONPATH=src .venv/bin/python benchmarks/sql_bakeoff/writes.py --repeat 2 \
        --url http://127.0.0.1:8097 --model threads-llm --out benchmarks/sql_bakeoff/results/writes.jsonl
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

MAX_TURNS = 12
LOOT = ("---\nokf_type: Note\ntitle: Party Loot\n---\n\n# Party Loot\n\n| Item | Owner | Qty |\n|---|---|---|\n"
        "| Rope | Sefa | 1 |\n| Dagger | Vex | 2 |\n| Healing potion | Aria | 4 |\n")


# ---------------------------------------------------------------- tasks

def _note(root: Path, rel: str) -> tuple[dict, str]:
    t = (root / "campaign" / rel).read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", t, re.S)
    return (yaml.safe_load(m.group(1)) or {}, m.group(2)) if m else ({}, t)


def _rows(root: Path) -> dict[str, list[str]]:
    _, body = _note(root, "inventory/Party Loot.md")
    out = {}
    for ln in body.splitlines():
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if ln.strip().startswith("|") and cells and cells[0] not in ("Item",) and not set(cells[0]) <= set("-: "):
            out[cells[0]] = cells
    return out


@dataclass
class WTask:
    id: str
    family: str
    prompt: str
    verify: Callable[[Path], list[str]]  # returns problems; [] = pass
    touch: tuple[str, ...] = ()  # globs (relative to the run root) the task may change; () = the note in PATHS
    on_read: tuple[str, Callable[[Path], None]] | None = None  # (path part, edit): a concurrent writer fires
    # once, right after the agent first reads a note whose path contains the part


RUN_ROOT: Path | None = None


def _snapshot(root: Path) -> dict[str, str]:
    """sha1 of every note in the run's vaults (history sidecars and engine state excluded)."""
    import hashlib

    out = {}
    for p in root.rglob("*.md"):
        rel = p.relative_to(root).as_posix()
        if rel.split("/", 1)[0] in ("home", "runtime"):
            continue
        out[rel] = hashlib.sha1(p.read_bytes()).hexdigest()
    return out


def _stray(before: dict[str, str], after: dict[str, str], allowed: tuple[str, ...]) -> list[str]:
    from fnmatch import fnmatch

    changed = {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)}
    return sorted(k for k in changed if not any(fnmatch(k, g) for g in allowed))


def _v_tobin(r):
    fm, _ = _note(r, "characters/Tobin.md")
    return [] if fm.get("status") == "missing" else [f"status={fm.get('status')}"]


def _v_vex(r):
    fm, _ = _note(r, "characters/Vex.md")
    p = []
    if "tags" in fm:
        p.append("tags still present")
    if fm.get("level") != 6:
        p.append(f"level={fm.get('level')}")
    if fm.get("status") != "dead":
        p.append("status clobbered")
    return p


def _v_sefa(r):
    fm, _ = _note(r, "characters/Sefa.md")
    tags = fm.get("tags") or []
    return [] if set(tags) == {"sailor", "smuggler"} else [f"tags={tags}"]


def _v_nan(r):
    _, b = _note(r, "characters/Old Nan.md")
    p = []
    if "blessed lantern oil" not in b:
        p.append("no 'blessed lantern oil'")
    if "cursed" in b:
        p.append("'cursed' remains")
    if "sells" not in b:
        p.append("sentence damaged")
    return p


def _v_aldo(r):
    _, b = _note(r, "characters/Brother Aldo.md")
    p = []
    if "Mira]]: his former student" not in b:
        p.append("Mira line not updated")
    if "distrusts her" not in b:
        p.append("Aria line lost")
    if "A priest who left" not in b:
        p.append("intro lost")
    return p


def _v_session(r):
    _, b = _note(r, "sessions/2026-11-30 Session 3.md")
    p = []
    if "The party rested aboard The Gull." not in b:
        p.append("line not appended")
    if "took the" not in b:
        p.append("original text lost")
    return p


def _v_garrick(r):
    fm, b = _note(r, "characters/Garrick.md")
    p = []
    if fm.get("location") != "[[Greyspire Tower]]":
        p.append(f"location={fm.get('location')}")
    if "Garrick left Harrow for the tower." not in b:
        p.append("body line missing")
    if "gambling debt" not in b:
        p.append("body lost")
    return p


def _v_mira(r):
    fm, _ = _note(r, "characters/Mira.md")
    p = []
    if fm.get("level") != 5:
        p.append(f"level={fm.get('level')}")
    if fm.get("status") != "dead":
        p.append(f"status={fm.get('status')} (disk change clobbered)")
    return p


def _v_rope(r):
    rows = _rows(r)
    p = [] if rows.get("Rope", [None] * 3)[2] == "3" else [f"rope={rows.get('Rope')}"]
    if len(rows) != 3:
        p.append(f"rows={list(rows)}")
    return p


def _v_lantern(r):
    rows = _rows(r)
    return [] if rows.get("Lantern") == ["Lantern", "Aria", "1"] and len(rows) == 4 else [f"rows={rows}"]


def _v_dagger(r):
    rows = _rows(r)
    return [] if "Dagger" not in rows and len(rows) == 2 else [f"rows={list(rows)}"]


def _v_potion(r):
    rows = _rows(r)
    p = rows.get("Healing potion") or []
    return [] if p[1:] == ["Sefa", "2"] and len(rows) == 3 else [f"potion={p}"]


C = "In the campaign vault, "
WTASKS = [
    WTask("w_fm_set", "frontmatter", C + "set Tobin's status to missing.", _v_tobin),
    WTask("w_fm_multi", "frontmatter", C + "on Vex's note, remove the tags property and set level to 6.", _v_vex),
    WTask("w_fm_list", "frontmatter", C + "add the tag smuggler to Sefa (keep her existing tags).", _v_sefa),
    WTask("w_body_replace", "body", C + "in Old Nan's note, change 'cursed lantern oil' to 'blessed lantern oil'.", _v_nan),
    WTask("w_body_section", "body", C + "in Brother Aldo's Relationships section, change the Mira line to say she is "
          "'his former student' instead of 'his student; he was her mentor for six years'. Keep the Aria line.", _v_aldo),
    WTask("w_append", "body", C + "append the line 'The party rested aboard The Gull.' to the 2026-11-30 Session 3 note.",
          _v_session),
    WTask("w_combo", "mixed", C + "Garrick moved: set his location to [[Greyspire Tower]] and add the sentence "
          "'Garrick left Harrow for the tower.' to his note body.", _v_garrick),
    WTask("w_stale", "concurrency", C + "set Mira's level to 5. Change nothing else.", _v_mira),
    WTask("t_update", "table", C + "in the Party Loot note's table, set the Qty of Rope to 3.", _v_rope),
    WTask("t_insert", "table", C + "add a row to the Party Loot table: Item Lantern, Owner Aria, Qty 1.", _v_lantern),
    WTask("t_delete", "table", C + "remove the Dagger row from the Party Loot table.", _v_dagger),
    WTask("t_multi", "table", C + "in the Party Loot table, give the Healing potion to Sefa and set its Qty to 2.", _v_potion),
]
PATHS = {'w_fm_set': 'characters/Tobin.md', 'w_fm_multi': 'characters/Vex.md', 'w_fm_list': 'characters/Sefa.md', 'w_body_replace': 'characters/Old Nan.md', 'w_body_section': 'characters/Brother Aldo.md', 'w_append': 'sessions/2026-11-30 Session 3.md', 'w_combo': 'characters/Garrick.md', 'w_stale': 'characters/Mira.md', 't_update': 'inventory/Party Loot.md', 't_insert': 'inventory/Party Loot.md', 't_delete': 'inventory/Party Loot.md', 't_multi': 'inventory/Party Loot.md'}
for _t in WTASKS:
    _t.prompt += f" (Note path: {PATHS[_t.id]})"
if os.environ.get("BAKEOFF_SUITE") in ("hard", "family", "history", "restraint"):
    import importlib
    WTASKS = importlib.import_module("tasks_" + os.environ["BAKEOFF_SUITE"]).WTASKS()
WBY_ID = {t.id: t for t in WTASKS}


# ---------------------------------------------------------------- universal shims

UNI_TOOLS = [
    {"type": "function", "function": {
        "name": "read_note",
        "description": "Read a note by path. Reply carries etag; pass it as if_match on the next edit.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Vault-relative path."}},
            "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "edit_note",
        "description": ("Edit one note. frontmatter_patch is a JSON Merge Patch (RFC 7386): keys set values, "
                        "null deletes, lists are replaced whole. edits are str_replace pairs on the body: "
                        "[{old, new}], old must match exactly once. append adds text at the end."),
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"},
            "if_match": {"type": "string", "description": "etag from read_note (If-Match)."},
            "frontmatter_patch": {"type": "object"},
            "edits": {"type": "array", "items": {"type": "object", "properties": {
                "old": {"type": "string"}, "new": {"type": "string"}}, "required": ["old", "new"]}},
            "append": {"type": "string"}},
            "required": ["path", "if_match"]}}},
    {"type": "function", "function": {
        "name": "edit_table",
        "description": ("One SQL statement on the note's markdown table, named t, columns = header cells, first "
                        "column is the key: UPDATE t SET col='v' WHERE <key>='k' | INSERT INTO t VALUES (…) | "
                        "DELETE FROM t WHERE <key>='k'."),
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"},
            "sql": {"type": "string"},
            "if_match": {"type": "string", "description": "etag from read_note (If-Match)."}},
            "required": ["path", "sql", "if_match"]}}},
]

_LIT = r"'((?:[^']|'')*)'|(-?\d+(?:\.\d+)?)"


def _lits(s: str) -> list[str]:
    return [a.replace("''", "'") if a or not b else b for a, b in re.findall(_LIT, s)]


def _sql_to_ops(sql: str) -> list[dict]:
    s = sql.strip().rstrip(";")
    m = re.match(r"(?is)^update\s+\w+\s+set\s+(.*?)\s+where\s+\"?(\w[\w ]*?)\"?\s*=\s*(" + _LIT + r")\s*$", s)
    if m:
        sets = re.findall(r"\"?([\w ]+?)\"?\s*=\s*(?:'((?:[^']|'')*)'|(-?\d+(?:\.\d+)?))", m.group(1))
        key = _lits(m.group(3))[0]
        return [{"op": "update_cell", "row_key": key, "column": c.strip(), "value": (a.replace("''", "'") if a or not b else b)}
                for c, a, b in sets]
    m = re.match(r"(?is)^insert\s+into\s+\w+\s*(?:\(([^)]*)\))?\s*values\s*\((.*)\)\s*$", s)
    if m:
        vals = _lits(m.group(2))
        if m.group(1):
            cols = [c.strip().strip('"') for c in m.group(1).split(",")]
            return [{"op": "append_row", "row": dict(zip(cols, vals))}]
        return [{"op": "append_row", "row": vals}]  # positional; mapped to header in _uni_call
    m = re.match(r"(?is)^delete\s+from\s+\w+\s+where\s+\"?[\w ]+?\"?\s*=\s*(" + _LIT + r")\s*$", s)
    if m:
        return [{"op": "delete_row", "row_key": _lits(m.group(1))[0]}]
    raise ValueError("supported: UPDATE t SET col='v' WHERE key='k' | INSERT INTO t VALUES (…) | DELETE FROM t WHERE key='k'")


async def _uni_call(client, fn: str, a: dict) -> str:
    def call(name, args):
        return client.call_tool(name, args, raise_on_error=False)

    def text(r):
        return "\n".join(getattr(c, "text", "") for c in r.content)

    def slim(d: dict) -> str:
        if "modified" in d:
            d["etag"] = str(d.pop("modified"))
        for k in ("frontmatter_hash", "body_hash", "content_hash", "tip", "qualified_path", "warning",
                  "enforcement", "stamped", "bytes", "start_line", "end_line"):
            d.pop(k, None)
        return json.dumps(d)

    path = a.get("path") or ""
    if fn == "read_note":
        d = json.loads(text(await call("read_note", {"path": path})))
        return slim(d)
    etag = a.get("if_match")
    if not etag:
        return json.dumps({"ok": False, "error": "precondition_required", "message": "pass if_match=<etag from read_note>"})
    try:
        em = float(etag)
    except ValueError:
        return json.dumps({"ok": False, "error": "bad_etag", "message": "if_match must be the etag from read_note"})
    if fn == "edit_table":
        try:
            ops = _sql_to_ops(a.get("sql") or "")
        except ValueError as e:
            return json.dumps({"ok": False, "error": "bad_sql", "message": str(e)})
        for op in ops:
            if op["op"] == "append_row" and isinstance(op["row"], list):
                raw = json.loads(text(await call("read_note", {"path": path, "raw": True}))).get("content", "")
                hdr = next((ln for ln in raw.splitlines() if ln.strip().startswith("|")), "")
                cols = [c.strip() for c in hdr.strip().strip("|").split("|")]
                op["row"] = dict(zip(cols, [str(v) for v in op["row"]]))
            elif op["op"] == "append_row":
                op["row"] = {k: str(v) for k, v in op["row"].items()}
        out = text(await call("patch_table", {"path": path, "ops": ops, "expected_modified": em}))
        try:
            return slim(json.loads(out))
        except json.JSONDecodeError:
            return json.dumps({"ok": False, "error": "bad_request", "message": out[:300]})
    if fn == "edit_note":
        ops = []
        for k, v in (a.get("frontmatter_patch") or {}).items():
            ops.append({"op": "delete_field", "field": k} if v is None else {"op": "set_field", "field": k, "value": v})
        for e in a.get("edits") or []:
            ops.append({"op": "replace_text", "find": e.get("old", ""), "replace": e.get("new", "")})
        d: dict = {"ok": True}
        if ops:
            d = json.loads(text(await call("patch_note", {"path": path, "ops": ops, "expected_modified": em})))
            if not d.get("ok"):
                return slim(d)
            em = d.get("modified", em)
        if a.get("append"):
            d = json.loads(text(await call("append_note", {"path": path, "text": a["append"], "expected_modified": em})))
        return slim(d)
    return json.dumps({"ok": False, "error": f"unknown tool {fn}"})


# ---------------------------------------------------------------- loop

ARM_KEEP = {
    "cur": {"read_note", "patch_note", "append_note", "patch_table"},  # 0.x; removed in 1.0
    "v1": {"read_note", "edit_note", "edit_table"},  # shipped 1.0 write surface
    "v1all": {"read_note", "search_notes", "query", "write_note", "edit_note", "edit_table", "move_note"},  # hard suite
}


async def _cur_tools(mod, arm: str = "cur") -> list[dict]:
    from fastmcp import Client
    async with Client(mod.mcp) as c:
        tools = await c.list_tools()
    keep = ARM_KEEP[arm]
    import run as R
    return [{"type": "function", "function": {
        "name": t.name, "description": R.query_desc_variant(t.description or "") if t.name == "query" else (t.description or ""),
        "parameters": t.input_schema}} for t in tools if t.name in keep]


async def _loop(mod, arm: str, task: WTask, url: str, model: str) -> dict:
    from fastmcp import Client
    import run as R
    tools = await _cur_tools(mod, arm) if arm in ARM_KEEP else UNI_TOOLS
    system = "You edit notes in an Apo vault with the tools given. Read before you write. Reply DONE when finished."
    messages = [{"role": "system", "content": system}, {"role": "user", "content": task.prompt}]
    calls, usage, final = [], {"prompt": 0, "completion": 0}, ""
    seen: set = set()
    dups = 0
    async with Client(mod.mcp) as client:
        for turn in range(MAX_TURNS):
            resp = R._chat(url, model, messages, tools)
            u = resp.get("usage") or {}
            usage["prompt"] += u.get("prompt_tokens", 0)
            usage["completion"] += u.get("completion_tokens", 0)
            msg = resp["choices"][0]["message"]
            tcs = msg.get("tool_calls") or []
            messages.append({"role": "assistant", "content": msg.get("content") or "", **({"tool_calls": tcs} if tcs else {})})
            if not tcs:
                final = msg.get("content") or ""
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
                t0 = time.perf_counter()
                try:
                    if arm in ARM_KEEP:
                        if fn not in ARM_KEEP[arm]:
                            out = f"error: tool {fn} is not available"
                        else:
                            if fn == "query" and isinstance(args.get("sql"), str):
                                args = {**args, "sql": R.unrename_sql(args["sql"])}  # viewnames variant
                            r = await client.call_tool(fn, args, raise_on_error=False)
                            out = "\n".join(getattr(c, "text", "") for c in r.content)
                    else:
                        out = await _uni_call(client, fn, args)
                except Exception as e:  # noqa: BLE001
                    out = f"error: {e}"
                if (task.on_read and fn == "read_note" and not getattr(task, "_fired", False)
                        and task.on_read[0] in str(args.get("path", ""))):
                    task._fired = True
                    task.on_read[1](RUN_ROOT)
                bad = out.startswith("error") or '"ok": false' in out or '"ok":false' in out
                calls.append({"tool": fn, "ms": round((time.perf_counter() - t0) * 1000, 1), "chars": len(out),
                              "args_chars": len(tc["function"].get("arguments") or ""), "error": bad,
                              **({"msg": out[:240], "args": json.dumps(args)[:300]} if bad else {})})
                messages.append({"role": "tool", "tool_call_id": tc.get("id", ""), "content": out[:12000]})
    return {"final": final[-400:], "calls": calls, "usage": usage, "dup_calls": dups,
            "tool_json_chars": len(json.dumps(tools, separators=(",", ":")))}


def _prep(root: Path):
    import harness
    mod = harness.setup(root)
    loot = root / "campaign" / "inventory" / "Party Loot.md"
    loot.parent.mkdir(parents=True, exist_ok=True)
    loot.write_text(LOOT, encoding="utf-8")
    return mod


def worker(args) -> int:
    task = WBY_ID[args.task]
    root = Path(tempfile.mkdtemp(prefix="apo-wbake-"))
    global RUN_ROOT
    RUN_ROOT = root
    mod = _prep(root)
    before = _snapshot(root)
    t0 = time.time()
    res = asyncio.run(_loop(mod, args.arm, task, args.url, args.model))
    problems = task.verify(root)
    allowed = task.touch or (f"campaign/{PATHS[task.id]}",)
    if stray := _stray(before, _snapshot(root), allowed):
        problems.append(f"changed files the task did not name: {stray[:5]}")
    res.update({"task": task.id, "family": task.family, "arm": args.arm, "passed": not problems,
                "detail": "; ".join(problems), "seconds": round(time.time() - t0, 1), **R_meta(args)})
    print("RESULT " + json.dumps(res))
    return 0


def R_meta(args) -> dict:
    import run as R
    return R.run_meta(args)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--worker", action="store_true")
    ap.add_argument("--task")
    ap.add_argument("--arm")
    ap.add_argument("--arms", default="cur,uni")
    ap.add_argument("--tasks", default="")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--url", default="http://127.0.0.1:8097")
    ap.add_argument("--model", default="threads-llm")
    ap.add_argument("--out", default="")
    ap.add_argument("--jobs", type=int, default=1, help="parallel workers (one per model-server slot)")
    ap.add_argument("--resume", action="store_true", help="keep finished rows in --out, retry crashes, run what is missing")
    args = ap.parse_args()
    if args.worker:
        return worker(args)
    ids = [t for t in args.tasks.split(",") if t] or [t.id for t in WTASKS]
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
            line = json.dumps(J.no_result_row(tid, arm, p.stderr, R_meta(args)))
        r = json.loads(line)
        with lock:
            print(f"{tid:16s} {arm:4s} {'PASS' if r.get('passed') else 'fail'} calls={len(r.get('calls', []))} "
                  f"{r.get('detail', '')}", flush=True)
            if outf:
                outf.write(line + "\n")
                outf.flush()

    # --jobs N: N workers at once (each has its own temp vault); match the model server's slots.
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        list(pool.map(one, jobs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
