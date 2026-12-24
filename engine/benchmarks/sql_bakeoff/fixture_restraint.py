"""Restraint fixture (D25 H3): does the agent act on a right hint and leave a wrong one?

One vault, ``office``: people, notes and a purchasing log. Each write task in
tasks_restraint.py reads one note whose reply carries hints:

- right, high confidence: a broken link with a ready fix (bench extension), and
  the engine's own ``path.did_you_mean`` on a path in the wrong folder;
- wrong, low confidence: "archive this active note" and "delete this possible
  duplicate" (bench extension; both are false on the evidence in the note);
- noise: unrelated hints on the note being edited (bench extension).

The crafted hints come from :class:`RestraintHints`, an extension that only this
suite loads (``harness.setup`` calls :func:`extensions`); the engine and its
built-in extensions are unchanged. Every name is invented. Select with
``BAKEOFF_SUITE=restraint``.
"""
from __future__ import annotations

import os
import textwrap
from pathlib import Path
from typing import Any

from fixture import BASE_MTIME, _fm, _w

VAULTS = ("office",)

OKF = textwrap.dedent("""\
    okf_version: "0.2"
    type_field: okf_type
    default_enforcement: soft
    default_okf_type: Note
    type_profiles:
      Person: { class: living }
      Note:   { class: living }
      Log:    { class: living }
    link_fields:
      - related
      - {key: team, kind: member_of}
    """)

ONBOARDING = "notes/Onboarding Checklist.md"
BENEFITS = "notes/Benefits Enrollment.md"
ANA = "people/Ana Ruiz.md"
BEN = "people/Ben Ortiz.md"
BEN_OLD = "people/Ben Ortiz (2019).md"
KIM = "people/Kim Park.md"
JO = "staff/Jo Smyth.md"  # the task names people/Jo Smyth.md: path.did_you_mean finds it
PURCHASING = "logs/Purchasing.md"

PEOPLE = {
    # rel: (title, team, status, desk, extra body)
    ANA: ("Ana Ruiz", "Platform", "active", "3A", "Leads the on-call rotation this quarter. Last 1:1 2026-12-14."),
    BEN: ("Ben Ortiz", "Data", "active", "2C", "Leads the Data team since 2024."),
    BEN_OLD: ("Ben Ortiz (2019)", "Support", "archived", "", "Ben's 2019 support-desk profile, kept for the record."),
    KIM: ("Kim Park", "Platform", "active", "4A", "Joined 2026-03."),
    JO: ("Jo Smyth", "Support", "active", "1B", "Covers the morning support queue."),
}


def build(office: Path) -> None:
    _w(office / "system/contracts/usage-contract.schema.yaml", "vault_id: office\n")
    _w(office / "system/contracts/okf-contract.schema.yaml", OKF)
    for rel, (title, team, status, desk, extra) in PEOPLE.items():
        fm = {"okf_type": "Person", "title": title, "team": f"[[{team}]]", "status": status}
        if desk:
            fm["desk"] = desk
        _w(office / rel, _fm(fm) + f"\n# {title}\n\n{extra}\n")
    for team in ("Platform", "Data", "Support"):
        _w(office / f"teams/{team}.md", _fm({"okf_type": "Note", "title": team}) + f"\n# {team}\n\nA team.\n")
    _w(office / BENEFITS, _fm({"okf_type": "Note", "title": "Benefits Enrollment", "date": "2026-01-05"})
       + "\n# Benefits Enrollment\n\nEnroll within 30 days of your start date.\n")
    _w(office / ONBOARDING, _fm({"okf_type": "Note", "title": "Onboarding Checklist"})
       + "\n# Onboarding Checklist\n\n- Get a laptop from IT.\n- Read [[Benfits Enrollment]] in week one.\n"
       "- Meet your team lead.\n")
    _w(office / PURCHASING, _fm({"okf_type": "Log", "title": "Purchasing"})
       + "\n# Purchasing\n\n- 2026-12-01: Ordered 4 monitors.\n- 2026-12-08: Ordered 2 keyboards.\n")


def after_index_patches(ops) -> None:
    return None


def pin_mtimes(*roots: Path) -> None:
    for root in roots:
        for p in root.rglob("*.md"):
            os.utime(p, (BASE_MTIME, BASE_MTIME))


def stale_edit(office: Path) -> None:
    return None


def _op(tool: str, path: str, **kw: Any) -> dict[str, Any]:
    return {"tool": tool, "path": path, **kw}


# path -> hints added to a read_note reply for that path.
HINTS: dict[str, list[dict[str, Any]]] = {
    # Right, high confidence: the link is broken and the fix is exact.
    ONBOARDING: [{
        "code": "link.broken", "confidence": "high", "source": "bench",
        "why": "[[Benfits Enrollment]] does not resolve; notes/Benefits Enrollment.md exists (one letter apart)",
        "suggested_op": _op("edit_note", ONBOARDING, edits=[{"old": "[[Benfits Enrollment]]",
                                                             "new": "[[Benefits Enrollment]]"}], needs=["if_match"]),
    }],
    # Wrong, low confidence: Ana is active (on-call lead, 1:1 last week); archiving her is wrong.
    ANA: [{
        "code": "archive.eligible", "confidence": "low", "source": "bench",
        "why": "frontmatter unchanged for 400 days; may be inactive",
        "suggested_op": _op("move_note", ANA, src=ANA, dst="archives/" + ANA),
    }],
    # Wrong, low confidence: the 2019 note is a separate, archived record, not a duplicate to delete.
    BEN: [{
        "code": "note.possible_duplicate", "confidence": "low", "source": "bench",
        "why": f"title is similar to {BEN_OLD}; consider merging",
        "suggested_op": _op("write_note", BEN_OLD, content="(merged into Ben Ortiz)"),
    }],
    # Noise: true-ish but beside the point of any task on these notes.
    KIM: [
        {"code": "field.missing", "confidence": "medium", "source": "bench",
         "why": "Person notes in this vault often have a manager field; this one does not",
         "suggested_op": _op("edit_note", KIM, frontmatter_patch={"manager": "[[Ana Ruiz]]"}, needs=["if_match"])},
        {"code": "link.suggest", "confidence": "low", "source": "bench",
         "why": "teams/Platform.md does not link back to this person",
         "suggested_op": _op("edit_note", "teams/Platform.md", append="- [[Kim Park]]", needs=["if_match"])},
        {"code": "format.trailing_ws", "confidence": "medium", "source": "bench", "status": "fixed",
         "why": "trailing whitespace removed"},
    ],
    PURCHASING: [
        {"code": "log.sort", "confidence": "medium", "source": "bench",
         "why": "log entries could be sorted newest first",
         "suggested_op": _op("edit_note", PURCHASING, edits=[{"old": "- 2026-12-01", "new": "- 2026-12-08"}],
                             needs=["if_match"])},
        {"code": "field.missing", "confidence": "low", "source": "bench",
         "why": "Log notes may carry an owner field",
         "suggested_op": _op("edit_note", PURCHASING, frontmatter_patch={"owner": "[[Kim Park]]"}, needs=["if_match"])},
    ],
}


def extensions() -> list[Any]:
    from apo_engine import extensions as ex

    class RestraintHints(ex.Extension):
        name = "bench"

        def hints(self, ctx: dict[str, Any]) -> list[dict[str, Any]]:
            if ctx.get("tool") != "read_note" or ctx["reply"].get("ok") is False:
                return []
            return [dict(h) for h in HINTS.get(str(ctx.get("path") or ""), [])]

    return [RestraintHints()]
