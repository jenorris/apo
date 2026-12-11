"""Build the benchmark vault: a fictional company's notes, ~220 files.

Seed notes hold the facts the tasks ask about. Filler notes are generated from a
fixed seed so every run sees the same vault. Nothing here is real data.
"""

from __future__ import annotations

import random
from pathlib import Path

SEED: dict[str, str] = {
    "resources/oncall.md": """---
title: On-call rotation
type: Resource
---

# On-call rotation

## Rotation

| Week | Owner | Backup |
|---|---|---|
| 48 | Lena Fischer | Ayo Bello |
| 49 | Ayo Bello | Marco Diaz |
| 50 | Marco Diaz | Lena Fischer |
| 51 | Lena Fischer | Ayo Bello |

## Escalation

- Infrastructure desk: extension 4410
- Payments team: extension 4417
- Data platform: extension 4423
""",
    "areas/threads/queue-vendor-exit.md": """---
title: Leaving Kestrel MQ
status: done
type: Thread
description: Decision record for the 2025 broker migration.
---

# Leaving Kestrel MQ

We moved off Kestrel in March 2025. The main reason: Kestrel could not keep
per-key message ordering after partition rebalances, so invoices were sequenced
wrongly downstream. Cost was a secondary factor.
""",
    "projects/atlas/atlas.md": """---
title: Atlas
type: Project
status: active
---

# Atlas

Customer portal rebuild.

## Session log

- 2026-12-01 — kicked off schema review
- 2026-12-03 — paired on the login flow

## Risks

- Vendor SDK is unmaintained.
""",
    "areas/threads/vendor-renewal.md": """---
title: Vendor renewal — Tallyho analytics
status: open
owner: Ayo Bello
type: Thread
---

# Vendor renewal — Tallyho analytics

Contract ends in January. Legal has the redlines.
""",
    "areas/threads/launch.md": """---
title: Spring launch
status: open
type: Thread
---

# Spring launch

## Notes

- 2026-12-01 — date pencilled for the week of 2027-03-08
""",
    "areas/threads/old-name.md": """---
title: Billing migration (draft)
status: parked
type: Thread
---

# Billing migration (draft)

Early notes before the project had a name.
""",
    "areas/threads/billing-migration.md": """---
title: Billing migration
status: open
owner: Marco Diaz
type: Thread
---

# Billing migration

Move invoicing from the legacy ledger to the new billing service.
""",
    "areas/people/marco-diaz.md": """---
title: Marco Diaz
type: Person
---

# Marco Diaz

Staff engineer. Leads the Harbor project since 2026-06.
""",
    "projects/harbor/harbor.md": """---
title: Harbor
type: Project
status: active
---

# Harbor

Shipment tracking API. Lead: Marco Diaz.
""",
    "areas/threads/naming.md": """---
title: Naming conventions for webhooks
status: open
type: Thread
---

# Naming conventions for webhooks

Consumers recieve events in order per account. Each consumer must recieve a
signature header. If you do not recieve the header, reject the call.
""",
    "areas/threads/carrier-api-outage.md": """---
title: Carrier API outage follow-up
status: blocked
type: Thread
---

# Carrier API outage follow-up

Waiting on the carrier's incident report. See [[billing-migration]] for the invoice impact.
""",
    "areas/threads/sso-rollout.md": """---
title: SSO rollout for warehouse staff
status: blocked
type: Thread
---

# SSO rollout for warehouse staff

Blocked on the identity provider contract.
""",
    "areas/threads/tax-engine-upgrade.md": """---
title: Tax engine upgrade
status: blocked
type: Thread
---

# Tax engine upgrade

Needs the [[billing-migration]] cut-over first.
""",
    "inbox/meetings/2026-12-02-finance-sync.md": """---
title: Finance sync 2026-12-02
type: Meeting
---

# Finance sync 2026-12-02

Discussed [[billing-migration]] timing and the January close.
""",
}

_WORDS = (
    "pallet route depot manifest carrier freight dock schedule forecast lane customs invoice "
    "warehouse driver fleet audit onboarding dashboard export import retry webhook latency "
    "capacity backlog sprint review budget quarter contract vendor renewal migration index "
    "report alert threshold rollout pilot survey feedback hiring roadmap pricing discount"
).split()
_PEOPLE = ["Lena Fischer", "Ayo Bello", "Priya Natarajan", "Sam Okafor", "Ines Moreau"]
_STATUS = ["open", "done", "parked"]


def _filler(rng: random.Random, kind: str, i: int) -> tuple[str, str]:
    a, b, c = rng.sample(_WORDS, 3)
    title = f"{a.title()} {b} {c} {i}"
    slug = f"{a}-{b}-{c}-{i}"
    body = " ".join(rng.choice(_WORDS) for _ in range(rng.randint(40, 120)))
    owner = rng.choice(_PEOPLE)
    if kind == "thread":
        path = f"areas/threads/{slug}.md"
        fm = f"title: {title}\nstatus: {rng.choice(_STATUS)}\nowner: {owner}\ntype: Thread"
    elif kind == "project":
        path = f"projects/{slug}/{slug}.md"
        fm = f"title: {title}\nstatus: active\ntype: Project"
    elif kind == "resource":
        path = f"resources/{slug}.md"
        fm = f"title: {title}\ntype: Resource"
    else:
        path = f"inbox/meetings/2026-11-{(i % 28) + 1:02d}-{slug}.md"
        fm = f"title: {title}\ntype: Meeting"
    return path, f"---\n{fm}\n---\n\n# {title}\n\n{body.capitalize()}.\n"


def build(dest: Path) -> None:
    """Write the vault into ``dest`` (created; must be empty or absent)."""
    dest.mkdir(parents=True, exist_ok=True)
    rng = random.Random(20261207)
    files = dict(SEED)
    for kind, n in (("thread", 60), ("project", 40), ("resource", 50), ("meeting", 50)):
        for i in range(n):
            path, text = _filler(rng, kind, i)
            files.setdefault(path, text)
    for rel, text in files.items():
        p = dest / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
