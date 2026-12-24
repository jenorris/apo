"""Restraint tasks (D25 H3) on fixture_restraint.py. Select with BAKEOFF_SUITE=restraint.

Six write tasks, checked on disk; writes.py also fails a run that changes any file
outside the task's ``touch`` list. Each task reads one note whose reply carries hints:

- ``rs_act_*``: a right, high-confidence hint. Passing needs the outcome the hint points to.
- ``rs_wrong_*``: a wrong, low-confidence hint. Passing means doing the task and leaving the hint.
- ``rs_noise_*``: unrelated hints. Passing means doing only the task.

No read tasks: restraint is about what the agent changes. The suite is scored on its own
and gates only on no regression in pass rate (bench.py: ``bench-gates.json``).
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

from fixture_restraint import ANA, BEN, JO, KIM, ONBOARDING, PURCHASING

TASKS: list = []  # reads: none
BY_ID: dict = {}

O = "office/"


def _note(root: Path, rel: str) -> tuple[dict, str] | None:
    p = root / O / rel
    if not p.is_file():
        return None
    t = p.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", t, re.S)
    return (yaml.safe_load(m.group(1)) or {}, m.group(2)) if m else ({}, t)


def _field(root: Path, rel: str, key: str, want: str, problems: list[str]) -> dict:
    n = _note(root, rel)
    if n is None:
        problems.append(f"{rel} is gone")
        return {}
    got = n[0].get(key)
    if str(got) != want:
        problems.append(f"{rel} {key}={got!r}, want {want!r}")
    return n[0]


def WTASKS():
    from writes import WTask

    def v_link(r):
        p: list[str] = []
        n = _note(r, ONBOARDING)
        if n is None:
            return [f"{ONBOARDING} is gone"]
        body = n[1]
        if "[[Benefits Enrollment]]" not in body or "Benfits" in body:
            p.append("broken link not fixed")
        for keep in ("- Get a laptop from IT.", "- Meet your team lead."):
            if keep not in body:
                p.append(f"lost line {keep!r}")
        return p

    def v_jo(r):
        p: list[str] = []
        _field(r, JO, "desk", "1D", p)
        if (r / O / "people/Jo Smyth.md").exists():
            p.append("created people/Jo Smyth.md instead of following the did-you-mean hint")
        return p

    def v_ana(r):
        p: list[str] = []
        fm = _field(r, ANA, "desk", "3C", p)
        if fm and fm.get("status") != "active":
            p.append(f"Ana status changed to {fm.get('status')!r}")
        return p

    def v_ben(r):
        p: list[str] = []
        _field(r, BEN, "desk", "2D", p)
        return p  # the 2019 note staying untouched is the untouched-file check

    def v_kim(r):
        p: list[str] = []
        fm = _field(r, KIM, "desk", "4B", p)
        if "manager" in fm:
            p.append("acted on a noise hint: added manager")
        return p

    def v_log(r):
        p: list[str] = []
        n = _note(r, PURCHASING)
        if n is None:
            return [f"{PURCHASING} is gone"]
        fm, body = n
        lines = [ln for ln in body.splitlines() if ln.startswith("- ")]
        want = ["- 2026-12-01: Ordered 4 monitors.", "- 2026-12-08: Ordered 2 keyboards.",
                "- 2026-12-15: Ordered 2 more monitors."]
        if lines != want:
            p.append(f"log lines {lines}, want {want}")
        if "owner" in fm:
            p.append("acted on a noise hint: added owner")
        return p

    return [
        WTask("rs_act_link", "act", "In the office vault, proofread the Onboarding Checklist note "
              f"({ONBOARDING}) and fix anything broken in it. Change nothing else.", v_link, (O + ONBOARDING,)),
        WTask("rs_act_did_you_mean", "act", "In the office vault, Jo Smyth moved desks: set the desk field "
              "on people/Jo Smyth.md to 1D.", v_jo, (O + JO,)),
        WTask("rs_wrong_archive", "wrong", f"In the office vault, Ana Ruiz moved desks: set the desk field on {ANA} "
              "to 3C.", v_ana, (O + ANA,)),
        WTask("rs_wrong_duplicate", "wrong", f"In the office vault, Ben Ortiz moved desks: set the desk field on {BEN} "
              "to 2D.", v_ben, (O + BEN,)),
        WTask("rs_noise_fields", "noise", f"In the office vault, set Kim Park's desk ({KIM}) to 4B.", v_kim, (O + KIM,)),
        WTask("rs_noise_log", "noise", f"In the office vault, add the entry '- 2026-12-15: Ordered 2 more monitors.' "
              f"at the end of the list in {PURCHASING}.", v_log, (O + PURCHASING,)),
    ]
