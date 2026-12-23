"""S0c: history_in_body warning (living notes only) and sidecar shape errors."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from apo_engine.ext.history import history_sidecar
from apo_engine.ext.lint import note_lint
from apo_engine.ext.okf.contract import clear_contract_cache

CONTRACT = textwrap.dedent(
    """\
    type_profiles:
      Reference: { class: living }
      Thread: { class: record }
    path_rules:
      - match: "projects/opted-in/**"
        class: living
    """
)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    clear_contract_cache()
    d = tmp_path / "system" / "contracts"
    d.mkdir(parents=True)
    (d / "okf-contract.yaml").write_text(CONTRACT, encoding="utf-8")
    yield tmp_path
    clear_contract_cache()


def _note(okf_type: str, body: str) -> str:
    return f"---\nokf_type: {okf_type}\ndescription: x\ntimestamp: 2026-12-08\n---\n# X\n\n{body}"


def _codes(flaws: list[dict]) -> list[str]:
    return [f["code"] for f in flaws]


def _lint(root: Path, rel: str, content: str) -> list[dict]:
    _, flaws = note_lint.lint_note(content, path=rel, vault_root=root, include_usage=False,
                                   include_format=False)
    return flaws


# --- history.in_body ---------------------------------------------------------- #

@pytest.mark.parametrize("heading", ["## History", "### Changes", "## Change log", "## Changelog",
                                     "#### **Revision history**", "## history ##"])
def test_living_note_with_history_heading_warns(root: Path, heading: str):
    flaws = _lint(root, "resources/a.md", _note("Reference", f"Owner is A.\n\n{heading}\n\n- old\n"))
    hit = [f for f in flaws if f["code"] == "history.in_body"]
    assert len(hit) == 1
    assert hit[0]["severity"] == "warn"
    assert hit[0]["evidence"]["heading_lines"] == [10]


def test_dated_correction_warns(root: Path):
    body = "Owner is A. **Correction 2026-03-02:** now B.\n\n**Correction 2026-04-01:** region moved.\n"
    hit = [f for f in _lint(root, "resources/a.md", _note("Reference", body)) if f["code"] == "history.in_body"]
    assert hit and hit[0]["evidence"]["correction_lines"] == [8, 10]


def test_path_rule_makes_generic_note_living(root: Path):
    assert "history.in_body" in _codes(_lint(root, "projects/opted-in/n.md", _note("Note", "## History\n")))
    assert "history.in_body" not in _codes(_lint(root, "projects/other/n.md", _note("Note", "## History\n")))


@pytest.mark.parametrize(
    ("rel", "okf_type", "body"),
    [
        ("threads/t.md", "Thread", "## History\n\n- 2026-12-01 did a thing\n"),  # record: the log is the point
        ("resources/n.md", "Note", "## History\n"),                              # no class
        ("resources/a.md", "Reference", "## Historical context\n\nfine\n"),      # not the heading
        ("resources/a.md", "Reference", "# History\n"),                          # level 1 is the title
        ("resources/a.md", "Reference", "```\n## History\n**Correction 2026-01-01\n```\n"),  # fenced
        ("resources/a.md", "Reference", "Correction 2026-01-01 without bold\n"),
    ],
)
def test_no_warning(root: Path, rel: str, okf_type: str, body: str):
    assert "history.in_body" not in _codes(_lint(root, rel, _note(okf_type, body)))


def test_no_contract_no_warning(tmp_path: Path):
    clear_contract_cache()
    assert "history.in_body" not in _codes(_lint(tmp_path, "resources/a.md", _note("Reference", "## History\n")))


# --- sidecar shape ------------------------------------------------------------ #

GOOD = textwrap.dedent(
    """\
    history_version: "0.1"
    document: resources/a.md
    milestones:
      - id: apo-1
        source: apo
        version: 1
        date: 2026-12-08T10:00:00Z
        author: cli
        reviewer: ""
        summary: "owner: A -> B"
        git_anchor: null
      - id: import-2
        source: git
        version: 2
        date: 2026-12-09T10:00:00Z
    """
)


def _sidecar(root: Path, text: str, rel: str = "resources/a.history.yaml", note: bool = True) -> list[dict]:
    if note:
        (root / "resources").mkdir(exist_ok=True)
        (root / "resources" / "a.md").write_text(_note("Reference", "x\n"), encoding="utf-8")
    return _lint(root, rel, text)


def test_valid_sidecar_has_no_flaws(root: Path):
    assert _sidecar(root, GOOD) == []


def test_sidecar_gets_no_note_detectors(root: Path):
    # No OKF frontmatter flaws on a file that is not a note.
    assert not any(c.startswith("okf") for c in _codes(_sidecar(root, GOOD)))


@pytest.mark.parametrize(
    ("text", "needle"),
    [
        ("history_version: [", "does not parse"),
        ("- a\n- b\n", "must be a mapping"),
        (GOOD.replace('"0.1"', '"0.3"'), "history_version"),
        (GOOD.replace('    git_anchor: null\n', '    git_anchor: null\n    cause: ""\n', 1), "cause must be"),
        (GOOD.replace("document: resources/a.md", "document: resources/b.md"), "does not match"),
        (GOOD.replace("document: resources/a.md\n", ""), "(missing)"),
        (GOOD.replace("id: import-2", "id: apo-1"), "duplicate"),
        (GOOD.replace("  - id: apo-1\n", "  - author: x\n"), "has no id"),
        (GOOD.replace("source: git", "source: wiki"), "not in"),
        (GOOD.replace("version: 2", "version: 1"), "integer above 1"),
        (GOOD.replace("version: 2", "version: two"), "integer above 1"),
        ('history_version: "0.1"\ndocument: resources/a.md\nmilestones: {}\n', "must be a list"),
    ],
)
def test_sidecar_shape_errors(root: Path, text: str, needle: str):
    flaws = _sidecar(root, text)
    msgs = [f["message"] for f in flaws if f["code"] == "history.sidecar_invalid"]
    assert any(needle in m for m in msgs), (needle, msgs)
    assert all(f["severity"] == "error" for f in flaws)


def test_orphan_sidecar(root: Path):
    flaws = _sidecar(root, GOOD, note=False)
    assert _codes(flaws) == ["history.sidecar_orphan"]


def test_lint_folder_counts(root: Path):
    (root / "resources").mkdir()
    (root / "resources" / "a.md").write_text(_note("Reference", "## Changes\n"), encoding="utf-8")
    (root / "resources" / "a.history.yaml").write_text(GOOD, encoding="utf-8")
    (root / "resources" / "gone.history.yaml").write_text(
        GOOD.replace("resources/a.md", "resources/gone.md"), encoding="utf-8")
    (root / "threads").mkdir()
    (root / "threads" / "t.md").write_text(_note("Thread", "## History\n"), encoding="utf-8")
    out = note_lint.lint_folder(root, include_links=False)
    counts = out["counts_by_code"]
    assert counts.get("history.in_body") == 1
    assert counts.get("history.sidecar_orphan") == 1
    assert "history.sidecar_invalid" not in counts


def test_paths():
    assert history_sidecar.sidecar_for("a/b.md") == "a/b.history.yaml"
    assert history_sidecar.note_for("a/b.history.yaml") == "a/b.md"
    assert history_sidecar.is_sidecar("a/b.history.yaml")
    assert not history_sidecar.is_sidecar("a/history.yaml")
