"""Seeded filler notes for ``BAKEOFF_SCALE=N``: noise that must not change any task's ground truth.

Every name, word and tag is invented. Filler lives under ``filler/`` in the suite's default vault and:

- uses only the types ``Note`` and ``Event`` and no ``status``/``location``/``faction``/``level``/``date`` keys;
- links only to other filler notes (frontmatter ``related`` and body wikilinks), so no link dangles;
- uses a vocabulary that avoids every word a task searches for;
- gets an empty history sidecar on about one note in eight (the milestones walk reads it, no row results).
"""
from __future__ import annotations

import random
from pathlib import Path

SEED = 20261216
FIRST = ["Brindle", "Quillon", "Tamsin", "Orrel", "Fenwick", "Maribeth", "Sorrel", "Pellam", "Wystan", "Ilvane",
         "Corvin", "Dunmere", "Eskerly", "Halbard", "Juniper", "Kestrin", "Lorimer", "Nevin", "Ottoline", "Prewitt"]
SECOND = ["Almanac", "Tallow", "Ledger", "Orchard", "Kettle", "Weir", "Cairn", "Bobbin", "Thimble", "Cobble",
          "Larder", "Sundial", "Trellis", "Whetstone", "Dovecote", "Loom", "Quarry", "Spindle", "Granary", "Belfry"]
WORDS = ("amber basket candle cistern cobbler copper cradle dapple ember fennel garnet hamper ivory jasmine "
         "kindle lattice marrow nettle ochre parcel quilt russet saddle thistle umber velvet willow yarrow "
         "zephyr barley clover drizzle meadow pebble ribbon tinder").split()
TAGS = [f"filler-{c}" for c in "abcdef"]
KINDS = ("Note", "Note", "Note", "Note", "Event")  # 80% Note, 20% Event
PER_DIR = 200


def _name(i: int) -> str:
    rnd = random.Random(SEED * 1_000_003 + i)
    return f"{rnd.choice(FIRST)} {rnd.choice(SECOND)} {i:05d}"


def add_filler(root: Path, n: int) -> int:
    """Write ``n`` filler notes under ``root/filler``; returns the number of sidecars written."""
    sidecars = 0
    for i in range(n):
        rnd = random.Random(SEED + i)
        name = _name(i)
        kind = rnd.choice(KINDS)
        fm = [f"okf_type: {kind}", f"title: {name}", f"topic: {rnd.choice(WORDS)}", f"batch: {i // 100}"]
        if rnd.random() < 0.6:
            fm.append("tags: [" + ", ".join(rnd.sample(TAGS, rnd.randint(1, 3))) + "]")
        links = [j for j in (rnd.randrange(n) for _ in range(rnd.randint(0, 3))) if j != i]
        if links and rnd.random() < 0.5:
            fm.append(f'related: "[[{_name(links[0])}]]"')
        body = " ".join(" ".join(rnd.choice(WORDS) for _ in range(rnd.randint(6, 12))).capitalize() + "."
                        for _ in range(rnd.randint(2, 4)))
        if links:
            body += "\n\nSee also " + ", ".join(f"[[{_name(j)}]]" for j in links) + "."
        rel = f"filler/{i // PER_DIR:03d}/{name}.md"
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("---\n" + "\n".join(fm) + f"\n---\n\n# {name}\n\n{body}\n", encoding="utf-8")
        if i % 8 == 0:
            p.with_suffix(".history.yaml").write_text(
                f'history_version: "0.1"\ndocument: {rel}\nmilestones: []\n', encoding="utf-8")
            sidecars += 1
    return sidecars
