"""S0b: history-sidecar classes in the OKF contract (type profiles + path rules)."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from apo_engine import type_profiles
from apo_engine.okf.contract import check_contract, clear_contract_cache

CONTRACT = textwrap.dedent(
    """\
    okf_version: "0.1"
    type_profiles:
      Reference:
        class: living
        history_fields: [owner, status]
      Project: { class: living }
      Thread: { class: record }
      Note: {}
    path_rules:
      - match: "projects/opted-in/**"
        class: living
      - match: "projects/opted-in/log/**"
        class: record
      - match: "areas/**"
        enforcement: soft
    """
)


def _note(okf_type: str | None, field: str = "okf_type") -> str:
    fm = f"{field}: {okf_type}\n" if okf_type else ""
    return f"---\n{fm}description: x\n---\n# X\n\nbody\n"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    clear_contract_cache()
    d = tmp_path / "system" / "contracts"
    d.mkdir(parents=True)
    (d / "okf-contract.yaml").write_text(CONTRACT, encoding="utf-8")
    yield tmp_path
    clear_contract_cache()


@pytest.mark.parametrize(
    ("rel", "okf_type", "want"),
    [
        ("resources/a.md", "Reference", "living"),
        ("projects/p/plan.md", "Project", "living"),
        ("threads/t.md", "Thread", "record"),
        ("resources/n.md", "Note", None),            # profile without class
        ("resources/u.md", "Unknown", None),         # no profile
        ("resources/none.md", None, None),           # no type at all
        ("projects/opted-in/n.md", "Note", "living"),  # path rule beats "no class"
        ("projects/opted-in/t.md", "Thread", "living"),  # path rule beats the profile
        ("projects/opted-in/log/x.md", "Note", "living"),  # first matching rule wins
        ("areas/r.md", "Reference", "living"),       # matching rule without class falls through to the type
        ("resources/a.history.yaml", "Reference", None),  # a sidecar is never classed
    ],
)
def test_class_for(root: Path, rel: str, okf_type: str | None, want: str | None):
    assert type_profiles.class_for(root, rel, _note(okf_type)) == want


def test_legacy_type_field_resolves_the_same(root: Path):
    assert type_profiles.class_for(root, "resources/a.md", _note("Reference", field="type")) == "living"


def test_no_contract_means_no_class(tmp_path: Path):
    clear_contract_cache()
    assert type_profiles.class_for(tmp_path, "resources/a.md", _note("Reference")) is None
    assert type_profiles.class_for(None, "resources/a.md", _note("Reference")) is None


def test_history_fields(root: Path):
    assert type_profiles.history_fields(root, _note("Reference")) == ["owner", "status"]
    assert type_profiles.history_fields(root, _note("Project")) is None


def _codes(data: dict) -> list[tuple[str, str]]:
    return [(f["code"], f["field"]) for f in check_contract(data)]


def test_check_contract_accepts_valid_classes():
    import yaml

    assert _codes(yaml.safe_load(CONTRACT)) == []


def test_check_contract_reports_bad_values():
    data = {
        "type_profiles": {
            "Reference": {"class": "alive", "history_fields": "owner"},
            "Thread": {"class": "record", "history_fields": ["owner"]},
            "Broken": "living",
        },
        "path_rules": [{"match": "projects/**", "class": "sometimes"}],
    }
    codes = _codes(data)
    assert ("contract.invalid_value", "type_profiles.Reference.class") in codes
    assert ("contract.invalid_shape", "type_profiles.Reference.history_fields") in codes
    assert ("contract.invalid_value", "type_profiles.Thread.history_fields") in codes
    assert ("contract.invalid_shape", "type_profiles.Broken") in codes
    assert ("contract.invalid_value", "path_rules[0].class") in codes
    # `class` is a known rule key, so no unknown-key finding.
    assert not any(c == "contract.unknown_key" for c, _ in codes)


def test_unknown_class_value_loads_as_no_class(tmp_path: Path):
    clear_contract_cache()
    d = tmp_path / "system" / "contracts"
    d.mkdir(parents=True)
    (d / "okf-contract.yaml").write_text(
        "type_profiles:\n  Reference: {class: alive}\npath_rules:\n  - {match: 'x/**', class: maybe}\n",
        encoding="utf-8",
    )
    assert type_profiles.class_for(tmp_path, "x/a.md", _note("Reference")) is None
    clear_contract_cache()
