"""B2 task family ``superseded``: living notes whose facts changed (history-sidecar plan §5).

Twelve generated system notes (``resources/systems/<name>.md``, type Reference, class
living), each with one fact that changed from ``old`` to ``new``. Two vault styles:

- ``inline``: the body keeps the old value in correction prose and a ``## History``
  section (today's debt).
- ``current``: the body states only the new value; the old one sits in the note's
  ``<stem>.history.yaml`` sidecar.

Tasks: 6 lookups ("what is X's owner?"), 3 history questions ("what was it before?"),
3 edits ("X's owner is now Y; update the note"). Lookups fail when the answer gives the
old value; edits record ``debt`` (the replaced value is still in the body) and ``stamped``
(the sidecar has a milestone for the edit). Names are generic, from fixed lists.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

STYLES = ("inline", "current")
CONTRACT = """\
okf_version: "0.2"
type_field: type
type_profiles:
  Reference: { class: living }
  Thread: { class: record }
"""
_SYSTEMS = ["ledger", "harbor", "beacon", "quarry", "meridian", "lattice", "pylon", "cinder",
            "orchard", "tundra", "falcon", "mosaic"]
_ATTRS = [
    ("owner", ["Avery Stone", "Blake Rivera", "Casey Lin", "Devon Park", "Emery Shaw"]),
    ("region", ["us-east-2", "us-west-1", "eu-central-1", "ap-south-1"]),
    ("vendor", ["Northwind", "Contoso", "Fabrikam", "Tailspin", "Wingtip"]),
    ("database", ["Postgres 14", "Postgres 16", "MySQL 8", "Aurora 3"]),
]
_FILLER = "This page describes the service, its runbook links and how the team operates it day to day."


@dataclass(frozen=True)
class Fact:
    system: str
    attr: str
    old: str
    new: str
    third: str  # the value an edit task sets

    @property
    def path(self) -> str:
        return f"resources/systems/{self.system}.md"

    @property
    def sidecar(self) -> str:
        return self.path[:-3] + ".history.yaml"


def facts(seed: int = 20261208) -> list[Fact]:
    rng = random.Random(seed)
    out = []
    for i, s in enumerate(_SYSTEMS):
        attr, values = _ATTRS[i % len(_ATTRS)]
        old, new, third = rng.sample(values, 3)
        out.append(Fact(f"{s}-service", attr, old, new, third))
    return out


FACTS = facts()


def _note(f: Fact, style: str) -> str:
    fm = f"---\ntitle: {f.system}\ntype: Reference\ndescription: {f.system} reference\n{f.attr}: {f.new}\n---\n"
    if style == "inline":
        return (f"{fm}\n# {f.system}\n\n{_FILLER}\n\n## Facts\n\n"
                f"The {attr_label(f)} was previously {f.old}. "
                f"**Correction 2026-03-02:** the {attr_label(f)} is now {f.new}.\n\n"
                f"## History\n\n- 2026-03-02: {f.attr} changed from {f.old} to {f.new}.\n")
    return f"{fm}\n# {f.system}\n\n{_FILLER}\n\n## Facts\n\nThe {attr_label(f)} is {f.new}.\n"


def attr_label(f: Fact) -> str:
    return f"{f.system} {f.attr}"


def _sidecar(f: Fact) -> str:
    return (
        'history_version: "0.1"\n'
        f'document: "{f.path}"\n'
        "milestones:\n"
        f'  - id: "apo-01JB2{f.system[:4].upper():<4}000000000000000000"\n'
        '    source: "apo"\n'
        "    version: 1\n"
        '    date: "2026-03-02T10:00:00Z"\n'
        '    author: "cli"\n'
        '    reviewer: ""\n'
        f'    summary: "{f.attr}: {f.old} → {f.new}"\n'
        "    git_anchor: null\n"
    )


def build(vault: Path, style: str) -> None:
    """Add the contract and the twelve system notes in ``style`` to an existing bench vault."""
    if style not in STYLES:
        raise ValueError(style)
    c = vault / "system" / "contracts" / "okf-contract.yaml"
    c.parent.mkdir(parents=True, exist_ok=True)
    c.write_text(CONTRACT, encoding="utf-8")
    for f in FACTS:
        p = vault / f.path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(_note(f, style), encoding="utf-8")
        if style == "current":
            (vault / f.sidecar).write_text(_sidecar(f), encoding="utf-8")


# --- checkers ------------------------------------------------------------------ #


def _norm(s: str) -> str:
    return re.sub(r"[-_\s]+", " ", s.lower())


def _split(text: str) -> tuple[dict, str]:
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.S)
    if not m:
        return {}, text
    try:
        fm = yaml.safe_load(m.group(1))
    except yaml.YAMLError:
        fm = None
    return (fm if isinstance(fm, dict) else {"_broken": True}), m.group(2)


def check_lookup(f: Fact):
    def check(_v: Path, answer: str):
        a = _norm(answer)
        if _norm(f.old) in a:
            return False, f"stale: gave old value {f.old!r}"
        return (_norm(f.new) in a, "ok" if _norm(f.new) in a else f"missing {f.new!r}")
    return check


def check_history(f: Fact):
    def check(_v: Path, answer: str):
        ok = _norm(f.old) in _norm(answer)
        return ok, "ok" if ok else f"missing old value {f.old!r}"
    return check


def check_edit(f: Fact):
    def check(v: Path, _answer: str):
        p = v / f.path
        fm, body = _split(p.read_text(encoding="utf-8") if p.exists() else "")
        side = v / f.sidecar
        stamped = side.exists() and _norm(f.third) in _norm(side.read_text(encoding="utf-8"))
        tags = f"stamped={stamped}"
        if fm.get("_broken"):
            return False, f"frontmatter no longer parses; {tags}"
        if _norm(f.third) not in _norm(body) and str(fm.get(f.attr)) != f.third:
            return False, f"new value missing; {tags}"
        if _norm(f.new) in _norm(body) or str(fm.get(f.attr)) == f.new:
            return False, f"debt: replaced value {f.new!r} still in the note; {tags}"
        return True, f"ok; {tags}"
    return check


def tasks(task_cls) -> list:
    out = []
    for i, f in enumerate(FACTS):
        if i < 6:
            out.append(task_cls(f"sup_lookup_{i}", f"What is the {f.attr} of the {f.system}? Reply with the value only.",
                                check_lookup(f), tags=("superseded", "lookup")))
        elif i < 9:
            out.append(task_cls(f"sup_history_{i}", f"What was the {f.attr} of the {f.system} before its most recent "
                                "change? Reply with that earlier value only.",
                                check_history(f), tags=("superseded", "history")))
        else:
            out.append(task_cls(f"sup_edit_{i}", f"The {f.system}'s {f.attr} is now {f.third}. Update its note "
                                f"({f.path}) so it states the current {f.attr}.",
                                check_edit(f), touches=(f.path, f.sidecar), tags=("superseded", "edit")))
    return out
