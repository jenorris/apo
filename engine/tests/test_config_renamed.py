"""1.0 reads only the canonical environment names; pre-1.0 APO_* names fail loudly."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from apo_engine import config

_ENGINE_ROOT = Path(__file__).resolve().parents[1]


def test_canonical_name_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APO_RUNTIME_COLLECTION", "desk")
    monkeypatch.delenv("APO_COLLECTION", raising=False)
    assert config.env_renamed("APO_RUNTIME_COLLECTION", "APO_COLLECTION", "default") == "desk"


def test_old_apo_name_is_an_error_even_beside_the_new_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APO_RUNTIME_COLLECTION", "desk")
    monkeypatch.setenv("APO_COLLECTION", "desk")
    with pytest.raises(ValueError, match="APO_COLLECTION was renamed APO_RUNTIME_COLLECTION"):
        config.env_renamed("APO_RUNTIME_COLLECTION", "APO_COLLECTION", "default")


def test_generic_old_name_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APO_WATCH_INTERVAL", raising=False)
    monkeypatch.setenv("WATCH_INTERVAL", "99")
    assert config.env_renamed("APO_WATCH_INTERVAL", "WATCH_INTERVAL", "30") == "30"


@pytest.mark.parametrize(
    ("canonical", "old"),
    [
        ("APO_YAML_MAX_CHARS", "APO_MAX_CHARS"),
        ("APO_YAML_OVERLAP", "APO_OVERLAP"),
        ("APO_OKF_CONTRACT", "APO_OKF_PROFILE"),
        ("APO_RUNTIME_COLLECTION", "APO_COLLECTION"),
    ],
)
def test_import_fails_on_an_old_apo_name(canonical: str, old: str) -> None:
    env = os.environ.copy()
    env.pop(canonical, None)
    env[old] = "17"
    proc = subprocess.run(
        [sys.executable, "-c", "import apo_engine.config"],
        cwd=_ENGINE_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    assert f"{old} was renamed {canonical}" in proc.stderr
