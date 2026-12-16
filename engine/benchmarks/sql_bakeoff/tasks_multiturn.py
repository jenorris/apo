"""Multi-turn read tasks on the base fixture (fixture.py). Select with BAKEOFF_SUITE=multi.

The task arrives in 2-3 user turns; each follow-up depends on the answer to the turn before, and none
names the entity the first turn finds. The loop (run.py) lets the model finish a turn, then sends the
next one in the same conversation. Only the last reply is checked; ``first`` holds the turn-1 expectation,
recorded per run but not required.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from tasks import SUFFIX, Task, _has

C = "In the campaign vault, "


@dataclass
class MTask(Task):
    followups: list[str] = field(default_factory=list)
    first: list[str] = field(default_factory=list)  # tokens the turn-1 answer should hold (informational)

    def check_first(self, answer: str) -> bool:
        lines = [ln for ln in (answer or "").splitlines() if ln.strip().upper().startswith(("ANSWER:", "**ANSWER"))]
        a = (lines[-1] if lines else (answer or "")).lower()
        return all(any(_has(a, alt) for alt in e.split("|")) for e in self.first)


TASKS = [
    MTask("m_lantern_level", "multi-turn", C + "which characters are located at The Drowned Lantern right now?",
          ["Aria"], ["Old Nan"], followups=["Of those characters, which one has the higher level? Answer with the name."],
          first=["Aria", "Old Nan"]),
    MTask("m_route_days", "multi-turn", C + "which open routes start in Harrow?",
          ["1|one"], [], followups=["Using the rules vault's travel rule, how many days' march is that route? "
                                "Answer with the number."], first=["Greyspire"]),
    MTask("m_spy_place", "multi-turn", C + "which characters are tagged spy?",
          ["Harrow", "Duchy of Vel"], ["Greyspire"],
          followups=["Which of them is still alive?",
                     "Where is she located now, and what larger place is that part of? Give both places."],
          first=["Ilsa", "Vex"]),
]
for _t in TASKS:
    _t.prompt += SUFFIX
    _t.followups = [f + SUFFIX for f in _t.followups]
BY_ID = {t.id: t for t in TASKS}
