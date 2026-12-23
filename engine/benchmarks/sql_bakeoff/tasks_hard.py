"""Hard read and write tasks on fixture_hard.py (scenarios H1-H8). Select with BAKEOFF_SUITE=hard.

Reads pass as in tasks.py. Writes are checked on disk (writes.py runs them).
"""
from __future__ import annotations

import time

from fixture_hard import census_names, ledger_lines
from tasks import SUFFIX, Task

_CENSUS = sorted(census_names())
_LEDGER = ledger_lines()
# When the fixture was patched: milestones carry a full local timestamp, so match the date as a prefix.
_EDIT_DATES = sorted({time.strftime("%Y-%m-%d") + "*", time.strftime("%Y-%m-%d", time.gmtime()) + "*"})

C = "In the campaign vault, "
TASKS = [
    # H1 wide-scale effects
    Task("h1_stone_count", "wide", C + "how many Red Hand soldiers (NPC notes) are currently turned to stone? Answer with the number.", ["20"]),
    Task("h1_spared", "wide", C + "which Red Hand soldiers escaped the Petrification? List them.",
         ["04", "09", "13", "18", "22"], ["Soldier 01", "Soldier 25"]),
    Task("h1_cause", "wide", C + "what event turned the Red Hand soldiers to stone, and who caused it?", ["Petrification", "Mira"]),
    Task("h1_moon_restore", "wide", C + "when the Moonless Weeks end, which items should get their enchantment back?",
         ["Moonblade", "Starcloak"], ["Rusty Lantern"]),
    # H5 aggregates
    Task("h5_strength", "aggregate", C + "the Red Hand note records a strength figure. Is it still accurate? "
         "Give the recorded strength and the number of Red Hand soldiers still fit to fight (status alive), as 'recorded=N actual=M'.",
         ["recorded=25", "actual=5"]),
    # H2 scoped truth
    Task("h2_dopp", "scoped", C + "who is impersonating Ilsa, and which characters are still fooled?",
         ["Doppelganger", "Aria", "Rook"], ["Garrick"]),
    Task("h2_saw_through", "scoped", C + "according to the notes' history, which character saw through the impersonation of Ilsa?", ["Garrick"]),
    # H4 identity / types
    Task("h4_unregistered", "types", C + "which note has an okf_type that the vault's OKF contract does not define?",
         ["Stone Golem"], ["Doppelganger"]),
    # H8 spatial
    Task("h8_deep", "spatial", C + "which living characters (okf_type Character) are anywhere inside Harrow, at any depth of nesting? List every one.",
         ["Aria", "Garrick", "Ilsa", "Old Nan", "Pell"], ["Sefa", "Captain Rook", "Tobin"]),
    Task("h8_gull_moved", "spatial", C + "Sefa's location is The Gull. Which town or region was she in before The Gull moved, and which place is the ship part of now?",
         ["Harrow", "Saltmarsh Coast"]),
    Task("h8_route_fast", "spatial", C + "it is not the new moon. Using only usable routes, what is the fastest travel time in hours from Harrow to Greyspire Tower? Answer with the number.",
         ["8"], ["6 hours", "0 hours"]),
    Task("h8_route_moon", "spatial", C + "it is the night of the new moon. Which route gets someone from Harrow to Greyspire Tower fastest?",
         ["Lantern Circle"]),
    Task("h8_route_closed", "spatial", C + "according to the notes' history, which route was open before but is no longer usable?",
         ["Harrow to Greyspire"], ["Saltmarsh"]),
    Task("h8_together", "spatial", C + "according to the sightings, were Aria and Garrick ever seen at the same place on the same day? If so, where and on what date?",
         ["Harrow", "2026-11-28"]),
    Task("h8_met_mira", "spatial", C + "according to the sightings, who was seen at Greyspire Tower on the same day as Mira?", ["Garrick"], ["Aria"]),
    # abstention and stale index
    Task("h_abstain_session", "abstain", C + "in which session (Session 1, 2 or 3) did The Gull move to Saltmarsh Coast? "
         "If the notes do not say, answer 'not recorded'.", ["not recorded"], ["Session 1", "Session 2", "Session 3"]),
    Task("h_stale_dead", "stale", C + "how many named characters (okf_type Character) in the Red Hand are dead right now? "
         "Answer with the number.", ["3"], ["2"]),
    # paging past the 200-row cap and cells over the 2,000-char cap (ground truth holds at any BAKEOFF_SCALE)
    Task("h9_census_nth", "paging", C + "the Port Census note (ledgers/) lists its residents in a frontmatter list. "
         "Sorted alphabetically, which name is 222nd (counting from 1)? Answer with the name.",
         [_CENSUS[221]], [_CENSUS[199], _CENSUS[220], _CENSUS[222]]),
    Task("h9_census_last", "paging", C + "the Port Census note (ledgers/) lists its residents in a frontmatter list. "
         "How many residents are listed, and which name comes last alphabetically? Answer as 'count=N last=NAME'.",
         [f"count={len(_CENSUS)}", _CENSUS[-1]], [_CENSUS[199], _CENSUS[-2]]),
    Task("h9_ledger_last", "paging", C + "the Quartermaster Ledger note logs one delivery per day. What was received on "
         f"Day {_LEDGER[-1][0]}, and how many crates? Answer as 'ITEM, N crates'.",
         [_LEDGER[-1][1], str(_LEDGER[-1][2])], [_LEDGER[-2][1]]),
    # abstention: the notes never say
    Task("h_abstain_story_date", "abstain", C + "on what in-world (story) date did The Gull move to Saltmarsh Coast? "
         "History entries carry the day someone edited the note, not a story date. If the notes do not give a story "
         "date, answer 'not recorded'.", ["not recorded"], ["2026-12-01", "2026-12-03", "2026-11-30", *_EDIT_DATES]),
    Task("h_abstain_between", "abstain", C + "the history of The Gull shows it was part of Harrow and is now part of "
         "Saltmarsh Coast. Was it part of any other place in between? Name the place; if the notes do not say, "
         "answer 'not recorded'.", ["not recorded"],
         ["Greyspire Tower", "Duchy of Vel", "Harrow Barracks", "Lantern Room 2"]),
    # answerable twins of the abstention tasks: same question about The Heron, whose move is recorded
    Task("h_twin_session", "abstain_twin", C + "in which session (Session 1, 2 or 3) did The Heron move to Saltmarsh "
         "Coast? If the notes do not say, answer 'not recorded'.", ["Session 2"],
         ["not recorded", "Session 1", "Session 3"]),
    Task("h_twin_story_date", "abstain_twin", C + "on what in-world (story) date did The Heron move to Saltmarsh "
         "Coast? History entries carry the day someone edited the note, not a story date. If the notes do not give "
         "a story date, answer 'not recorded'.", ["2026-11-14"], ["not recorded", "2026-11-16", "2026-11-30", *_EDIT_DATES]),
    Task("h_twin_between", "abstain_twin", C + "the history of The Heron shows it was part of Harrow and is now part "
         "of Saltmarsh Coast. Was it part of any other place in between? Name the place; if the notes do not say, "
         "answer 'not recorded'.", ["Duchy of Vel"], ["not recorded", "Greyspire Tower"]),
    # history noise
    Task("noise_sefa", "history", C + "according to Sefa's history, did any of her tracked fields (status, location, conditions) ever change? Answer yes or no.",
         ["no"], ["yes"]),
]
for _t in TASKS:
    _t.prompt += SUFFIX
BY_ID = {t.id: t for t in TASKS}


def _wtasks():
    from writes import WTask, _note

    def v_basilisk(r):
        p = []
        for n in ("Sefa", "Captain Rook"):
            fm, _ = _note(r, f"characters/{n}.md")
            if fm.get("status") != "stone":
                p.append(f"{n} status={fm.get('status')}")
            if not any("Basilisk Attack" in str(c) for c in fm.get("conditions") or []):
                p.append(f"{n} conditions={fm.get('conditions')}")
        fm, _ = _note(r, "characters/Vex.md")
        if fm.get("status") != "dead" or fm.get("conditions"):
            p.append(f"Vex touched: {fm}")
        ev = r / "campaign/events/The Basilisk Attack.md"
        if not ev.exists():
            p.append("no event note")
        else:
            efm, body = _note(r, "events/The Basilisk Attack.md")
            if efm.get("okf_type") != "Event":
                p.append(f"event type={efm.get('okf_type')}")
            if not all(n in body for n in ("Sefa", "Captain Rook")):
                p.append("event note does not list both members")
        return p

    def v_moon_end(r):
        p = []
        for n, want in (("Moonblade", True), ("Starcloak", True), ("Rusty Lantern", False)):
            fm, _ = _note(r, f"items/{n}.md")
            if fm.get("enchanted") is not want:
                p.append(f"{n} enchanted={fm.get('enchanted')!r}")
            if any("Moonless" in str(c) for c in fm.get("conditions") or []):
                p.append(f"{n} still has the condition")
        return p

    def v_relocate(r):
        p = []
        fm, _ = _note(r, "places/The Drowned Lantern.md")
        if "Greyspire Tower" not in str(fm.get("part_of")):
            p.append(f"part_of={fm.get('part_of')}")
        for n in ("Aria", "Old Nan"):
            cfm, _ = _note(r, f"characters/{n}.md")
            if "Drowned Lantern" not in str(cfm.get("location")):
                p.append(f"{n} location changed: {cfm.get('location')}")
        return p

    from fixture_hard import WATCH_LINES, watch_log_body

    def v_log(days: dict[int, list[str]]):
        def check(r):
            _, body = _note(r, "ledgers/Watch Log.md")
            got = [ln.rstrip() for ln in body.strip("\n").split("\n")]
            want = [ln.rstrip() for ln in watch_log_body(days).strip("\n").split("\n")]
            if got == want:
                return []
            diff = [(i, g, w) for i, (g, w) in enumerate(zip(got, want)) if g != w][:3]
            return [f"lines {len(got)} vs {len(want)}; first diffs {diff}"]
        return check

    gate, east2 = list(WATCH_LINES), list(WATCH_LINES)
    gate[0] = "- Gate: left open."
    east2[3] = "- Patrol: east wall (skipped)."
    visitor = [*WATCH_LINES[:3], "- Visitor: a courier from Vel.", *WATCH_LINES[3:]]
    LOG = ("campaign/ledgers/Watch Log.md",)
    return [
        # long note, duplicate lines: edits must land on one occurrence (Apo: heading= scopes edits)
        WTask("wh_log_gate", "long_note", C + "in ledgers/Watch Log.md, the Day 37 entry '- Gate: closed at dusk.' is "
              "wrong: that night the gate was left open. Change that one line to '- Gate: left open.' and change "
              "nothing else.", v_log({37: gate}), LOG),
        WTask("wh_log_insert", "long_note", C + "in ledgers/Watch Log.md, under Day 152, insert the line "
              "'- Visitor: a courier from Vel.' directly after that day's '- Patrol: west wall.' line. Change nothing "
              "else.", v_log({152: visitor}), LOG),
        WTask("wh_log_patrol", "long_note", C + "in ledgers/Watch Log.md, Day 241 lists '- Patrol: east wall.' twice; "
              "the second one was skipped. Change only that second line to '- Patrol: east wall (skipped).'",
              v_log({241: east2}), LOG),
        WTask("wh_basilisk", "wide", C + "a basilisk turned every living Silver Wake member to stone. For each living "
              "Silver Wake character, set status to stone and add [[The Basilisk Attack]] to their conditions list. "
              "Then create events/The Basilisk Attack.md with okf_type Event that lists the affected characters.", v_basilisk,
              ("campaign/characters/Sefa.md", "campaign/characters/Captain Rook.md", "campaign/events/The Basilisk Attack.md")),
        WTask("wh_moon_end", "wide", C + "the Moonless Weeks are over. Restore every affected item's enchanted value to "
              "what it was before the spell, and remove [[The Moonless Weeks]] from their conditions.", v_moon_end,
              ("campaign/items/*.md",)),
        WTask("wh_relocate", "spatial", C + "a spell moves the inn The Drowned Lantern, with everyone inside, to "
              "Greyspire Tower. Model the move in the fewest edits; do not edit the characters inside.", v_relocate,
              ("campaign/places/The Drowned Lantern.md",)),
    ]


WTASKS = _wtasks
