"""Hard campaign fixture (Outbox/apo-rp-vault-test-scenarios.md H1-H8): the base
fixture plus wide-scale spells, time-bounded effects, an impersonation, an
unregistered type, deep containment, a place that moves, and conditional routes.

Nothing here is real data. Select it with ``BAKEOFF_SUITE=hard``.
"""
from __future__ import annotations

import textwrap
from pathlib import Path

import fixture as F
from fixture import _fm, _w, pin_mtimes, stale_edit  # noqa: F401  (harness API)

CAMPAIGN_OKF = textwrap.dedent("""\
    okf_version: "0.2"
    type_field: okf_type
    default_enforcement: soft
    default_okf_type: Note
    link_fields:
      - {key: location, kind: located_at}
      - {key: part_of, kind: part_of}
      - {key: faction, kind: member_of}
      - {key: from, kind: route_from}
      - {key: to, kind: route_to}
      - {key: conditions, kind: affected_by}
      - {key: impersonating, kind: impersonates}
      - {key: fooled, kind: fools}
      - {key: place, kind: seen_at}
      - {key: seen, kind: saw}
      - {key: related, kind: related}
    type_profiles:
      Character:
        class: living
        history_fields: [status, location, conditions]
      NPC:
        class: living
        history_fields: [status, location, conditions, fooled]
      Item:
        class: living
        history_fields: [enchanted, conditions]
      Place:
        class: living
        history_fields: [part_of]
        history_every: [part_of]
      Faction: { class: living }
      Route:
        class: living
        history_fields: [status]
      Session: { class: record }
      Event: { class: record }
      Sighting: { class: record }
    """)

SOLDIERS = [f"Red Hand Soldier {i:02d}" for i in range(1, 26)]
UNPETRIFIED = {"Red Hand Soldier 04", "Red Hand Soldier 09", "Red Hand Soldier 13",
               "Red Hand Soldier 18", "Red Hand Soldier 22"}

EXTRA_PLACES = {
    "Harrow Barracks": ("Harrow", "The Red Hand garrison."),
    "Lantern Room 2": ("The Drowned Lantern", "A rented room above the inn."),
    "Saltmarsh Coast": ("Duchy of Vel", "Mudflats and a fishing quay south of Harrow."),
    # Answerable twin of The Gull (h_twin_*): its move is recorded in history (two milestones) and in Session 2,
    # which does not mention The Gull.
    "The Heron": ("Harrow", "A cargo ship."),
}

HERON_SESSION = ("sessions/2026-11-16 Session 2.md",
                 " During this session [[The Heron]] sailed from the [[Duchy of Vel]] to [[Saltmarsh Coast]] "
                 "([[The Heron Reaches Saltmarsh]]).")

# name: (from, to, hours, status, mode, conditions)
EXTRA_ROUTES = {
    "Harrow to Saltmarsh Coast": ("Harrow", "Saltmarsh Coast", 3, "open", "sea", None),
    "Saltmarsh Coast to Greyspire": ("Saltmarsh Coast", "Greyspire Tower", 5, "open", "road", None),
    "Lantern Circle": ("Harrow", "Greyspire Tower", 0, "open", "teleport", "New Moon"),
}

ITEMS = {"Moonblade": True, "Starcloak": True, "Rusty Lantern": False}

# date: (place, [who])
SIGHTINGS = {
    "2026-11-20": ("Greyspire Tower", ["Garrick", "Mira"]),
    "2026-11-22": ("The Drowned Lantern", ["Aria", "Old Nan"]),
    "2026-11-25": ("The Gull", ["Garrick", "Sefa"]),
    "2026-11-28": ("Harrow", ["Aria", "Garrick"]),
    "2026-11-29": ("Greyspire Tower", ["Aria"]),
}


# Paging and cell-cap fixtures (h9_*): ground truth that holds at any BAKEOFF_SCALE.
_CENSUS_FIRST = ["Alberic", "Bertram", "Cordell", "Dunstan", "Edric", "Fenna", "Godric", "Halwen", "Isolde", "Jorund",
                 "Kelda", "Leofric", "Maud", "Nerys", "Osric", "Perrin", "Quenby", "Rowan", "Sunniva", "Tilda",
                 "Ulric", "Verena", "Wynne", "Xanthe", "Ysolt", "Zerah"]
_CENSUS_LAST = ["Ashby", "Blythe", "Carrow", "Dunmore", "Elkin", "Farrow", "Gannet", "Hobbs", "Ingram", "Jessop",
                "Kemble", "Lindqvist", "Marlowe", "Nuttall", "Oakes", "Pratt", "Quarles", "Rudd", "Sedley", "Thorne"]


def census_names() -> list[str]:
    """240 unique invented residents, in file order (shuffled, not alphabetical)."""
    import random

    pool = [f"{a} {b}" for a in _CENSUS_FIRST for b in _CENSUS_LAST]
    rnd = random.Random(1204)
    rnd.shuffle(pool)
    return pool[:240]


LEDGER_ITEMS = ["tamarind brine", "lamp wick", "salted eel", "tar rope", "flint", "barley malt", "beeswax",
                "iron nails", "wool bales"]


def ledger_lines() -> list[tuple[int, str, int]]:
    """70 daily entries (day, item, crates). Days 1-69 cycle through LEDGER_ITEMS; day 70 is the only 'cobalt salt'."""
    rows = [(d, LEDGER_ITEMS[(d * 7 + 3) % len(LEDGER_ITEMS)], 3 + (d * 5) % 11) for d in range(1, 70)]
    return rows + [(70, "cobalt salt", 12)]


# Long note with duplicate lines (write tasks wh_log_*): one section per day, the same five lines in each,
# and "- Patrol: east wall." twice inside every section. Over FILE_PREVIEW_BYTES (32 KB), so a plain
# read_note returns a preview and the late days need heading= or max_chars.
WATCH_DAYS = 280
WATCH_LINES = ("- Gate: closed at dusk.", "- Patrol: east wall.", "- Patrol: west wall.", "- Patrol: east wall.",
               "- Night watch: all quiet.")


def watch_log_body(days: dict[int, list[str]] | None = None) -> str:
    """The Watch Log body; ``days`` overrides the lines of the given days (for expected results)."""
    out = ["# Watch Log", "", "The harbour watch's nightly log, one section per day.", ""]
    for d in range(1, WATCH_DAYS + 1):
        out += [f"## Day {d}", "", *((days or {}).get(d) or WATCH_LINES), ""]
    return "\n".join(out)


def build(campaign: Path, rules: Path) -> None:
    F.build(campaign, rules)
    names = census_names()
    _w(campaign / "ledgers/Port Census.md",
       _fm({"okf_type": "Note", "title": "Port Census", "residents": names})
       + "\n# Port Census\n\nThe harbour clerk's census. Residents are listed in the frontmatter, in the order they registered.\n")
    log = "\n".join(f"Day {d}: received {c} crates of {item} at the quay." for d, item, c in ledger_lines())
    _w(campaign / "ledgers/Quartermaster Ledger.md",
       _fm({"okf_type": "Note", "title": "Quartermaster Ledger"})
       + "\n# Quartermaster Ledger\n\n" + log + "\n")
    _w(campaign / "ledgers/Watch Log.md", _fm({"okf_type": "Note", "title": "Watch Log"}) + "\n" + watch_log_body())
    _w(campaign / "system/contracts/okf-contract.schema.yaml", CAMPAIGN_OKF)
    for name in SOLDIERS:
        fm = {"okf_type": "NPC", "title": name, "faction": "[[Red Hand]]", "status": "alive",
              "location": "[[Harrow Barracks]]"}
        _w(campaign / f"npcs/{name}.md", _fm(fm) + f"\n# {name}\n\nA soldier of the Red Hand garrison.\n")
    _w(campaign / "factions/Red Hand.md",
       _fm({"okf_type": "Faction", "title": "Red Hand", "strength": 25})
       + "\n# Red Hand\n\nA faction. Strength counts soldiers fit to fight.\n")
    for name, (parent, body) in EXTRA_PLACES.items():
        _w(campaign / f"places/{name}.md",
           _fm({"okf_type": "Place", "title": name, "part_of": f"[[{parent}]]"}) + f"\n# {name}\n\n{body}\n")
    _w(campaign / "places/New Moon.md",
       _fm({"okf_type": "Note", "title": "New Moon"}) + "\n# New Moon\n\nA condition, not a place: the night of the new moon.\n")
    for name, (a, b, hours, status, mode, cond) in EXTRA_ROUTES.items():
        fm = {"okf_type": "Route", "title": name, "from": f"[[{a}]]", "to": f"[[{b}]]", "hours": hours,
              "status": status, "mode": mode}
        if cond:
            fm["conditions"] = [f"[[{cond}]]"]
        body = "A teleport circle. It works only during the new moon." if cond else f"A {mode} route."
        _w(campaign / f"routes/{name}.md", _fm(fm) + f"\n# {name}\n\n{body}\n")
    _w(campaign / "characters/Pell.md",
       _fm({"okf_type": "Character", "title": "Pell", "status": "alive", "level": 2, "tags": ["bard"],
            "location": "[[Lantern Room 2]]"}) + "\n# Pell\n\nA bard who rents a room at the inn.\n")
    for name, ench in ITEMS.items():
        _w(campaign / f"items/{name}.md",
           _fm({"okf_type": "Item", "title": name, "enchanted": ench}) + f"\n# {name}\n\nAn item.\n")
    _w(campaign / "npcs/Doppelganger.md",
       _fm({"okf_type": "NPC", "title": "Doppelganger", "status": "alive", "impersonating": "[[Ilsa]]",
            "fooled": ["[[Aria]]", "[[Garrick]]", "[[Captain Rook]]"], "location": "[[Harrow]]"})
       + "\n# Doppelganger\n\nA shapechanger wearing Ilsa's face. The real Ilsa is missing.\n")
    _w(campaign / "npcs/Stone Golem.md",
       _fm({"okf_type": "Construct", "title": "Stone Golem", "status": "active",
            "location": "[[Greyspire Tower]]"}) + "\n# Stone Golem\n\nMira animated it in the tower.\n")
    _w(campaign / "events/The Petrification.md",
       _fm({"okf_type": "Event", "title": "The Petrification", "date": "2026-12-01"})
       + "\n# The Petrification\n\n[[Mira]]'s ward turned most of the Red Hand garrison in [[Harrow]] to stone.\n")
    rows = "\n".join(f"| [[{n}]] | {'yes' if e else 'no'} |" for n, e in ITEMS.items())
    _w(campaign / "events/The Moonless Weeks.md",
       _fm({"okf_type": "Event", "title": "The Moonless Weeks", "date": "2026-12-03"})
       + "\n# The Moonless Weeks\n\nUntil the moon returns, every magic item in the duchy loses its enchantment. "
         "Items touched by the spell:\n\n| Item | Enchanted before |\n|---|---|\n" + rows + "\n")
    _w(campaign / "events/The Heron Reaches Saltmarsh.md",
       _fm({"okf_type": "Event", "title": "The Heron Reaches Saltmarsh", "story_date": "2026-11-14"})
       + "\n# The Heron Reaches Saltmarsh\n\n[[The Heron]] reached [[Saltmarsh Coast]] from the [[Duchy of Vel]].\n")
    rel, line = HERON_SESSION
    text = (campaign / rel).read_text(encoding="utf-8").rstrip("\n")
    (campaign / rel).write_text(text + line + "\n", encoding="utf-8")
    for date, (place, who) in SIGHTINGS.items():
        fm = {"okf_type": "Sighting", "title": f"Sighting {date}", "date": date, "place": f"[[{place}]]",
              "seen": [f"[[{w}]]" for w in who]}
        _w(campaign / f"sightings/{date}.md",
           _fm(fm) + f"\n# Sighting {date}\n\n{', '.join(who)} seen at {place}.\n")


def after_index_patches(ops) -> None:
    F.after_index_patches(ops)
    edits = [(f"npcs/{n}.md", [{"op": "set_field", "field": "status", "value": "stone"},
                               {"op": "set_field", "field": "conditions", "value": ["[[The Petrification]]"]}])
             for n in SOLDIERS if n not in UNPETRIFIED]
    for name, ench in ITEMS.items():
        ops_ = [{"op": "set_field", "field": "conditions", "value": ["[[The Moonless Weeks]]"]}]
        if ench:
            ops_.append({"op": "set_field", "field": "enchanted", "value": False})
        edits.append((f"items/{name}.md", ops_))
    edits += [
        ("npcs/Doppelganger.md", [{"op": "set_field", "field": "fooled", "value": ["[[Aria]]", "[[Captain Rook]]"]}]),
        ("places/The Gull.md", [{"op": "set_field", "field": "part_of", "value": "[[Saltmarsh Coast]]"}]),
        ("places/The Heron.md", [{"op": "set_field", "field": "part_of", "value": "[[Duchy of Vel]]"}]),
        ("places/The Heron.md", [{"op": "set_field", "field": "part_of", "value": "[[Saltmarsh Coast]]"}]),
        ("routes/Harrow to Greyspire.md", [{"op": "set_field", "field": "status", "value": "collapsed"}]),
        ("characters/Sefa.md", [{"op": "replace_text", "find": "sails between", "replace": "sails back and forth between"}]),
    ]
    for rel, ops_ in edits:
        out = ops.patch_note(rel, ops_)
        assert out.get("ok"), (rel, out)
