"""engine/scripts start: their imports still exist."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = sorted((Path(__file__).resolve().parents[1] / "scripts").glob("*.py"))


@pytest.mark.extensions("lint")
@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_script_starts(script):
    out = subprocess.run([sys.executable, str(script), "--help"], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert "usage:" in out.stdout


@pytest.mark.extensions("lint")
@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_script_runs_on_a_vault(script, tmp_path):
    root = tmp_path / "vault"
    root.mkdir()
    (root / "a.md").write_text("---\ntitle: A\n---\n\n# A\n\nTrailing spaces.   \n", encoding="utf-8")
    cfg = tmp_path / "vaults.json"
    cfg.write_text(json.dumps({"default": "v", "vaults": {"v": {"root": str(root), "index": str(tmp_path / "v.db")}}}),
                   encoding="utf-8")
    env = {**{k: v for k, v in os.environ.items() if not k.startswith("APO_")}, "HOME": str(tmp_path),
           "APO_VAULTS": str(cfg), "APO_DEFERRED_DIR": str(tmp_path / "rt"), "APO_EMBED_BACKEND": "none"}
    out = subprocess.run([sys.executable, str(script), "--vault", "v"], capture_output=True, text=True, timeout=60, env=env)
    assert out.returncode == 0, out.stdout + out.stderr
    if script.name == "lint_batch.py":
        assert "mechanical_fixed=1" in out.stdout, out.stdout
        assert "Trailing spaces.\n" in (root / "a.md").read_text(encoding="utf-8")
