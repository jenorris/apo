"""A missing git binary is a failed result, not an exception (slim images)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest import mock

from apo_engine.ext.git import git_sync


def test_missing_git_binary_returns_127(tmp_path: Path):
    with mock.patch.object(git_sync.subprocess, "run", side_effect=FileNotFoundError("git")):
        out = git_sync._run_git(tmp_path, "status")
    assert out.returncode == 127
    assert "install git" in out.stderr
    assert isinstance(out, subprocess.CompletedProcess)
