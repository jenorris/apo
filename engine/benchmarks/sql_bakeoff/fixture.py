"""Two fictional vaults for the SQL read bake-off: ``campaign`` (a tabletop RPG
campaign, after Outbox/apo-rp-vault-test-scenarios.md H8) and ``rules``.

Nothing here is real data. ``build`` writes the files; ``after_index`` makes the
history milestones (real ``patch_note`` writes, so sidecars are engine-stamped),
pins mtimes for the recency tasks, and leaves one disk edit the index has not seen.
"""
from __future__ import annotations

import os
import textwrap
from pathlib import Path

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
      - {key: related, kind: related}
    type_profiles:
      Character:
        class: living
        history_fields: [status, location]
      Place: { class: living }
      Faction: { class: living }
      Route: { class: living }
      Session: { class: record }
    """)

RULES_OKF = textwrap.dedent("""\
    okf_version: "0.2"
    type_field: okf_type
    default_enforcement: soft
    default_okf_type: Rule
    type_profiles:
      Rule: { class: living }
    """)

# name: (faction, status, location, level, tags, body)
CHARS = {
    "Aria": ("Red Hand", "alive", "The Drowned Lantern", 3, ["rogue"],
             "Aria grew up on the docks of [[Harrow]] and still runs errands for the Hand."),
    "Garrick": ("Red Hand", "alive", "The Drowned Lantern", 5, ["fighter"],
                "Garrick owes a gambling debt to Captain Rook and hides it from the Hand."),
    "Brother Aldo": ("Red Hand", "alive", "Greyspire Tower", 7, ["cleric"],
                     "A priest who left [[Harrow]] for the tower.\n\n## Relationships\n\n"
                     "- [[Mira]]: his student; he was her mentor for six years.\n- [[Aria]]: distrusts her."),
    "Mira": ("Red Hand", "alive", "Greyspire Tower", 4, ["wizard"],
             "Mira studies the tower's sealed library."),
    "Tobin": ("Red Hand", "alive", "Harrow", 2, ["fighter"],
              "Tobin borrowed coin from everyone in [[Harrow]]; the debt killed him."),
    "Ilsa": ("Red Hand", "alive", "Harrow", 6, ["spy", "rogue"],
             "Ilsa watches the harbour master for the Hand."),
    "Sefa": ("Silver Wake", "alive", "The Gull", 4, ["sailor"],
             "Sefa sails between [[Harrow]] and [[Saltmarsh]]."),
    "Captain Rook": ("Silver Wake", "alive", "The Gull", 9, ["sailor", "captain"],
                     "Captain of [[The Gull]]. Collects harbour tolls with a smile."),
    "Vex": ("Silver Wake", "dead", "", 5, ["spy"],
            "Vex was found in the harbour after the first session."),
    "Old Nan": ("", "alive", "The Drowned Lantern", 1, ["innkeeper"],
                "Old Nan keeps the inn and sells cursed lantern oil to fools."),
}

PLACES = {
    "Duchy of Vel": ("", "The duchy holds Harrow and the tower."),
    "Harrow": ("Duchy of Vel", "A port town. The Red Hand runs the docks."),
    "The Drowned Lantern": ("Harrow", "An inn on the waterfront."),
    "The Gull": ("Harrow", "A ship moored at Harrow."),
    "Greyspire Tower": ("Duchy of Vel", "A tower a day's walk inland."),
}

ROUTES = {
    "Harrow to Greyspire": ("Harrow", "Greyspire Tower", 6, "open"),
    "Harrow to Vel": ("Harrow", "Duchy of Vel", 10, "closed"),
    "Greyspire to Vel": ("Greyspire Tower", "Duchy of Vel", 4, "open"),
}

SESSIONS = {
    "2026-11-02 Session 1": ("2026-11-02", "The party met [[Aria]] at [[The Drowned Lantern]]. "
                             "[[Brother Aldo]] warned them about the tower. [[Vex]] was seen at the docks."),
    "2026-11-16 Session 2": ("2026-11-16", "The party walked to [[Greyspire Tower]] and met [[Mira]]."),
    "2026-11-30 Session 3": ("2026-11-30", "Back in [[Harrow]], [[Sefa]] and [[Captain Rook]] took the "
                             "party aboard [[The Gull]]."),
}

RULES = {
    "Combat": (["combat"], "Initiative is rolled each round."),
    "Travel": (["travel", "overland"], "Six hours on an open road is one day's march. Closed roads cannot be used."),
    "Conditions": (["combat", "conditions"], "Poisoned creatures roll twice and take the lower result."),
}


def _fm(d: dict) -> str:
    import yaml
    return "---\n" + yaml.safe_dump(d, sort_keys=False, allow_unicode=True) + "---\n"


def _w(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def build(campaign: Path, rules: Path) -> None:
    for root, vid, okf in ((campaign, "campaign", CAMPAIGN_OKF), (rules, "rules", RULES_OKF)):
        _w(root / "system/contracts/usage-contract.schema.yaml", f"vault_id: {vid}\n")
        _w(root / "system/contracts/okf-contract.schema.yaml", okf)
    for name, (fac, status, loc, level, tags, body) in CHARS.items():
        fm = {"okf_type": "Character", "title": name, "status": status, "level": level, "tags": tags}
        if fac:
            fm["faction"] = f"[[{fac}]]"
        if loc:
            fm["location"] = f"[[{loc}]]"
        _w(campaign / f"characters/{name}.md", _fm(fm) + f"\n# {name}\n\n{body}\n")
    for name, (parent, body) in PLACES.items():
        fm = {"okf_type": "Place", "title": name}
        if parent:
            fm["part_of"] = f"[[{parent}]]"
        _w(campaign / f"places/{name}.md", _fm(fm) + f"\n# {name}\n\n{body}\n")
    for fac in ("Red Hand", "Silver Wake"):
        _w(campaign / f"factions/{fac}.md", _fm({"okf_type": "Faction", "title": fac}) + f"\n# {fac}\n\nA faction.\n")
    for name, (a, b, hours, status) in ROUTES.items():
        fm = {"okf_type": "Route", "title": name, "from": f"[[{a}]]", "to": f"[[{b}]]", "hours": hours, "status": status}
        _w(campaign / f"routes/{name}.md", _fm(fm) + f"\n# {name}\n\nA road.\n")
    for name, (date, body) in SESSIONS.items():
        _w(campaign / f"sessions/{name}.md",
           _fm({"okf_type": "Session", "title": name, "date": date}) + f"\n# {name}\n\n{body}\n")
    for name, (tags, body) in RULES.items():
        _w(rules / f"rules/{name}.md", _fm({"okf_type": "Rule", "title": name, "tags": tags}) + f"\n# {name}\n\n{body}\n")


BASE_MTIME = 1798761600.0  # 2027-01-01, fixed; later than any patch
NEWEST = "characters/Ilsa.md"


def after_index_patches(ops) -> None:
    """Engine-stamped milestones (call with the campaign vault bound)."""
    for rel, field, value in (
        ("characters/Brother Aldo.md", "status", "dead"),
        ("characters/Tobin.md", "status", "dead"),
        ("characters/Garrick.md", "location", "[[Harrow]]"),
    ):
        out = ops.patch_note(rel, [{"op": "set_field", "field": field, "value": value}])
        assert out.get("ok"), out


def pin_mtimes(campaign: Path, rules: Path) -> None:
    for root in (campaign, rules):
        for p in root.rglob("*.md"):
            os.utime(p, (BASE_MTIME, BASE_MTIME))
    t = BASE_MTIME + 3600
    os.utime(campaign / NEWEST, (t, t))
    os.utime(rules / "rules/Travel.md", (t, t))


def stale_edit(campaign: Path) -> None:
    """A disk change the index has not seen (no watcher in the bench)."""
    p = campaign / "characters/Mira.md"
    p.write_text(p.read_text(encoding="utf-8").replace("status: alive", "status: dead"), encoding="utf-8")
    t = BASE_MTIME + 7200
    os.utime(p, (t, t))
