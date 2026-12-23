"""B4: does quality hold over months? (docs/plans/1.0-history-sidecar.md §5).

Replays the same seeded stream of fact changes on two arms of a synthetic vault:

- ``legacy``: the editor keeps the old value in the body and appends correction prose
  (``**Correction <date>:** …``), as agents do today.
- ``contract``: the editor rewrites the fact in place; the engine stamper records the
  change in the sidecar.

Both arms write through ``ops.patch_note``. Each simulated week: stale-snippet rate
and contradiction rate on the changed facts (B1's metrics), ``history.in_body`` lint
warnings, recoverability (share of note-days whose value changed with a milestone dated that
day whose summary names the end-of-day value; same-day changes fold into one milestone) and
milestones per note. Days are simulated by patching the stamper's clock, so same-day
changes coalesce as they would live.

    HOME=$(mktemp -d) .venv/bin/python benchmarks/history_sidecar/replay.py [--notes 200 --weeks 26]

The CI test (tests/test_history_sidecar_replay.py) runs a small size with a fake embedder.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest import mock

CONTRACT = """\
okf_version: "0.2"
type_field: okf_type
type_profiles:
  Reference: { class: living }
  Thread: { class: record }
"""
VALUES = [f"value-{w}" for w in ("amber", "birch", "cobalt", "dune", "ember", "fjord", "garnet", "heron",
                                 "indigo", "juniper", "kelp", "lumen", "marsh", "nectar", "onyx", "pebble")]
FILLER = "This page describes the service and how the team runs it."


def fake_embed(texts, **kwargs):
    out = []
    for t in texts:
        v = [0.0] * 32
        for tok in re.findall(r"\w+", t.lower()):
            v[int(hashlib.md5(tok.encode()).hexdigest(), 16) % 32] += 1.0
        n = sum(x * x for x in v) ** 0.5 or 1.0
        out.append([x / n for x in v])
    return out


def _note(i: int, value: str) -> str:
    return (f"---\nokf_type: Reference\ndescription: system {i}\nsetting: {value}\n---\n# system-{i}\n\n"
            f"{FILLER}\n\n## Facts\n\nThe system-{i} setting is {value}.\n")


def _thread(i: int) -> str:
    return f"---\nokf_type: Thread\ndescription: thread {i}\n---\n# thread {i}\n\n## Log\n\n- opened\n"


def stream(notes: int, weeks: int, per_day: int, seed: int) -> list[tuple[int, int, str]]:
    """(day, note index, new value) changes, identical for both arms."""
    rng = random.Random(seed)
    return [(d, rng.randrange(notes), rng.choice(VALUES)) for d in range(weeks * 7) for _ in range(per_day)]


def _apply(arm: str, i: int, cur: str, new: str, day: datetime, corrected: bool) -> dict:
    from apo_engine import ops

    rel = f"r/system-{i}.md"
    if arm == "contract":
        return ops.patch_note(rel, [
            {"op": "set_field", "field": "setting", "value": new},
            {"op": "replace_text", "find": f"setting is {cur}.", "replace": f"setting is {new}."},
        ])
    stamp = day.strftime("%Y-%m-%d")
    # The newest statement of the value: the last correction, else the original sentence.
    find = f"setting is now {cur}." if corrected else f"setting is {cur}."
    return ops.patch_note(rel, [
        {"op": "set_field", "field": "setting", "value": new},
        {"op": "replace_text", "find": find,
         "replace": f"{find} **Correction {stamp}:** the system-{i} setting is now {new}."},
    ])


def _utc_day(raw: Any) -> str:
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00")).astimezone(timezone.utc).date().isoformat()
    except ValueError:
        return ""


def _week(root: Path, arm: str, priors: dict[int, set[str]], current: dict[int, str],
          changes: list[tuple[int, str, str]], k: int) -> dict[str, Any]:
    """``changes``: (note, UTC day, end-of-day value) for days that changed the value."""
    from apo_engine import core, ops
    from apo_engine.ext.history import history_sidecar as hs
    from apo_engine.ext.lint import note_lint

    core.index_vault(verbose=False)
    stale = snips = contra = 0
    for i in sorted(priors):
        rel = f"r/system-{i}.md"
        out = ops.search(f"system-{i} setting", limit=k, snippet_chars=400)
        for r in (out.get("results") or [])[:k]:
            if r.get("path") != rel:
                continue
            snips += 1
            text = str(r.get("content") or "")
            if any(f"setting is {p}." in text for p in priors[i] if p != current[i]):
                stale += 1
        body = (root / rel).read_text(encoding="utf-8")
        if current[i] in body and any(p in body for p in priors[i] if p != current[i]):
            contra += 1
    warnings = milestones = 0
    for p in sorted((root / "r").glob("system-*.md")):
        rel = p.relative_to(root).as_posix()
        warnings += len(note_lint.detect_history_in_body(p.read_text(encoding="utf-8"), path=rel, vault_root=root))
        side = root / hs.sidecar_for(rel)
        if side.exists():
            milestones += len(hs.load(side.read_text(encoding="utf-8"), document=rel)["milestones"])
    found = 0
    for i, day, new in changes:
        side = root / hs.sidecar_for(f"r/system-{i}.md")
        doc = hs.load(side.read_text(encoding="utf-8"), document=f"r/system-{i}.md") if side.exists() else None
        if doc and any(_utc_day(m.get("date")) == day and f"\u2192 {new}" in str(m.get("summary") or "")
                       for m in doc["milestones"]):
            found += 1
    return {
        "stale_snippet_rate": round(stale / snips, 4) if snips else 0.0,
        "contradiction_rate": round(contra / len(priors), 4) if priors else 0.0,
        "history_in_body": warnings,
        "recoverability": round(found / len(changes), 4) if changes else 1.0,
        "milestones_per_note": round(milestones / max(1, len(current)), 3),
    }


def run_arm(tmp: Path, arm: str, *, notes: int, threads: int, weeks: int, per_day: int,
            seed: int = 7, k: int = 5) -> list[dict[str, Any]]:
    """Weekly metrics for one arm. Caller patches the embedder (or runs a real one)."""
    from apo_engine import config, core, vaults
    from apo_engine.ext.history import history_stamp
    from apo_engine.ext import okf

    root = tmp / arm / "vault"
    (root / "system/contracts").mkdir(parents=True)
    (root / "system/contracts/okf-contract.yaml").write_text(CONTRACT, encoding="utf-8")
    (root / "r").mkdir()
    (root / "t").mkdir()
    rng = random.Random(seed)
    current = {i: rng.choice(VALUES) for i in range(notes)}
    for i, v in current.items():
        (root / f"r/system-{i}.md").write_text(_note(i, v), encoding="utf-8")
    for j in range(threads):
        (root / f"t/thread-{j}.md").write_text(_thread(j), encoding="utf-8")
    priors: dict[int, set[str]] = {}
    weeks_out = []
    start = datetime(2026, 1, 5, 10, tzinfo=timezone.utc)
    with mock.patch.object(config, "NOTES_ROOT", root), \
            mock.patch.object(config, "INDEX_PATH", tmp / arm / "index.db"), \
            mock.patch.object(config, "COLLECTION", f"b4_{arm}"):
        okf.clear_contract_cache()
        vaults.invalidate_bindings_cache()
        core.index_vault(rebuild=True, verbose=False)
        changes = stream(notes, weeks, per_day, seed + 1)
        recorded: dict[tuple[int, int], list[str]] = {}  # (note, day) -> [start value, end value]
        for w in range(weeks):
            for d, i, new in [c for c in changes if c[0] // 7 == w]:
                if new == current[i]:
                    continue
                day = start + timedelta(days=d)
                with mock.patch.object(history_stamp.hs, "datetime", _Clock(day)):
                    out = _apply(arm, i, current[i], new, day, i in priors)
                if not out.get("ok"):
                    raise RuntimeError(f"{arm} write failed: {out}")
                priors_value = current[i]
                priors.setdefault(i, set()).add(current[i])
                current[i] = new
                recorded.setdefault((i, d), [priors_value, new])[1] = new
            weeks_out.append({"week": w + 1, **_week(root, arm, priors, current,
                                [(i, (start + timedelta(days=d)).date().isoformat(), se[1])
                                 for (i, d), se in recorded.items() if se[0] != se[1]], k)})
        core.writer_close()
        core.reader_close()
        okf.clear_contract_cache()
        vaults.invalidate_bindings_cache()
    return weeks_out


def _Clock(day: datetime) -> type:
    """A ``datetime`` subclass whose ``now()`` is the simulated day (isinstance checks still hold)."""

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return day.astimezone(tz) if tz else day

    return Clock


def gate(legacy: list[dict], contract: list[dict]) -> dict[str, Any]:
    """Plan §5 B4 gate: contract stale <= 0.05 every week, recoverability 100%, 0 warnings.

    "While the legacy arm rises": every changed legacy note keeps its old value in the
    body, so its stale-snippet rate is near 1.0 from the first week and cannot rise.
    What accumulates is the in-body history, so the legacy check is stale > 0.05 every
    week and ``history.in_body`` warnings growing.
    """
    out = {
        "contract_stale_max": max(w["stale_snippet_rate"] for w in contract),
        "contract_recoverability_min": min(w["recoverability"] for w in contract),
        "contract_warnings_max": max(w["history_in_body"] for w in contract),
        "legacy_stale_min": min(w["stale_snippet_rate"] for w in legacy),
        "legacy_warnings": [legacy[0]["history_in_body"], legacy[-1]["history_in_body"]],
    }
    out["pass"] = (out["contract_stale_max"] <= 0.05 and out["contract_recoverability_min"] == 1.0
                   and out["contract_warnings_max"] == 0 and out["legacy_stale_min"] > 0.05
                   and legacy[-1]["history_in_body"] > legacy[0]["history_in_body"])
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--notes", type=int, default=200)
    ap.add_argument("--threads", type=int, default=40)
    ap.add_argument("--weeks", type=int, default=26)
    ap.add_argument("--per-day", type=int, default=3)
    ap.add_argument("--real-embedder", action="store_true", help="use the configured embedder, not the fake one")
    args = ap.parse_args()
    if not os.environ.get("HOME", "").startswith(("/tmp", "/private/tmp", "/var/folders", tempfile.gettempdir())):
        print("refusing: set HOME to a temp dir", file=sys.stderr)
        return 2
    from apo_engine import core

    tmp = Path(tempfile.mkdtemp(prefix="apo-b4-"))
    os.environ["APO_SURFACE"] = "cli"
    patches = [] if args.real_embedder else [
        mock.patch.object(core, "embed", fake_embed),
        mock.patch.object(core, "query_embed", lambda q: fake_embed([q])[0]),
    ]
    for p in patches:
        p.start()
    kw = dict(notes=args.notes, threads=args.threads, weeks=args.weeks, per_day=args.per_day)
    legacy = run_arm(tmp, "legacy", **kw)
    contract = run_arm(tmp, "contract", **kw)
    for p in patches:
        p.stop()
    print(json.dumps({"size": kw, "legacy": legacy, "contract": contract, "gate": gate(legacy, contract)}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
