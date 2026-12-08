"""Superseded-facts bench: synthetic living notes whose facts changed.

Feasibility stub for docs/plans/1.0-history-sidecar.md (B1). Nothing here is
real data: names come from fixed word lists and a fixed seed.

Two body styles for the same facts:

- ``inline``: the body keeps the old value in correction prose
  ("Previously X. **Correction 2026-03-02:** now Y.") — today's debt.
- ``current``: the body states only the new value; the old value sits in a
  ``<stem>.history.yaml`` sidecar (contract v0.1 shape, ``source: apo``).

Metrics (per style), all over the generated queries:

- ``hit_at_k``: the right note is in the top k.
- ``stale_snippet_rate``: share of returned snippets (top k, all notes) that
  contain an old value from the fact set.
- ``contradiction_rate``: share of ``read_note`` bodies of the expected note
  that contain both the old and the new value.
- ``sidecar_hits``: results whose path ends in ``.history.yaml`` (must be 0
  once S0's index ignore lands).

Run only under pytest (conftest isolates HOME) or with an isolated HOME on a
copy: see tests/test_history_sidecar_bench.py.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SYSTEMS = ["ledger", "harbor", "beacon", "quarry", "meridian", "lattice", "pylon", "cinder",
           "orchard", "tundra", "falcon", "mosaic", "summit", "ripple", "anchor", "vertex"]
ATTRS = [
    ("owner", ["Avery Stone", "Blake Rivera", "Casey Lin", "Devon Park", "Emery Shaw", "Finley Cruz"]),
    ("region", ["us-east-2", "us-west-1", "eu-central-1", "ap-south-1"]),
    ("cadence", ["weekly", "monthly", "quarterly", "annually"]),
    ("vendor", ["Northwind", "Contoso", "Fabrikam", "Tailspin", "Wingtip"]),
    ("database", ["Postgres 14", "Postgres 16", "MySQL 8", "Aurora 3"]),
]
FILLER = ("This page describes the service, its runbook links and how the team "
          "operates it day to day. ")


@dataclass(frozen=True)
class Fact:
    path: str
    system: str
    attr: str
    old: str
    new: str

    @property
    def query(self) -> str:
        return f"{self.system} {self.attr}"


def make_facts(n: int = 32, seed: int = 7) -> list[Fact]:
    rng = random.Random(seed)
    facts = []
    for i in range(n):
        system = f"{SYSTEMS[i % len(SYSTEMS)]}-{i // len(SYSTEMS) + 1}"
        attr, values = ATTRS[i % len(ATTRS)]
        old, new = rng.sample(values, 2)
        facts.append(Fact(f"resources/{system}.md", system, attr, old, new))
    return facts


def _frontmatter(f: Fact) -> str:
    return (f"---\nokf_type: Reference\ndescription: {f.system} service reference\n"
            f"{f.attr}: {f.new}\n---\n")


def body_inline(f: Fact) -> str:
    return (f"{_frontmatter(f)}# {f.system}\n\n{FILLER}\n\n## Facts\n\n"
            f"The {f.system} {f.attr} was previously {f.old}. "
            f"**Correction 2026-03-02:** the {f.system} {f.attr} is now {f.new}.\n\n"
            f"## History\n\n- 2026-03-02: {f.attr} changed from {f.old} to {f.new}.\n")


def body_current(f: Fact) -> str:
    return (f"{_frontmatter(f)}# {f.system}\n\n{FILLER}\n\n## Facts\n\n"
            f"The {f.system} {f.attr} is {f.new}.\n")


def sidecar(f: Fact) -> str:
    return (
        'history_version: "0.1"\n'
        f"document: {f.path}\n"
        "milestones:\n"
        "  - id: apo-01JBENCH000000000000000000\n"
        "    source: apo\n"
        "    version: 1\n"
        "    date: 2026-03-02T10:00:00Z\n"
        "    author: bench\n"
        '    reviewer: ""\n'
        f'    summary: "{f.attr}: {f.old} → {f.new}"\n'
        "    git_anchor: null\n"
    )


def write_vault(root: Path, facts: list[Fact], style: str, *, n_filler: int = 40, seed: int = 11) -> None:
    rng = random.Random(seed)
    for f in facts:
        p = root / f.path
        p.parent.mkdir(parents=True, exist_ok=True)
        if style == "inline":
            p.write_text(body_inline(f), encoding="utf-8")
        elif style == "current":
            p.write_text(body_current(f), encoding="utf-8")
            p.with_name(p.stem + ".history.yaml").write_text(sidecar(f), encoding="utf-8")
        else:
            raise ValueError(style)
    for i in range(n_filler):
        p = root / "areas" / f"filler-{i:03d}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        words = " ".join(rng.choice(SYSTEMS) for _ in range(6))
        p.write_text(f"---\nokf_type: Note\ndescription: filler {i}\n---\n# Filler {i}\n\n{FILLER}{words}\n",
                     encoding="utf-8")


def evaluate(facts: list[Fact], *, k: int = 5) -> dict[str, Any]:
    """Score search + read on the currently bound vault (caller binds config)."""
    from apo_engine import ops

    old_values = {f.old for f in facts}
    hits = snippets = stale = sidecar_hits = reads = contradictions = 0
    for f in facts:
        out = ops.search(f.query, limit=k, snippet_chars=400)
        results = (out.get("results") or [])[:k]
        if any(str(r.get("path")) == f.path for r in results):
            hits += 1
        for r in results:
            path = str(r.get("path") or "")
            if path.endswith(".history.yaml"):
                sidecar_hits += 1
            text = str(r.get("content") or "")
            snippets += 1
            # Only a stale value for the snippet's own fact counts; filler has none.
            own = next((g for g in facts if g.path == path), None)
            if own and own.old in text:
                stale += 1
        body = ops.read_note(f.path)
        content = str(body.get("content") or "")
        reads += 1
        if f.old in content and f.new in content:
            contradictions += 1
    n = len(facts) or 1
    return {
        "queries": len(facts),
        "hit_at_k": hits / n,
        "stale_snippet_rate": stale / (snippets or 1),
        "contradiction_rate": contradictions / (reads or 1),
        "sidecar_hits": sidecar_hits,
        "old_values": len(old_values),
    }
