"""S0a: ``<stem>.history.yaml`` sidecars are never notes, for every reader of the default ignore."""

from __future__ import annotations

from pathlib import Path

import pytest

from apo_engine import content, watch
from apo_engine.ext.okf import okf_cli
from apo_engine.ext.git import git_catalog
from apo_engine.note_format import DEFAULT_YAML_IGNORE, HISTORY_SIDECAR_GLOB

IGNORED = [
    "foo.history.yaml",
    "resources/foo.history.yaml",
    "projects/a/b/c/my-note.history.yaml",
]
KEPT = [
    "history.yaml",             # no stem dot: a note named "history"
    "areas/history.yaml",
    "resources/foo.yaml",
    "resources/foo.md",
    "resources/foo.history.md",
    "resources/foo.history.yml",  # the contract names .yaml only
]


def test_glob_is_in_default_ignore():
    assert HISTORY_SIDECAR_GLOB in DEFAULT_YAML_IGNORE


@pytest.mark.parametrize("reader", ["git_catalog", "okf_cli"])
def test_readers_ignore_sidecars_at_any_depth(tmp_path: Path, reader: str):
    pats = git_catalog._ignore_patterns(tmp_path) if reader == "git_catalog" else okf_cli.ignore_patterns(tmp_path)
    res = content.compile_ignore(pats)
    for rel in IGNORED:
        assert content.is_ignored(rel, res), rel
    for rel in KEPT:
        assert not content.is_ignored(rel, res), rel


def test_watcher_drops_sidecar_events(tmp_path: Path):
    res = content.compile_ignore(okf_cli.ignore_patterns(tmp_path))
    for rel in IGNORED:
        assert watch._event_path_noise(str(tmp_path / rel), tmp_path, res), rel
    assert not watch._event_path_noise(str(tmp_path / "resources/foo.md"), tmp_path, res)
