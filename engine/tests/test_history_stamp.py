"""S1b: the engine stamps <stem>.history.yaml on writes to living notes, carries it on move/delete,
and refuses tool writes to sidecars. Temp vault, fake embedder."""

from __future__ import annotations

import hashlib
import re
import textwrap
from pathlib import Path
from unittest import mock

import pytest
import yaml

from apo_engine import config, core, ops, vaults
from apo_engine.ext.history import history_sidecar as hs, history_stamp
from apo_engine.ext import okf
from apo_engine import embeddings

CONTRACT = textwrap.dedent(
    """\
    okf_version: "0.2"
    type_field: okf_type
    default_enforcement: soft
    default_okf_type: Note
    type_profiles:
      Reference: { class: living }
      Project:
        class: living
        history_fields: [status]
      Thread: { class: record }
    """
)

REF = textwrap.dedent(
    """\
    ---
    okf_type: Reference
    description: billing service
    owner: Avery
    timestamp: 2026-12-01
    ---
    # Billing

    ## Facts

    The owner is Avery.

    ## Notes

    - first

    ## Vendors

    | Name | Plan |
    | ---- | ---- |
    | Acme | Gold |
    """
)


def _fake_embed(texts, **kwargs):
    out = []
    for t in texts:
        v = [0.0] * 16
        for tok in re.findall(r"\w+", t.lower()):
            v[int(hashlib.md5(tok.encode()).hexdigest(), 16) % 16] += 1.0
        n = sum(x * x for x in v) ** 0.5 or 1.0
        out.append([x / n for x in v])
    return out


@pytest.fixture
def vault(tmp_path: Path, monkeypatch):
    root = tmp_path / "vault"
    (root / "system/contracts").mkdir(parents=True)
    (root / "system/contracts/okf-contract.yaml").write_text(CONTRACT, encoding="utf-8")
    (root / "resources").mkdir()
    (root / "resources/billing.md").write_text(REF, encoding="utf-8")
    (root / "threads").mkdir()
    (root / "threads/t.md").write_text(REF.replace("Reference", "Thread"), encoding="utf-8")
    (root / "notes").mkdir()
    (root / "notes/n.md").write_text(REF.replace("Reference", "Note"), encoding="utf-8")
    monkeypatch.setenv("APO_SURFACE", "mcp")
    monkeypatch.delenv("APO_OKF_CONTRACT", raising=False)
    okf.clear_contract_cache()
    patches = [
        mock.patch.object(config, "NOTES_ROOT", root),
        mock.patch.object(config, "INDEX_PATH", tmp_path / "index.db"),
        mock.patch.object(config, "COLLECTION", "history_stamp_test"),
        mock.patch.object(embeddings, "embed", _fake_embed),
        mock.patch.object(embeddings, "query_embed", lambda q: _fake_embed([q])[0]),
    ]
    for p in patches:
        p.start()
    vaults.invalidate_bindings_cache()
    yield root
    for p in patches:
        p.stop()
    core.writer_close()
    core.reader_close()
    okf.clear_contract_cache()
    vaults.invalidate_bindings_cache()


def _side(root: Path, rel: str = "resources/billing.md") -> dict | None:
    p = root / hs.sidecar_for(rel)
    return yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else None


def _set(rel: str, field: str, value):
    out = ops.patch_note(rel, [{"op": "set_field", "field": field, "value": value}])
    assert out["ok"], out
    return out


# --- stamping ------------------------------------------------------------------- #

def test_set_field_stamps_and_same_day_coalesces(vault):
    _set("resources/billing.md", "owner", "Blake")
    doc = _side(vault)
    assert doc["document"] == "resources/billing.md"
    (m,) = doc["milestones"]
    assert (m["source"], m["version"], m["author"], m["reviewer"], m["git_anchor"]) == ("apo", 1, "mcp", "", None)
    assert m["summary"] == "owner: Avery → Blake"
    assert m["id"].startswith("apo-")

    _set("resources/billing.md", "owner", "Casey")
    (m,) = _side(vault)["milestones"]
    assert m["summary"] == "owner: Avery → Casey"
    assert hs.check_sidecar((vault / "resources/billing.history.yaml").read_text(), rel="resources/billing.history.yaml",
                            vault_root=vault) == []


def test_other_author_gets_a_new_milestone(vault, monkeypatch):
    _set("resources/billing.md", "owner", "Blake")
    monkeypatch.setenv("APO_SURFACE", "cli")
    _set("resources/billing.md", "owner", "Casey")
    ms = _side(vault)["milestones"]
    assert [(m["version"], m["author"], m["summary"]) for m in ms] == [
        (1, "mcp", "owner: Avery → Blake"), (2, "cli", "owner: Blake → Casey")]


def test_body_ops_get_section_summaries(vault):
    assert ops.append_note("resources/billing.md", "- second", heading="Notes")["ok"]
    assert ops.patch_note("resources/billing.md", [
        {"op": "replace_section", "heading": "Facts", "text": "The owner is Blake."}])["ok"]
    assert ops.patch_note("resources/billing.md", [
        {"op": "append_row", "row": {"Name": "Zeta", "Plan": "Silver"}}])["ok"]
    (m,) = _side(vault)["milestones"]
    # A table append realigns the table, so it reads as a text change in its section.
    assert m["summary"] == 'added to "Notes"; text changed in "Facts"; text changed in "Vendors"'


def test_write_note_overwrite_names_changed_sections(vault):
    text = (vault / "resources/billing.md").read_text()
    out = ops.write_note("resources/billing.md", text.replace("The owner is Avery.", "The owner is Blake.") + "\n## Risks\n\nnone\n",
                         overwrite=True)
    assert out["ok"], out
    assert _side(vault)["milestones"][0]["summary"] == 'text changed in "Facts"; section "Risks" added'


@pytest.mark.parametrize("rel", ["threads/t.md", "notes/n.md"])
def test_records_and_unclassed_are_never_stamped(vault, rel):
    _set(rel, "owner", "Blake")
    assert ops.append_note(rel, "- more", heading="Notes")["ok"]
    assert not (vault / hs.sidecar_for(rel)).exists()


def test_history_fields_limit_what_stamps(vault):
    (vault / "projects").mkdir()
    (vault / "projects/p.md").write_text(REF.replace("Reference", "Project"), encoding="utf-8")
    _set("projects/p.md", "owner", "Blake")              # not a history field
    assert not (vault / "projects/p.history.yaml").exists()
    _set("projects/p.md", "status", "active")
    assert _side(vault, "projects/p.md")["milestones"][0]["summary"] == "status: (none) → active"


def test_creating_a_note_does_not_stamp(vault):
    assert ops.write_note("resources/new.md", REF)["ok"]
    assert ops.append_note("resources/new2.md", "hello", create=True)["ok"]
    assert not list(vault.rglob("*.history.yaml"))


def test_timestamp_only_change_does_not_stamp(vault):
    text = (vault / "resources/billing.md").read_text()
    assert ops.write_note("resources/billing.md", text.replace("2026-12-01", "2026-12-08"), overwrite=True)["ok"]
    assert _side(vault) is None


def test_strict_rollback_leaves_no_milestone(vault):
    out = ops.patch_note("resources/billing.md", [
        {"op": "set_field", "field": "owner", "value": "Blake"},
        {"op": "replace_section", "heading": "No such heading", "text": "x"}])
    assert not out["ok"]
    assert _side(vault) is None


def test_batch_patch_notes_stamps_each_living_note(vault):
    (vault / "resources/other.md").write_text(REF, encoding="utf-8")
    out = ops.patch_notes([
        {"path": "resources/billing.md", "ops": [{"op": "set_field", "field": "owner", "value": "B"}]},
        {"path": "resources/other.md", "ops": [{"op": "set_field", "field": "owner", "value": "C"}]},
    ])
    assert out["ok"], out
    assert _side(vault)["milestones"][0]["summary"] == "owner: Avery → B"
    assert _side(vault, "resources/other.md")["milestones"][0]["summary"] == "owner: Avery → C"


# --- failure isolation ---------------------------------------------------------- #

def test_broken_sidecar_is_left_alone_and_the_write_lands(vault):
    side = vault / "resources/billing.history.yaml"
    side.write_text("milestones: [", encoding="utf-8")
    out = _set("resources/billing.md", "owner", "Blake")
    assert "history not stamped" in out["warning"]
    assert side.read_text() == "milestones: ["
    assert "owner: Blake" in (vault / "resources/billing.md").read_text()


def test_stamp_io_error_never_fails_the_write(vault):
    with mock.patch.object(history_stamp, "atomic_write_text", side_effect=OSError("disk full")):
        out = _set("resources/billing.md", "owner", "Blake")
    assert "history not stamped" in out["warning"]
    assert "owner: Blake" in (vault / "resources/billing.md").read_text()


# --- move / delete ---------------------------------------------------------------- #

def test_move_carries_the_sidecar(vault):
    _set("resources/billing.md", "owner", "Blake")
    out = ops.move_note("resources/billing.md", "archives/billing.md")
    assert out["ok"], out
    assert not (vault / "resources/billing.history.yaml").exists()
    doc = _side(vault, "archives/billing.md")
    assert doc["document"] == "archives/billing.md" and len(doc["milestones"]) == 1


def test_move_refuses_to_clobber_a_destination_sidecar(vault):
    (vault / "resources/other.md").write_text(REF, encoding="utf-8")
    _set("resources/other.md", "owner", "Blake")
    (vault / "resources/other.md").unlink()     # leaves other.history.yaml behind
    out = ops.move_note("notes/n.md", "resources/other.md")
    assert not out["ok"] and out["error"] == "destination_exists"
    out = ops.move_note("notes/n.md", "resources/other.md", overwrite=True)
    assert out["ok"], out
    assert not (vault / "resources/other.history.yaml").exists()


def test_move_overwrite_merges_the_destination_history(vault):
    """P2.4: merge-back (copy edited, moved over the canonical note) keeps canonical history."""
    _set("resources/billing.md", "owner", "Blake")          # canonical: v1
    canon = _side(vault)["milestones"]
    (vault / "resources/copy.md").write_text(REF, encoding="utf-8")
    _set("resources/copy.md", "owner", "Casey")              # copy: its own v1
    copy_ms = _side(vault, "resources/copy.md")["milestones"]
    out = ops.move_note("resources/copy.md", "resources/billing.md", overwrite=True)
    assert out["ok"], out
    assert not (vault / "resources/copy.history.yaml").exists()
    doc = _side(vault)
    ms = doc["milestones"]
    assert doc["document"] == "resources/billing.md"
    assert [m["id"] for m in ms[:1]] == [canon[0]["id"]]      # destination first, untouched
    assert ms[1]["id"] == copy_ms[0]["id"] and ms[1]["summary"] == copy_ms[0]["summary"]
    assert [m["version"] for m in ms] == [1, 2, 3]
    assert "replaced by resources/copy.md" in ms[2]["summary"] and "versions 2-2" in ms[2]["summary"]
    side = "resources/billing.history.yaml"
    assert hs.check_sidecar((vault / side).read_text(), rel=side, vault_root=vault) == []


def test_move_overwrite_without_source_history_keeps_the_destination_history(vault):
    _set("resources/billing.md", "owner", "Blake")
    canon = _side(vault)["milestones"]
    out = ops.move_note("notes/n.md", "resources/billing.md", overwrite=True)
    assert out["ok"], out
    ms = _side(vault)["milestones"]
    assert ms[0]["id"] == canon[0]["id"] and len(ms) == 2
    assert "notes/n.md had no history" in ms[1]["summary"]


def test_move_overwrite_rollback_leaves_both_sidecars(vault):
    from apo_engine import note_txn

    _set("resources/billing.md", "owner", "Blake")
    (vault / "resources/copy.md").write_text(REF, encoding="utf-8")
    _set("resources/copy.md", "owner", "Casey")
    sides = {r: (vault / r).read_bytes() for r in ("resources/billing.history.yaml", "resources/copy.history.yaml")}
    notes = {r: (vault / r).read_bytes() for r in ("resources/billing.md", "resources/copy.md")}
    real = note_txn.NoteTxn._apply_one

    def flaky(self_, op):
        if op.kind == "delete":  # the last op: the source sidecar's delete
            raise PermissionError(13, "Permission denied")
        return real(self_, op)

    with mock.patch.object(note_txn.NoteTxn, "_apply_one", flaky):
        out = ops.move_note("resources/copy.md", "resources/billing.md", overwrite=True)
    assert not out["ok"] and out["error"] == "io_error"
    for r, b in {**sides, **notes}.items():
        assert (vault / r).read_bytes() == b, r


def test_delete_removes_the_sidecar(vault):
    _set("resources/billing.md", "owner", "Blake")
    assert ops.delete_note("resources/billing.md")["ok"]
    assert not (vault / "resources/billing.history.yaml").exists()


# --- sidecars are engine-managed ---------------------------------------------------- #

def test_tools_refuse_sidecar_paths(vault):
    _set("resources/billing.md", "owner", "Blake")
    side = "resources/billing.history.yaml"
    before = (vault / side).read_text()
    for out in (
        ops.write_note(side, 'history_version: "0.1"\n', overwrite=True),
        ops.patch_note(side, [{"op": "set_field", "field": "document", "value": "x"}]),
        ops.delete_note(side),
        ops.move_note(side, "resources/x.history.yaml"),
        ops.write_note("resources/new.history.yaml", "a: 1\n"),
    ):
        assert not out["ok"] and out["error"] == "engine_managed", out
    assert (vault / side).read_text() == before



def test_non_markdown_twin_never_touches_the_notes_sidecar(vault):
    """billing.yaml and billing.md map to one sidecar path; only the .md note owns it."""
    _set("resources/billing.md", "owner", "Blake")
    side = vault / "resources/billing.history.yaml"
    before = side.read_text(encoding="utf-8")
    (vault / "resources/billing.yaml").write_text("a: 1\n", encoding="utf-8")
    assert "milestones" not in ops.history(path="resources/billing.yaml")
    assert ops.move_note("resources/billing.yaml", "resources/moved.yaml")["ok"]
    assert ops.delete_note("resources/moved.yaml")["ok"]
    assert side.read_text(encoding="utf-8") == before


def test_undecodable_sidecar_moves_as_is(vault):
    _set("resources/billing.md", "owner", "Blake")
    (vault / "resources/billing.history.yaml").write_bytes(b"\xff\xfe junk\n")
    out = ops.move_note("resources/billing.md", "archives/billing.md")
    assert out["ok"] and "moved as is" in out.get("warning", ""), out
    assert (vault / "archives/billing.history.yaml").read_bytes() == b"\xff\xfe junk\n"
    assert "milestones_error" in ops.history(path="archives/billing.md")


def test_partial_patch_keeps_the_stamp_warning(vault):
    (vault / "resources/billing.history.yaml").write_text("milestones: [", encoding="utf-8")
    out = ops.patch_note("resources/billing.md", [
        {"op": "set_field", "field": "owner", "value": "Blake"},
        {"op": "replace_text", "find": "no such text", "replace": "x"},
    ], strict=False)
    assert out["ok"] and "history not stamped" in out["warning"] and "partial patch" in out["warning"], out


def test_send_note_overwrite_stamps_a_living_note(vault, tmp_path):
    inbox = tmp_path / "incoming"
    inbox.mkdir()
    src = inbox / "billing.md"
    src.write_text(REF.replace("Avery", "Casey"), encoding="utf-8")
    with mock.patch.object(config, "SEND_ALLOW_ROOTS", str(inbox)):
        out = ops.send_note(str(src), "resources/billing.md", overwrite=True)
    assert out["ok"] and out["action"] == "overwrote", out
    doc = _side(vault)
    assert doc and len(doc["milestones"]) == 1


def test_edit_notes_stamps_sidecars_in_its_transaction(vault, monkeypatch):
    from apo_engine import ops_edit, ops_edit_batch
    from apo_engine.ext.okf import stamp

    # Both edits stamp `timestamp` to the second; pin it so the two files compare equal
    # even when the edits straddle a second (CI flake, PR 143 run 51236428188).
    monkeypatch.setattr(stamp, "utc_now", lambda: "2026-12-23T00:00:00Z")
    (vault / "resources/copy.md").write_text(REF, encoding="utf-8")
    one = ops_edit.edit_note("resources/copy.md", if_match=ops_edit.slim(ops.read_note("resources/copy.md"))["etag"],
                             frontmatter_patch={"owner": "Blake"})
    assert one["ok"], one
    tag = ops_edit.slim(ops.read_note("resources/billing.md"))["etag"]
    out = ops_edit_batch.edit_notes([{"path": "resources/billing.md", "if_match": tag,
                                      "frontmatter_patch": {"owner": "Blake"}}])
    assert out["ok"], out
    (m,) = _side(vault)["milestones"]
    assert m["summary"] == "owner: Avery → Blake"
    assert (vault / "resources/billing.md").read_text() == (vault / "resources/copy.md").read_text()


@pytest.mark.parametrize("value", ["[[Reference]]", "[a, b]", "{a: b}"])
def test_a_type_that_is_not_text_has_no_profile(vault, value):
    """An unquoted ``okf_type: [[X]]`` parses as a nested list: lint, reads and writes must not raise."""
    from apo_engine.ext.lint import note_lint
    from apo_engine.ext.okf import type_profiles

    rel = "areas/odd-type.md"
    text = f"---\nokf_type: {value}\nstatus: open\n---\n# Odd\n\n## Log\n\n- 2026-12-01 — a\n"
    (vault / rel).parent.mkdir(parents=True, exist_ok=True)
    (vault / rel).write_text(text, encoding="utf-8")
    assert type_profiles.class_for(vault, rel, text) is None
    assert type_profiles.profile_for(vault, text)[1] == {}
    note_lint.lint_folder(vault, folder="areas")
    out = ops.read_note(rel, lint=True)
    assert out["ok"], out
    out = ops.append_note(rel, text="- 2026-12-02 — b", heading="Log")
    assert out["ok"], out
    assert "TypeError" not in str(out.get("warning"))
