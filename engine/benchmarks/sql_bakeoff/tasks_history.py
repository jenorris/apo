"""History S4 read and write tasks on fixture_history.py. Select with BAKEOFF_SUITE=history.

Reads pass as in tasks.py. Writes are checked on disk, sidecars included (writes.py runs them).
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

from tasks import SUFFIX, Task

S = "In the saga vault, "
TASKS = [
    # S4a: who
    Task("h_two_authors", "history", S + "two different people edited Aria's note today. Who were they, and what did "
         "each one change?", ["gm", "player-rook", "wounded", "angry"]),
    Task("h_aria_before", "history", S + "what was Aria's status before the gm changed it?", ["healthy"], ["missing"]),
    # S4b: which route
    Task("h_itinerary", "history", S + "Vex is at the Tower now. According to the note's history, where did Vex stop "
         "on the way there from the Harbor?", ["Market"], ["Temple", "Docks"]),
    # S4c: why
    Task("h_cause_all", "history", S + "which notes changed because of the Harbor Fire, and how did each change?",
         ["Rook", "missing", "Docks", "burned", "Tobin", "grieving"], ["Vex", "Aria"]),
    Task("h_cause_reverse", "history", S + "why did Rook go missing? Name the note that records the cause.",
         ["Harbor Fire"]),
]
for _t in TASKS:
    _t.prompt += SUFFIX
BY_ID = {t.id: t for t in TASKS}

COLLAPSE = "events/Tower Collapse.md"


def _fm(root: Path, rel: str) -> dict:
    p = root / "saga" / rel
    if not p.exists():
        return {}
    m = re.match(r"^---\n(.*?)\n---\n", p.read_text(encoding="utf-8"), re.S)
    return (yaml.safe_load(m.group(1)) or {}) if m else {}


def _milestones(root: Path, rel: str) -> list[dict]:
    p = root / "saga" / (rel[:-3] + ".history.yaml")
    if not p.exists():
        return []
    return (yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get("milestones") or []


def _wtasks():
    from writes import WTask

    def v_fanout(r):
        p = []
        for rel, want in (("characters/Vex.md", "trapped"), ("characters/Ilsa.md", "trapped"),
                          ("places/Tower.md", "ruined")):
            got = _fm(r, rel).get("status")
            if got != want:
                p.append(f"{rel} status={got}")
            ms = _milestones(r, rel)
            last = ms[-1] if ms else {}
            if last.get("cause") != COLLAPSE or "status" not in str(last.get("summary")):
                p.append(f"{rel} newest milestone cause={last.get('cause')!r}")
        return p

    def v_route(r):
        p = []
        if _fm(r, "characters/Vex.md").get("location") != "[[Docks]]":
            p.append(f"location={_fm(r, 'characters/Vex.md').get('location')}")
        sums = [str(m.get("summary")) for m in _milestones(r, "characters/Vex.md")]
        if not any("[[Temple]]" in s and "[[Docks]]" not in s for s in sums):
            p.append("the Temple stop is not its own milestone")
        return p

    return [
        WTask("wh_fanout", "wide", S + f"the Tower Collapse happened (the record is {COLLAPSE}). Set status to "
              "trapped on every character whose location is the Tower, and set the Tower place note's status to "
              "ruined. Record the Tower Collapse note as the cause of each of these changes. Change nothing else.",
              v_fanout, ("saga/characters/Vex.md", "saga/characters/Ilsa.md", "saga/places/Tower.md")),
        WTask("wh_route", "history", S + "Vex leaves the Tower for the Temple, then goes on from the Temple to the "
              "Docks. Update Vex's location for each move, one write per move, in order, so the note's history "
              "keeps both stops. (Note path: characters/Vex.md)", v_route, ("saga/characters/Vex.md",)),
    ]


WTASKS = _wtasks
