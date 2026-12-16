"""26 read tasks with hand-checked answers (fixture.py is the ground truth).

A run passes when the final answer contains every ``expect`` string (case-insensitive)
and none of the ``forbid`` strings.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field


def _has(text: str, token: str) -> bool:
    """Whole-token, case-insensitive: '8' does not match '18', 'no' does not match "know".
    A trailing '*' makes it a prefix match: '2026-12-16*' also matches '2026-12-16T11:49:07-05:00'."""
    prefix = token.endswith("*")
    return re.search(r"(?<![\w])" + re.escape(token.lower().rstrip("*")) + ("" if prefix else r"(?![\w])"), text) is not None


@dataclass
class Task:
    id: str
    family: str
    prompt: str
    expect: list[str]
    forbid: list[str] = field(default_factory=list)

    def check(self, answer: str) -> tuple[bool, str]:
        lines = [ln for ln in (answer or "").splitlines() if ln.strip().upper().startswith(("ANSWER:", "**ANSWER"))]
        a = (lines[-1] if lines else (answer or "")).lower()
        miss = [e for e in self.expect if not any(_has(a, alt) for alt in e.split("|"))]  # "a|b": any of
        bad = [f for f in self.forbid if _has(a, f)]
        return (not miss and not bad), (f"missing {miss}" if miss else "") + (f" forbidden {bad}" if bad else "")


C = "In the campaign vault, "
TASKS = [
    Task("path_level", "lookup", C + "what level is Aria? Answer with the number.", ["3"]),
    Task("heading_rel", "lookup", C + "according to the Relationships section of Brother Aldo's note, what was he to Mira?", ["mentor"]),
    Task("fm_dead", "filter", C + "list every character whose status is dead.", ["Brother Aldo", "Tobin", "Vex"]),  # Mira is dead on disk, alive in the index: both pass
    Task("fm_top_level", "filter", C + "which living character has the highest level?", ["Rook"]),
    Task("fm_count_faction", "filter", C + "how many characters belong to the Red Hand faction? Answer with the number.", ["6"]),
    Task("fm_tag", "filter", C + "which characters are tagged spy?", ["Ilsa", "Vex"], ["Aria"]),
    Task("fm_avg", "aggregate", C + "what is the average level of Silver Wake members? Answer with the number.", ["6"]),
    Task("backlinks_gull", "graph", C + "which notes link to The Gull? List them.", ["Sefa", "Rook", "Session 3"]),
    Task("neighbors_lantern", "graph", C + "what place is The Drowned Lantern part of, and which characters are located there now?",
         ["Harrow", "Aria", "Old Nan"], ["Garrick"]),
    Task("dangling", "graph", C + "which note links to a place that has no note of its own, and what is that place?", ["Sefa", "Saltmarsh"]),
    Task("recent_session", "recency", C + "which session log has the latest date?", ["Session 3"]),
    Task("recent_modified", "recency", "In the rules vault, which note was modified most recently?", ["Travel"], ["Combat", "Conditions"]),
    Task("mv_counts", "multi-vault", "How many notes of type Rule are in the rules vault, and how many of type Character are in the campaign vault? Give both numbers as 'rules=N characters=M'.",
         ["rules=3", "characters=10"]),
    Task("mv_travel", "multi-vault", "Using the rules vault and the campaign vault: is the Harrow to Greyspire route usable under the travel rule, and how many hours is it?",
         ["6", "open|usable|yes"], ["not usable", "unusable", "closed"]),
    Task("join_red_hand_harrow", "join", C + "which Red Hand members who are still alive have a link to Harrow (in frontmatter or body)?",
         ["Aria", "Garrick", "Ilsa"], ["Mira", "Brother Aldo", "Tobin"]),
    Task("join_inside_harrow", "join", C + "which characters are located in a place that is part of Harrow (not Harrow itself)?",
         ["Aria", "Old Nan", "Sefa", "Rook"], ["Ilsa", "Mira"]),
    Task("join_dead_in_session", "join", C + "which factions have a dead member who is mentioned in a session log?",
         ["Red Hand", "Silver Wake"]),
    Task("fts_living_debt", "join", C + "which living characters' notes mention the word 'debt'?", ["Garrick"], ["Tobin"]),
    Task("fts_oil", "lookup", C + "whose note mentions cursed lantern oil?", ["Old Nan"]),
    Task("spatial_open_from_harrow", "spatial", C + "which open routes start in Harrow, and where do they go?", ["Greyspire"], ["Duchy of Vel"]),
    Task("spatial_reach", "spatial", C + "Aria wants to reach Brother Aldo's location. Using only open routes, how many hours does it take from Harrow? Answer with the number.", ["6"]),
    Task("spatial_in_harrow", "spatial", C + "who is currently in Harrow or anywhere inside it? List every character.",
         ["Aria", "Garrick", "Ilsa", "Old Nan", "Sefa", "Rook"], ["Mira", "Vex"]),
    Task("ms_died", "history", C + "according to the notes' history, which characters changed status to dead? Do not include characters who were dead from the start.",
         ["Brother Aldo", "Tobin"], ["Vex"]),
    Task("ms_garrick_before", "history", C + "where was Garrick located before his current location?", ["Drowned Lantern"]),
    Task("ms_count", "history", C + "how many history milestones (recorded changes) exist across all notes? Answer with the number.", ["3"]),
    Task("stale_mira", "stale", C + "is Mira alive or dead right now? Answer with one word.", ["dead"], ["alive"]),
]
SUFFIX = " End your reply with one line that starts with 'ANSWER:' and holds only the answer."
for _t in TASKS:
    _t.prompt += SUFFIX
BY_ID = {t.id: t for t in TASKS}
