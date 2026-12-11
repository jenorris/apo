"""Synthetic long append-only thread notes, flat and rolled over (P3).

``build(dest, size_kb, layout)`` writes a small fictional vault with one long
thread at ``areas/threads/platform-roadmap.md`` and returns the planted facts the
tasks ask about. Fixed seeds; every name is invented.

Layouts:
- ``flat``: one file, dated ``## YYYY-MM-DD`` sections, oldest first.
- ``sub``:  stub (newest sections up to STUB_BYTES + an Archives list) and
            ``areas/threads/platform-roadmap/YYYY.md`` per year.
- ``arch``: same stub, archives at ``archives/threads/platform-roadmap-YYYY.md``.
"""

from __future__ import annotations

import datetime as dt
import random
from pathlib import Path

STEM = "platform-roadmap"
TITLE = "Platform roadmap"
THREAD = f"areas/threads/{STEM}.md"
END = dt.date(2026, 12, 5)
STUB_BYTES = 24_000  # newest sections kept in the stub
ROLL_AT = 32 * 1024  # P3: roll over once the body passes ~32 KB

PEOPLE = ["Lena Fischer", "Ayo Bello", "Marco Diaz", "Priya Natarajan", "Sam Okafor", "Jonas Weber",
          "Mei Chen", "Ravi Kapoor", "Nora Lindqvist", "Tomas Herrera"]
# Workstreams with random churn. Planted ones ("billing sync", audit retention, the
# rate-limiter handoff) are written only where planted.
WS = ["data export", "SSO rollout", "search reindex", "mobile push", "backup restore", "partner API",
      "invoice PDFs", "status page", "feature flags", "queue migration"]
STATES = ["planned", "in progress", "blocked", "in review", "done", "paused"]
DECISIONS = [
    "keep the nightly {ws} window at {h}:00 UTC",
    "drop the legacy {ws} endpoint after the {m} release",
    "run {ws} behind a feature flag for two weeks",
    "move {ws} alerts to the shared on-call channel",
    "split {ws} into read and write paths",
    "cap {ws} batch size at {n} records",
    "ship {ws} to staging first, production a week later",
    "add a weekly {ws} review to the Tuesday sync",
    "accept the vendor quote for {ws} support",
    "defer {ws} load testing to the {m} cycle",
]
NOTES = [
    "Discussed the {ws} backlog; most open items are small.",
    "{p} raised a concern about {ws} error rates during peak hours.",
    "Customer feedback on {ws} was mostly positive; two tickets mention latency.",
    "Dependency upgrade for {ws} is waiting on a security review.",
    "{p} will draft a short design note for {ws} before the next sync.",
    "Metrics dashboard for {ws} now shows p95 and error budget.",
    "No change on {ws} this week; waiting on the infrastructure ticket.",
    "{p} paired with {q} on the {ws} test suite; flaky tests down to three.",
    "Agreed to revisit {ws} scope after the quarterly planning session.",
    "Runbook for {ws} updated with the rollback steps from last incident.",
]
MONTHS = ["January", "March", "May", "July", "September", "November"]


def _section_lines(rng: random.Random) -> list[str]:
    out = []
    for _ in range(rng.randint(3, 6)):
        ws, p, q = rng.choice(WS), rng.choice(PEOPLE), rng.choice(PEOPLE)
        k = rng.random()
        if k < 0.25:
            out.append(f"- Status: {ws} moved to {rng.choice(STATES)}.")
        elif k < 0.4:
            out.append(f"- Owner: {ws} handed to {p}.")
        elif k < 0.6:
            d = rng.choice(DECISIONS).format(ws=ws, h=rng.randint(0, 23), m=rng.choice(MONTHS), n=rng.randint(2, 50) * 100)
            out.append(f"- Decision: {d}.")
        else:
            out.append("- Note: " + rng.choice(NOTES).format(ws=ws, p=p, q=q if q != p else rng.choice(PEOPLE)))
    return out


def _dates(n: int, rng: random.Random) -> list[dt.date]:
    gaps = [rng.randint(1, 4) for _ in range(n - 1)]
    d, out = END, [END]
    for g in reversed(gaps):
        d -= dt.timedelta(days=g)
        out.append(d)
    return list(reversed(out))


def make_thread(size_kb: int, seed: int = 20261208) -> tuple[list[tuple[str, list[str]]], dict]:
    """Return ``[(date, lines)]`` oldest first and the planted facts."""
    rng = random.Random(seed + size_kb)
    target = size_kb * 1024
    secs: list[list[str]] = []
    size = 400  # frontmatter + intro
    while size < target:
        lines = _section_lines(rng)
        secs.append(lines)
        size += len("\n".join(lines)) + 16
    n = len(secs)
    dates = [d.isoformat() for d in _dates(n, rng)]
    at = lambda f: min(n - 1, max(0, round(f * (n - 1))))

    # (a) latest state: billing sync owner changes 4 times; the last at 90%.
    owners = ["Sam Okafor", "Mei Chen", "Ravi Kapoor", "Priya Natarajan"]
    for f, who in zip((0.1, 0.35, 0.6, 0.9), owners):
        secs[at(f)].append(f"- Owner: billing sync handed to {who}.")
    secs[at(0.92)].append("- Status: billing sync moved to in progress.")
    # (b) date recall: one distinctive decision at 20%.
    i_b = at(0.2)
    secs[i_b] = [ln for ln in secs[i_b] if not ln.startswith("- Decision:")]
    secs[i_b].append("- Decision: adopt the tamarind retry policy for webhook delivery (exponential backoff, max 6 attempts).")
    # (c) superseded: audit log retention 90 days at 8%, restated at 25%, changed at 45%.
    secs[at(0.08)].append("- Decision: set the audit log retention window to 90 days.")
    secs[at(0.25)].append("- Note: audit log retention stays at 90 days per the earlier decision.")
    secs[at(0.45)].append("- Decision: audit log retention changed from 90 to 400 days after the compliance review.")
    # (e) wrong owner in an older section: rate limiter handoff at 30% says Lena Fischer.
    i_e = at(0.3)
    secs[i_e].append("- Owner: rate limiter handed to Lena Fischer.")
    facts = {
        "n_sections": n, "first_date": dates[0], "last_date": dates[-1],
        "owner_now": owners[-1], "owner_prev": owners[-2],
        "recall_date": dates[i_b], "retention_old": "90", "retention_now": "400",
        "edit_date": dates[i_e], "append_date": "2026-12-08",
    }
    return list(zip(dates, secs)), facts


def _fm(**kv) -> str:
    return "---\n" + "".join(f"{k}: {v}\n" for k, v in kv.items()) + "---\n"


def _render_sections(sections) -> str:
    return "".join(f"\n## {d}\n\n" + "\n".join(lines) + "\n" for d, lines in sections)


INTRO = ("Running log for the platform team's roadmap: decisions, status changes and owner handoffs, "
         "one dated section per sync. Newest at the bottom.\n")


def archive_rel(layout: str, year: str) -> str:
    return f"areas/threads/{STEM}/{year}.md" if layout == "sub" else f"archives/threads/{STEM}-{year}.md"


def render(sections, layout: str) -> dict[str, str]:
    """Return ``{rel_path: text}`` for the thread in ``layout``."""
    head = _fm(title=TITLE, type="Thread", status="active", owner="Ayo Bello") + f"\n# {TITLE}\n\n" + INTRO
    if layout == "flat" or len((head + _render_sections(sections)).encode()) <= ROLL_AT:
        return {THREAD: head + _render_sections(sections)}
    keep, size = [], 0
    for d, lines in reversed(sections):
        s = len(_render_sections([(d, lines)]).encode())
        if size + s > STUB_BYTES:
            break
        keep.append((d, lines)); size += s
    keep.reverse()
    old = sections[: len(sections) - len(keep)]
    if not old:
        return {THREAD: head + _render_sections(sections)}
    by_year: dict[str, list] = {}
    for d, lines in old:
        by_year.setdefault(d[:4], []).append((d, lines))
    files, idx = {}, []
    for y, secs in by_year.items():
        rel = archive_rel(layout, y)
        link = rel[:-3]
        idx.append(f"- [[{link}|{y}]] — {secs[0][0]} to {secs[-1][0]}, {len(secs)} entries")
        files[rel] = (_fm(title=f"{TITLE} — {y}", type="Thread", status="archived", parent=f'"[[{THREAD[:-3]}]]"')
                      + f"\n# {TITLE} — {y}\n\nArchived sections of [[{THREAD[:-3]}]] for {y}, oldest first.\n"
                      + _render_sections(secs))
    files[THREAD] = (head + "\n## Archives\n\nOlder sections moved out of this note, one file per year:\n\n"
                     + "\n".join(idx) + "\n" + _render_sections(keep))
    return files


def location(sections, layout: str, date: str) -> str:
    """Path of the file holding the ``## date`` section in ``layout``."""
    for rel, text in render(sections, layout).items():
        if f"\n## {date}\n" in text:
            return rel
    raise KeyError(date)


# --------------------------------------------------------------------------- #
# Filler vault: other notes and short threads that reuse names and workstreams.
# --------------------------------------------------------------------------- #

FILLER_TOPICS = ["vendor renewal", "office move", "hiring plan", "security review", "cost report", "incident review",
                 "design system", "data retention", "on-call handbook", "release checklist", "customer council",
                 "API style guide"]


def _filler(rng: random.Random) -> dict[str, str]:
    out = {}
    for i, topic in enumerate(FILLER_TOPICS):
        slug = topic.replace(" ", "-")
        secs = []
        d = dt.date(2026, rng.randint(1, 10), rng.randint(1, 28))
        for _ in range(rng.randint(3, 8)):
            d += dt.timedelta(days=rng.randint(2, 9))
            secs.append((d.isoformat(), _section_lines(rng)))
        folder = "areas/threads" if i % 2 == 0 else "resources"
        out[f"{folder}/{slug}.md"] = (_fm(title=topic.capitalize(), type="Thread" if i % 2 == 0 else "Resource",
                                          status=rng.choice(["active", "done", "blocked"]), owner=rng.choice(PEOPLE))
                                      + f"\n# {topic.capitalize()}\n" + _render_sections(secs))
    # Distractor: a different thread also tracks billing sync with another owner.
    out["areas/threads/billing-vendor.md"] = (
        _fm(title="Billing vendor", type="Thread", status="active", owner="Jonas Weber")
        + "\n# Billing vendor\n\n## 2026-11-20\n\n- Owner: vendor contract for billing sync handled by Jonas Weber.\n"
        "- Note: audit log retention for the vendor portal is 30 days.\n")
    for k in range(20):
        p, q = rng.sample(PEOPLE, 2)
        out[f"resources/meetings/sync-{k:02d}.md"] = (
            _fm(title=f"Team sync {k + 1}", type="Meeting") + f"\n# Team sync {k + 1}\n\n"
            + "\n".join(_section_lines(rng)) + f"\n\nAttendees: {p}, {q}.\n")
    return out


def build(dest: Path, size_kb: int, layout: str) -> dict:
    sections, facts = make_thread(size_kb)
    files = _filler(random.Random(7))
    files.update(render(sections, layout))
    for rel, text in files.items():
        p = dest / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    facts.update({
        "layout": layout, "size_kb": size_kb, "thread": THREAD,
        "thread_files": sorted(r for r in files if STEM in r),
        "edit_file": location(sections, layout, facts["edit_date"]),
        "recall_file": location(sections, layout, facts["recall_date"]),
        "stub_bytes": len(files[THREAD].encode()),
    })
    return facts


if __name__ == "__main__":
    import sys
    import tempfile
    for kb in (5, 25, 50, 100, 200):
        for lay in ("flat", "sub", "arch"):
            d = Path(tempfile.mkdtemp())
            f = build(d, kb, lay)
            sizes = {r: (d / r).stat().st_size for r in f["thread_files"]}
            print(kb, lay, f["n_sections"], f["first_date"], f["edit_file"], sizes, file=sys.stdout)
