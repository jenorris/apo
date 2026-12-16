"""The version strings VERSIONING.md lists must agree (review finding 15)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _grab(rel: str, pattern: str) -> str:
    text = (ROOT / rel).read_text(encoding="utf-8")
    m = re.search(pattern, text, re.MULTILINE)
    assert m, f"no version in {rel}"
    return m.group(1)


def test_version_files_agree() -> None:
    versions = {
        "engine/pyproject.toml": _grab("engine/pyproject.toml", r'^version\s*=\s*"([^"]+)"'),
        "engine/src/apo_engine/__init__.py": _grab("engine/src/apo_engine/__init__.py", r'^__version__\s*=\s*"([^"]+)"'),
        "cli/apo.py": _grab("cli/apo.py", r'^VERSION\s*=\s*"([^"]+)"'),
        "engine/uv.lock": _grab("engine/uv.lock", r'^name = "apo-engine"\nversion = "([^"]+)"'),
    }
    assert len(set(versions.values())) == 1, versions
