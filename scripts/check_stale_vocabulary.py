#!/usr/bin/env python3
"""Reject retired vocabulary on active surfaces.

Two lists: retired transport/command names (the RPC era), and names the 1.0
surface removed or renamed (UPGRADING D3–D12). Release history files are
allowed to name them; code may name them only where it refuses them.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWLIST = {
    "CHANGELOG.md",
    "docs/local-rpc.md",
    "scripts/check_stale_vocabulary.py",
    "engine/tests/test_stale_vocabulary.py",
}
PATTERNS = (
    re.compile(r"\bRPC\b", re.IGNORECASE),
    re.compile(r"\brpc\.py\b", re.IGNORECASE),
    re.compile(r"\bapo-engine serve\b", re.IGNORECASE),
)

# 1.0 removals and renames. Checked in docs and shipped config text only: engine
# code and tests must keep these names to refuse them or to migrate old data.
RELEASE_ALLOWLIST = ALLOWLIST | {
    "UPGRADING.md",
    "VERSIONING.md",
    "docs/release-1.0.md",
}
RELEASE_DIRS = ("docs/", "cli/README.md", "README.md", "Dockerfile", "engine/README.md")
RELEASE_PATTERNS = (
    re.compile(r"\bAPO_COLLECTION_ROOT\b"),
    re.compile(r"(?<!APO_)\bWATCH_RECONCILE_INTERVAL\b"),
    re.compile(r"`place`|\bop:\s*place\b|\"op\":\s*\"place\""),
    re.compile(r"\bbacklinks\("),  # the `backlinks` SQL table keeps its name
    re.compile(r"\bexpected_mtime\b"),
    re.compile(r"\bmode:\s*git\|mtime\b"),
    re.compile(r"\bAPO_MCP_LIST_ALIASES\b"),
)
SUFFIXES = {".md", ".py", ".go", ".yaml", ".yml", ".toml", ".sh"}
SKIP_DIRS = {".git", ".venv", "__pycache__", "node_modules", "graphify-out"}
# Dated audits and reviews record what was true when written.
RELEASE_SKIP_PREFIXES = ("docs/audits/", "docs/reviews/", "docs/archive/", "docs/plans/")
# A line that says the name is gone is a migration note, not a teaching.
MIGRATION_NOTE = re.compile(r"\b(renamed|removed|refuse[sd]?|ignored|retired|no longer)\b", re.IGNORECASE)


def _release_scope(rel: str) -> bool:
    if rel in RELEASE_ALLOWLIST or rel.startswith(RELEASE_SKIP_PREFIXES):
        return False
    return any(rel == d or rel.startswith(d) for d in RELEASE_DIRS)


def findings() -> list[str]:
    out: list[str] = []
    for path in ROOT.rglob("*"):
        rel = path.relative_to(ROOT).as_posix()
        if not path.is_file() or any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.suffix.lower() not in SUFFIXES and path.name != "Dockerfile":
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        rpc = path.suffix.lower() in SUFFIXES and rel not in ALLOWLIST
        release = _release_scope(rel)
        if not (rpc or release):
            continue
        for number, line in enumerate(text.splitlines(), 1):
            if rpc and any(p.search(line) for p in PATTERNS):
                out.append(f"{rel}:{number}: {line.strip()}")
            elif (release and any(p.search(line) for p in RELEASE_PATTERNS)
                  and not MIGRATION_NOTE.search(line)):
                out.append(f"{rel}:{number}: (removed in 1.0) {line.strip()}")
    return out


def main() -> int:
    stale = findings()
    if stale:
        print("retired active vocabulary found:", file=sys.stderr)
        print("\n".join(stale), file=sys.stderr)
        return 1
    print("stale vocabulary: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
