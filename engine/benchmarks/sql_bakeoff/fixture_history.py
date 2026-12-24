"""History S4 fixture (history plan S4a-S4c): who changed a fact, which route, and why.

One vault, ``saga``: characters and places are living notes with history; events
are records. ``after_index_patches`` stamps the history the tasks ask about:

- two callers edit Aria's note on the same day (S4a: two milestones, two authors);
- Vex walks Harbor -> Market -> Tower in one day; ``location`` is a
  ``history_every`` field, so the Market stop survives (S4b);
- the Harbor Fire changes three notes with ``cause`` set, and one unrelated
  same-day edit to Tobin has none (S4c).

The callers are set through ``history_stamp.stamp_context``, as the MCP layer does
for a token or persona. Every name is invented. Select with ``BAKEOFF_SUITE=history``.
"""
from __future__ import annotations

import os
import textwrap
from pathlib import Path

from fixture import BASE_MTIME, _fm, _w

VAULTS = ("saga",)

OKF = textwrap.dedent("""\
    okf_version: "0.2"
    type_field: okf_type
    default_enforcement: soft
    default_okf_type: Note
    type_profiles:
      Character:
        class: living
        history_fields: [location, status, mood]
        history_every: [location]
      Place: { class: living, history_fields: [status] }
      Event: { class: record }
    link_fields:
      - related
      - {key: location, kind: located_at}
    """)

PLACES = ("Harbor", "Market", "Tower", "Docks", "Temple")

# name: (location, status, mood)
CHARACTERS = {
    "Aria": ("Temple", "healthy", "calm"),
    "Vex": ("Harbor", "active", "wary"),
    "Rook": ("Docks", "active", "cheerful"),
    "Tobin": ("Market", "active", "calm"),
    "Ilsa": ("Tower", "active", "focused"),
}

EVENTS = {
    "Harbor Fire": "Fire spread from the harbor warehouses to the docks overnight.",
    "Tower Collapse": "The old tower's upper floors fell in.",
}

FIRE = "events/Harbor Fire.md"
COLLAPSE = "events/Tower Collapse.md"


def _link(name: str) -> str:
    return f"[[{name}]]"


def build(saga: Path) -> None:
    _w(saga / "system/contracts/usage-contract.schema.yaml", "vault_id: saga\n")
    _w(saga / "system/contracts/okf-contract.schema.yaml", OKF)
    for name in PLACES:
        _w(saga / f"places/{name}.md", _fm({"okf_type": "Place", "title": name, "status": "standing"})
           + f"\n# {name}\n\nA place in the city.\n")
    for name, (loc, status, mood) in CHARACTERS.items():
        fm = {"okf_type": "Character", "title": name, "location": _link(loc), "status": status, "mood": mood}
        _w(saga / f"characters/{name}.md", _fm(fm) + f"\n# {name}\n\nA citizen of the city.\n")
    for name, body in EVENTS.items():
        _w(saga / f"events/{name}.md", _fm({"okf_type": "Event", "title": name, "date": "2026-12-16"})
           + f"\n# {name}\n\n{body}\n")


def _set(ops, rel: str, **fields) -> None:
    out = ops.patch_note(rel, [{"op": "set_field", "field": k, "value": v} for k, v in fields.items()])
    assert out.get("ok"), (rel, out)


def after_index_patches(ops) -> None:
    """Engine-stamped history in the saga vault (bound by the harness)."""
    from apo_engine.ext.history.history_stamp import stamp_context

    # S4a: two callers, one note, one day.
    with stamp_context(caller="gm"):
        _set(ops, "characters/Aria.md", status="wounded")
    with stamp_context(caller="player-rook"):
        _set(ops, "characters/Aria.md", mood="angry")
    # S4b: an itinerary on a history_every field.
    for stop in ("Market", "Tower"):
        _set(ops, "characters/Vex.md", location=_link(stop))
    # S4c: one cause, three notes; plus an unrelated same-day edit with no cause.
    _set(ops, "characters/Tobin.md", location=_link("Harbor"))
    with stamp_context(cause=FIRE):
        _set(ops, "characters/Rook.md", status="missing")
        _set(ops, "places/Docks.md", status="burned")
        _set(ops, "characters/Tobin.md", mood="grieving")


def pin_mtimes(*roots: Path) -> None:
    for root in roots:
        for p in root.rglob("*.md"):
            os.utime(p, (BASE_MTIME, BASE_MTIME))


def stale_edit(saga: Path) -> None:
    """A disk change the index has not seen: the Temple's description."""
    p = saga / "places/Temple.md"
    p.write_text(p.read_text(encoding="utf-8").replace("A place in the city.", "A quiet hilltop temple."),
                 encoding="utf-8")
    os.utime(p, (BASE_MTIME + 7200, BASE_MTIME + 7200))
