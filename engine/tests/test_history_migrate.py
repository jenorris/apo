"""S2b: `apo-engine history migrate` — review bundle (dry run), then --apply."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from apo_engine import cli
from apo_engine.ext.history import history_migrate as hm, history_sidecar as hs
from apo_engine.ext import okf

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
    assert "database moved from Postgres 14 to Postgres 16." in summaries  # date moved to `date`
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


TABLE_LOG = """---
okf_type: Reference
description: d
---
# Skill

Body.

## Change log

| Date | Change |
|---|---|
| 2026-10-16 | Phase 0: weekly mode, see [refs](references/x.md). |
| **2026-10-19** | Review fixes \\| word boundaries. |

## After

kept
"""


def test_table_history_rows_become_clean_milestones(vault):
    (vault / "r/billing.md").write_text(TABLE_LOG, encoding="utf-8")
    (prop,) = hm.find(vault, "r")
    got = [(m["date"][:10], m["summary"]) for m in prop.milestones]
    assert got[0] == ("2026-10-16", "Phase 0: weekly mode, see refs.")
    assert got[1] == ("2026-10-19", "Review fixes | word boundaries.")
    assert len(got) == 2  # no header or separator rows
    assert "## Change log" not in prop.proposed and "## After\n\nkept" in prop.proposed


def test_list_item_leading_date_moves_to_date(vault):
    text = TABLE_LOG.replace(
        "| Date | Change |\n|---|---|\n| 2026-10-16 | Phase 0: weekly mode, see [refs](references/x.md). |\n"
        "| **2026-10-19** | Review fixes \\| word boundaries. |\n",
        "- **2026-11-02** — moved the cron to 06:00.\n- 2026-11-03: added a retry.\n")
    (vault / "r/billing.md").write_text(text, encoding="utf-8")
    (prop,) = hm.find(vault, "r")
    assert [(m["date"][:10], m["summary"]) for m in prop.milestones] == [
        ("2026-11-02", "moved the cron to 06:00."), ("2026-11-03", "added a retry.")]


def test_struck_ids_and_whole_cells_stay_as_status_markers(vault):
    text = CLEAN.replace("The owner is Avery.", (
        "Requests: ~~R-2240~~ and R-2250.\n\n"
        "| Item | Status |\n|---|---|\n| ~~Close the gap~~ | done |\n| Vendor | ~~Northwind~~ Contoso |\n"))
    (vault / "r/clean.md").write_text(text, encoding="utf-8")
    props = {p.path: p for p in hm.find(vault, "r")}
    prop = props["r/clean.md"]
    assert [m["summary"] for m in prop.milestones] == ["was: Northwind"]
    assert "~~R-2240~~" in prop.proposed and "~~Close the gap~~" in prop.proposed
    assert "| Vendor | Contoso |" in prop.proposed
    assert any("status markers" in f for f in prop.flags)


def _git(root: Path, *a: str, date: str | None = None) -> None:
    import os
    import subprocess

    env = dict(os.environ, GIT_AUTHOR_DATE=date or "", GIT_COMMITTER_DATE=date or "") if date else None
    subprocess.run(["git", "-C", str(root), *a], check=True, capture_output=True, env=env)


def test_import_anchors_to_the_commit_that_added_the_line(vault):
    _git(vault, "init", "-q")
    _git(vault, "config", "user.email", "t@example.com")
    _git(vault, "config", "user.name", "T")
    base = LIVING[: LIVING.rindex("## History")] + "## History\n\n- undated first entry\n\n## Links\n\n- [[other]]\n"
    (vault / "r/billing.md").write_text(base, encoding="utf-8")
    _git(vault, "add", "-A")
    _git(vault, "commit", "-qm", "one", date="2026-02-01T09:00:00+00:00")
    (vault / "r/billing.md").write_text(base.replace("- undated first entry\n", "- undated first entry\n- undated later entry\n"),
                                        encoding="utf-8")
    _git(vault, "commit", "-qam", "two", date="2026-03-05T09:00:00+00:00")
    (prop,) = hm.find(vault, "r")
    by = {m["summary"]: m for m in prop.milestones}
    first, later = by["undated first entry"], by["undated later entry"]
    assert first["git_anchor"] and later["git_anchor"] and first["git_anchor"] != later["git_anchor"]
    assert first["date"].startswith("2026-02-01") and later["date"].startswith("2026-03-05")
    dated = by["correction: the region is us-east-2."]
    assert dated["date"].startswith("2026-03-02")  # the written date wins over the commit date


def test_no_git_leaves_anchor_null(vault):
    (prop,) = hm.find(vault, "r")
    assert all(m["git_anchor"] is None for m in prop.milestones)


def test_a_note_whose_type_is_not_text_does_not_stop_the_scan(vault):
    first = hm.find(vault, "r")
    (vault / "r" / "aa-odd.md").write_text("---\nokf_type: [[Reference]]\n---\n# Odd\n", encoding="utf-8")
    assert hm.find(vault, "r") == first
