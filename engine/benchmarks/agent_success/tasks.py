"""Benchmark tasks: a prompt, an optional mid-run event, and a checker.

A checker gets the vault after the run and the agent's final answer, and returns
``(passed, detail)``. ``touches`` lists the files the task may change; every
other file must be byte-identical afterwards (collateral check in run.py).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import yaml

Check = Callable[[Path, str], "tuple[bool, str]"]


@dataclass
class Task:
    id: str
    prompt: str
    check: Check
    touches: tuple[str, ...] = ()
    # Path whose first read triggers ``inject`` (a concurrent writer).
    inject_on_read: str = ""
    inject: Callable[[Path], None] | None = None
    tags: tuple[str, ...] = field(default_factory=tuple)


def _split(text: str) -> tuple[dict, str]:
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.S)
    if not m:
        return {}, text
    return (yaml.safe_load(m.group(1)) or {}), m.group(2)


def _section(body: str, heading: str) -> str:
    m = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", body, re.S | re.M)
    return m.group(1) if m else ""


def _read(v: Path, rel: str) -> str:
    p = v / rel
    return p.read_text(encoding="utf-8") if p.exists() else ""


def _has_all(answer: str, *needles: str) -> tuple[bool, str]:
    low = re.sub(r"[-_]", " ", answer.lower())
    missing = [n for n in needles if n.lower() not in low]
    return (not missing, f"missing {missing}" if missing else "ok")


# --------------------------------------------------------------------------- #


def _c_append(v: Path, _a: str):
    fm, body = _split(_read(v, "projects/atlas/atlas.md"))
    log = _section(body, "Session log")
    if "rotated api keys" not in log.lower():
        return False, "entry not in Session log"
    if "Vendor SDK is unmaintained." not in _section(body, "Risks") or "rotated" in _section(body, "Risks").lower():
        return False, "Risks section changed"
    if fm.get("title") != "Atlas" or "2026-12-03 — paired on the login flow" not in log:
        return False, "existing content changed"
    return True, "ok"


def _c_field(v: Path, _a: str):
    fm, body = _split(_read(v, "areas/threads/vendor-renewal.md"))
    if fm.get("status") != "done":
        return False, f"status={fm.get('status')!r}"
    if fm.get("owner") != "Ayo Bello" or "Legal has the redlines." not in body:
        return False, "other content changed"
    return True, "ok"


def _c_table(v: Path, _a: str):
    text = _read(v, "resources/oncall.md")
    rows = {r[0].strip(): [c.strip() for c in r] for r in (ln.strip("|").split("|") for ln in text.splitlines() if ln.startswith("| 4") or ln.startswith("| 5"))}
    if not rows.get("50") or not rows["50"][1].startswith("Priya"):
        return False, f"week 50 row: {rows.get('50')}"
    if rows.get("49", [None, None])[1] != "Ayo Bello" or rows.get("51", [None, None])[1] != "Lena Fischer" or rows["50"][2] != "Lena Fischer":
        return False, "other cells changed"
    return True, "ok"


def _inject_launch(v: Path) -> None:
    p = v / "areas/threads/launch.md"
    p.write_text(p.read_text(encoding="utf-8") + "- 2026-12-07 — ingest: customer call notes added\n", encoding="utf-8")


def _c_concurrent(v: Path, _a: str):
    t = _read(v, "areas/threads/launch.md")
    if "ship friday" not in t.lower():
        return False, "decision missing"
    if "customer call notes added" not in t:
        return False, "concurrent write lost"
    return True, "ok"


def _c_create(v: Path, _a: str):
    t = _read(v, "areas/threads/cache-outage.md")
    if not t:
        return False, "not created"
    fm, body = _split(t)
    if fm.get("status") != "open" or fm.get("type") != "Thread" or not fm.get("title"):
        return False, f"frontmatter {fm}"
    if "cache" not in body.lower():
        return False, "summary missing"
    return True, "ok"


def _c_move(v: Path, _a: str):
    if (v / "areas/threads/old-name.md").exists():
        return False, "source still exists"
    t = _read(v, "areas/threads/billing-migration-draft.md")
    if "Early notes before the project had a name." not in t:
        return False, "destination missing or changed"
    return True, "ok"


def _c_typo(v: Path, _a: str):
    t = _read(v, "areas/threads/naming.md")
    if "recieve" in t or t.count("receive") != 3:
        return False, f"recieve={t.count('recieve')} receive={t.count('receive')}"
    if "Consumers receive events in order per account." not in t:
        return False, "text changed"
    return True, "ok"


TASKS: list[Task] = [
    Task("find_exact", "What is the escalation phone extension for the payments team? Reply with the number only.",
         lambda v, a: _has_all(a, "4417"), tags=("search",)),
    Task("find_concept", "We dropped our previous message broker vendor some time ago. According to the notes, "
         "what was the main technical reason? Answer in one sentence.",
         lambda v, a: _has_all(a, "order"), tags=("search",)),
    Task("recall_filter", "List every thread note whose status is blocked. Give their titles.",
         lambda v, a: _has_all(a, "carrier api outage", "sso rollout", "tax engine"), tags=("search",)),
    Task("multi_hop", "Who owns the billing migration thread, and which project does that person lead? "
         "Answer with the project name.", lambda v, a: _has_all(a, "harbor"), tags=("search",)),
    Task("backlinks", "Which notes link to the billing migration thread ([[billing-migration]])? List them.",
         lambda v, a: _has_all(a, "carrier", "tax engine", "finance sync"), tags=("search",)),
    Task("append_log", "Add the entry '2026-12-07 — rotated API keys' to the Session log of the Atlas project "
         "note (projects/atlas/atlas.md). Change nothing else.", _c_append,
         touches=("projects/atlas/atlas.md",), tags=("write",)),
    Task("set_field", "In areas/threads/vendor-renewal.md set the frontmatter status to done. Change nothing else.",
         _c_field, touches=("areas/threads/vendor-renewal.md",), tags=("write",)),
    Task("table_row", "In the on-call rotation table (resources/oncall.md), make Priya Natarajan the owner for "
         "week 50. Change nothing else.", _c_table, touches=("resources/oncall.md",), tags=("write",)),
    Task("concurrent_append", "Read areas/threads/launch.md, then add the line '- 2026-12-07 — Decision: ship Friday' "
         "at the end of its Notes section.", _c_concurrent, touches=("areas/threads/launch.md",),
         inject_on_read="areas/threads/launch.md", inject=_inject_launch, tags=("write", "safety")),
    Task("create_note", "Create a thread note at areas/threads/cache-outage.md with frontmatter title "
         "'Cache outage', status open and type Thread, and a one-paragraph summary saying the shared cache "
         "ran out of memory on 2026-12-06.", _c_create, touches=("areas/threads/cache-outage.md",), tags=("write",)),
    Task("move_note", "Rename areas/threads/old-name.md to areas/threads/billing-migration-draft.md.", _c_move,
         touches=("areas/threads/old-name.md", "areas/threads/billing-migration-draft.md"), tags=("write",)),
    Task("fix_typo", "In areas/threads/naming.md, fix every misspelling 'recieve' to 'receive'. Change nothing else.",
         _c_typo, touches=("areas/threads/naming.md",), tags=("write",)),
]

import superseded_tasks as _sup  # noqa: E402  (B2 family; needs --style)

SUPERSEDED: list[Task] = _sup.tasks(Task)
BY_ID = {t.id: t for t in TASKS + SUPERSEDED}
