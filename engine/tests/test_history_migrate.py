"""S2b: `apo-engine history migrate` — review bundle (dry run), then --apply."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from apo_engine import cli, history_migrate as hm, history_sidecar as hs, okf

CONTRACT = """\
okf_version: "0.2"
type_field: okf_type
default_okf_type: Note
type_profiles:
  Reference: { class: living }
  Thread: { class: record }
"""

LIVING = """---
okf_type: Reference
description: d
---
# Billing

The database is Postgres 16. **Correction 2026-03-02:** the region is us-east-2.

The vendor is ~~Northwind~~ Contoso.

The team previously ran this weekly.

```
## History
- inside a fence: not history
```

## History

- 2026-01-10: database moved from Postgres 14 to Postgres 16.
- 2026-02-01: we decided to keep the vendor.

## Links

- [[other]]
"""

RECORD = "---\nokf_type: Thread\ndescription: t\n---\n# T\n\n## History\n\n- 2026-01-01: opened\n"
CLEAN = "---\nokf_type: Reference\ndescription: c\n---\n# Clean\n\nThe owner is Avery.\n"


@pytest.fixture
def vault(tmp_path: Path) -> Path:
    root = tmp_path / "vault"
    (root / "system/contracts").mkdir(parents=True)
    (root / "system/contracts/okf-contract.yaml").write_text(CONTRACT, encoding="utf-8")
    (root / "r").mkdir()
    (root / "r/billing.md").write_text(LIVING, encoding="utf-8")
    (root / "r/thread.md").write_text(RECORD, encoding="utf-8")
    (root / "r/clean.md").write_text(CLEAN, encoding="utf-8")
    okf.clear_contract_cache()
    yield root
    okf.clear_contract_cache()


def test_propose_moves_history_and_flags_hints(vault):
    (prop,) = hm.find(vault, "r")
    assert prop.path == "r/billing.md"
    body = prop.proposed
    assert "## History\n\n- 2026-01-10" not in body and "**Correction" not in body
    assert "the region is us-east-2." in body and "The vendor is Contoso." in body
    assert "## History\n- inside a fence" in body          # fenced text untouched
    assert "## Links\n\n- [[other]]" in body                # next section kept
    assert "previously" in body                              # hints are flagged, not edited
    summaries = [m["summary"] for m in prop.milestones]
    assert "2026-01-10: database moved from Postgres 14 to Postgres 16." in summaries
    assert "correction: the region is us-east-2." in summaries
    assert "was: Northwind" in summaries
    assert [m["date"][:10] for m in prop.milestones][:3] == ["2026-01-10", "2026-02-01", "2026-03-02"]
    assert all(m["id"].startswith("apo-import-") and m["author"] == "import" for m in prop.milestones)
    flags = " ".join(prop.flags)
    assert "'previously'" in flags and "Decision note" in flags and "'History' moved" in flags


def test_records_and_clean_notes_are_skipped(vault):
    assert [p.path for p in hm.find(vault, "r")] == ["r/billing.md"]


def test_dry_run_writes_bundle_only(vault, tmp_path):
    bundle = tmp_path / "bundle"
    before = (vault / "r/billing.md").read_text(encoding="utf-8")
    assert cli.main(["history", "migrate", "--vault-path", str(vault), "--folder", "r",
                     "--bundle", str(bundle)]) == 0
    assert (vault / "r/billing.md").read_text(encoding="utf-8") == before
    assert not (vault / "r/billing.history.yaml").exists()
    manifest = yaml.safe_load((bundle / "manifest.yaml").read_text(encoding="utf-8"))
    assert [n["path"] for n in manifest["notes"]] == ["r/billing.md"]
    side = (bundle / "notes/r/billing.history.yaml").read_text(encoding="utf-8")
    assert hs.check_sidecar(side, rel="r/billing.history.yaml", vault_root=vault) == []
    assert (bundle / "notes/r/billing.md.diff").read_text(encoding="utf-8").startswith("--- a/r/billing.md")


def test_bundle_inside_vault_or_nonempty_is_refused(vault, tmp_path):
    assert not hm.write_bundle(vault, "r", vault / "bundle")["ok"]
    full = tmp_path / "full"
    full.mkdir()
    (full / "x").write_text("x")
    assert not hm.write_bundle(vault, "r", full)["ok"]


def test_apply_writes_reviewed_bundle(vault, tmp_path):
    bundle = tmp_path / "bundle"
    assert hm.write_bundle(vault, "r", bundle)["ok"]
    reviewed = (bundle / "notes/r/billing.md").read_text(encoding="utf-8").replace(
        "The team previously ran this weekly.", "The team runs this monthly.")
    (bundle / "notes/r/billing.md").write_text(reviewed, encoding="utf-8")
    out = hm.apply_bundle(vault, bundle)
    assert out == {"ok": True, "applied": ["r/billing.md"], "skipped": []}
    assert (vault / "r/billing.md").read_text(encoding="utf-8") == reviewed
    doc = hs.load((vault / "r/billing.history.yaml").read_text(encoding="utf-8"), document="r/billing.md")
    assert [m["version"] for m in doc["milestones"]] == list(range(1, len(doc["milestones"]) + 1))


def test_apply_skips_note_changed_since_dry_run(vault, tmp_path):
    bundle = tmp_path / "bundle"
    assert hm.write_bundle(vault, "r", bundle)["ok"]
    (vault / "r/billing.md").write_text(LIVING + "\nedited\n", encoding="utf-8")
    out = hm.apply_bundle(vault, bundle)
    assert not out["ok"] and out["applied"] == []
    assert "changed since the dry run" in out["skipped"][0]["reason"]
    assert not (vault / "r/billing.history.yaml").exists()


def test_apply_refuses_other_vault_and_bad_sidecar(vault, tmp_path):
    bundle = tmp_path / "bundle"
    assert hm.write_bundle(vault, "r", bundle)["ok"]
    assert not hm.apply_bundle(tmp_path, bundle)["ok"]
    (bundle / "notes/r/billing.history.yaml").write_text("milestones: [", encoding="utf-8")
    out = hm.apply_bundle(vault, bundle)
    assert "sidecar invalid" in out["skipped"][0]["reason"]
    assert (vault / "r/billing.md").read_text(encoding="utf-8") == LIVING


def test_existing_milestones_follow_imports(vault, tmp_path):
    doc = hs.empty("r/billing.md")
    doc["milestones"].append({"id": "apo-x", "source": "apo", "version": 1, "date": "2026-12-01T10:00:00Z",
                              "author": "cli", "reviewer": "", "summary": "owner: a → b", "git_anchor": None})
    (vault / "r/billing.history.yaml").write_text(hs.dump(doc), encoding="utf-8")
    bundle = tmp_path / "bundle"
    assert hm.write_bundle(vault, "r", bundle)["ok"]
    side = hs.load((bundle / "notes/r/billing.history.yaml").read_text(encoding="utf-8"), document="r/billing.md")
    assert side["milestones"][-1]["id"] == "apo-x"
    assert side["milestones"][-1]["version"] == len(side["milestones"])
    manifest = yaml.safe_load((bundle / "manifest.yaml").read_text(encoding="utf-8"))
    assert any("renumbered" in f for f in manifest["notes"][0]["flags"])


def test_cli_apply_reports_json(vault, tmp_path, capsys):
    bundle = tmp_path / "bundle"
    hm.write_bundle(vault, "r", bundle)
    capsys.readouterr()
    assert cli.main(["history", "migrate", "--vault-path", str(vault), "--bundle", str(bundle), "--apply"]) == 0
    assert json.loads(capsys.readouterr().out)["applied"] == ["r/billing.md"]


def test_apply_refuses_paths_outside_the_vault(vault, tmp_path):
    bundle = tmp_path / "bundle"
    assert hm.write_bundle(vault, "r", bundle)["ok"]
    m = yaml.safe_load((bundle / "manifest.yaml").read_text(encoding="utf-8"))
    m["notes"][0]["path"] = "../escape.md"
    (bundle / "manifest.yaml").write_text(yaml.safe_dump(m), encoding="utf-8")
    out = hm.apply_bundle(vault, bundle)
    assert not out["ok"] and "inside this vault" in out["skipped"][0]["reason"]
    assert not (vault.parent / "escape.md").exists()
