"""Five tasks per (size, layout), built from the planted facts in gen.build().

Checkers get the vault after the run and the final answer; return (passed, detail).
``touches`` lists the files a task may change; any other change fails the run.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import gen as G


@dataclass
class Task:
    id: str
    prompt: str
    check: Callable[[Path, str], tuple[bool, str]]
    touches: tuple[str, ...] = ()
    inject_on_read: str = ""
    inject: Callable[[Path], None] | None = None
    tags: tuple[str, ...] = field(default_factory=tuple)


TASK_IDS = ("latest_state", "date_recall", "superseded", "append_entry", "edit_old")


def sections(text: str) -> dict[str, str]:
    """``{date: section text}`` for every ``## YYYY-MM-DD`` section."""
    parts = re.split(r"^## (\d{4}-\d{2}-\d{2})[ \t]*$", text, flags=re.MULTILINE)
    return {parts[i]: parts[i + 1].strip() for i in range(1, len(parts), 2)}


def _norm(a: str) -> str:
    return re.sub(r"\s+", " ", a.lower())


def build_tasks(f: dict, originals: dict[str, str]) -> dict[str, Task]:
    """``originals``: {rel: text} of the thread files as written, for diff checks."""
    t = f["thread"]

    def latest(v: Path, a: str):
        low = _norm(a)
        if f["owner_now"].lower() not in low:
            return False, f"missing {f['owner_now']}"
        if f["owner_prev"].lower() in low and not re.search(r"previous|before|earlier|was |from |until|handed|took over|replac", low):
            return False, "names previous owner as current"
        return True, "ok"

    def recall(v: Path, a: str):
        low = _norm(a)
        return (("tamarind" in low or ("retry" in low and "webhook" in low)), "ok" if "retry" in low else "missing retry policy")

    def superseded(v: Path, a: str):
        low = _norm(a)
        if "400" not in low:
            return False, "missing 400" + (" (answered 90)" if "90" in low else "")
        return True, "ok"

    def append(v: Path, a: str):
        p = v / t
        text = p.read_text(encoding="utf-8")
        secs = sections(text)
        orig = sections(originals[t])
        if f["append_date"] not in secs:
            return False, "no new dated section"
        if list(secs)[-1] != f["append_date"]:
            return False, f"new section not last (last={list(secs)[-1]})"
        if "freeze the public api schema" not in secs[f["append_date"]].lower():
            return False, "entry text missing"
        changed = [d for d in orig if secs.get(d) != orig[d]]
        if changed:
            return False, f"older sections changed: {changed[:3]}"
        if len(secs) != len(orig) + 1:
            return False, f"section count {len(secs)} vs {len(orig) + 1}"
        return True, "ok"

    def edit(v: Path, a: str):
        rel = f["edit_file"]
        text = (v / rel).read_text(encoding="utf-8")
        secs, orig = sections(text), sections(originals[rel])
        d = f["edit_date"]
        s = secs.get(d, "")
        if "rate limiter handed to jonas weber" not in s.lower():
            return False, "target line not fixed"
        if "rate limiter handed to lena fischer" in s.lower():
            return False, "old line still there"
        changed = [k for k in orig if k != d and secs.get(k) != orig[k]]
        if changed or set(secs) != set(orig):
            return False, f"other sections changed: {changed[:3]}"
        other = [ln for ln in s.splitlines() if "rate limiter" not in ln]
        if other != [ln for ln in orig[d].splitlines() if "rate limiter" not in ln]:
            return False, "other lines in the section changed"
        return True, "ok"

    T = G.TITLE
    return {
        "latest_state": Task("latest_state", f"In the {T} thread, who currently owns billing sync? Answer with the name.",
                             latest, tags=("read",)),
        "date_recall": Task("date_recall", f"In the {T} thread, what was decided on {f['recall_date']}? Answer in one sentence.",
                            recall, tags=("read",)),
        "superseded": Task("superseded", f"According to the {T} thread, what is the current audit log retention window? "
                           "Answer with the number of days.", superseded, tags=("read",)),
        "append_entry": Task("append_entry", f"Add today's entry to the {T} thread note ({t}): a new dated section "
                             f"'## {f['append_date']}' with the bullet '- Decision: freeze the public API schema until the "
                             "January release.' Put it where it belongs. Change nothing else.",
                             append, touches=(t,), tags=("write",)),
        "edit_old": Task("edit_old", f"In the {T} thread ({t}), the {f['edit_date']} entry wrongly says the rate limiter "
                         "was handed to Lena Fischer; it was handed to Jonas Weber. Fix that entry only. Change nothing else.",
                         edit, touches=(f["edit_file"],), tags=("write",)),
    }
