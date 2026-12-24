"""S1c: history(path) returns the note's sidecar milestones beside commits / mtime metadata."""

from __future__ import annotations

import hashlib
import re
import subprocess
from pathlib import Path
from unittest import mock

import pytest

from apo_engine import config, core, hints, ops, vaults
from apo_engine.ext.history import history_sidecar as hs
from apo_engine.ext import okf
from apo_engine.ext.git import git_contract
from apo_engine import embeddings

CONTRACT = 'okf_version: "0.2"\ntype_field: okf_type\ntype_profiles:\n  Reference: { class: living }\n'
NOTE = "---\nokf_type: Reference\ndescription: d\nowner: v0\n---\n# N\n\nbody\n"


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
    (root / "r").mkdir()
    (root / "r/n.md").write_text(NOTE, encoding="utf-8")
    (root / "r/plain.md").write_text(NOTE, encoding="utf-8")
    monkeypatch.setenv("APO_SURFACE", "cli")
    okf.clear_contract_cache()
    patches = [
        mock.patch.object(config, "NOTES_ROOT", root),
        mock.patch.object(config, "INDEX_PATH", tmp_path / "index.db"),
        mock.patch.object(config, "COLLECTION", "history_ms_test"),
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


def _milestones(root: Path, n: int) -> None:
    doc = hs.empty("r/n.md")
    for i in range(n):
        doc["milestones"].append({"id": f"apo-{i}", "source": "apo", "version": i + 1,
                                  "date": f"2026-12-{i + 1:02d}T10:00:00-05:00", "author": "cli",
                                  "reviewer": "", "summary": f"owner: v{i} → v{i + 1}", "git_anchor": None})
    (root / "r/n.history.yaml").write_text(hs.dump(doc), encoding="utf-8")


def test_stamped_note_returns_milestones_in_mtime_mode(vault):
    assert ops.patch_note("r/n.md", [{"op": "set_field", "field": "owner", "value": "v1"}])["ok"]
    out = ops.history(path="r/n.md")
    assert out["ok"] and out["mode"] == "modified"
    (m,) = out["milestones"]
    assert m["summary"] == "owner: v0 → v1" and m["source"] == "apo" and m["version"] == 1
    assert "reviewer" not in m and "git_anchor" not in m   # empty fields dropped from the reply
    assert "milestones_total" not in out


def test_limit_keeps_newest_oldest_first(vault):
    _milestones(vault, 12)
    out = ops.history(path="r/n.md", limit=3)
    assert [m["version"] for m in out["milestones"]] == [10, 11, 12]
    assert out["milestones_total"] == 12


def test_no_sidecar_no_key(vault):
    out = ops.history(path="r/plain.md")
    assert out["ok"] and "milestones" not in out and "milestones_error" not in out


def test_broken_sidecar_reports_error_not_failure(vault):
    (vault / "r/n.history.yaml").write_text("milestones: [", encoding="utf-8")
    out = ops.history(path="r/n.md")
    assert out["ok"] and "milestones" not in out
    assert out["milestones_error"].startswith("r/n.history.yaml:")


def test_sidecar_path_points_at_the_note(vault):
    _milestones(vault, 1)
    out = ops.history(path="r/n.history.yaml")
    assert not out["ok"] and out["error"] == "bad_request"
    assert out["suggestions"] == ["r/n.md"]


def test_git_mode_carries_milestones_beside_commits(vault):
    def git(*a):
        subprocess.run(["git", "-C", str(vault), *a], check=True, capture_output=True, text=True)

    git("init")
    git("config", "user.email", "test@example.com")
    git("config", "user.name", "Test")
    git("add", "-A")
    git("commit", "-m", "init")
    cfg = vault / "system" / "config"
    cfg.mkdir(parents=True)
    (cfg / "git-contract.schema.yaml").write_text(
        "git_contract_version: '0.1'\nremote: 'https://example.com/r.git'\nhost: local\n", encoding="utf-8")
    assert git_contract.git_contract_active(vault)
    _milestones(vault, 2)
    out = ops.history(path="r/n.md")
    assert out["mode"] == "git" and out["commits"]
    assert [m["version"] for m in out["milestones"]] == [1, 2]


def _read_hints(path: str) -> list[dict]:
    from apo_engine import hints

    return hints.finalize(ops.read_note(path), tool="read_note").get("hints") or []


def test_read_note_hints_at_history(vault, monkeypatch):
    monkeypatch.delenv("APO_SURFACE", raising=False)
    assert not [h for h in _read_hints("r/n.md") if h["code"] == "history.recorded"]
    _milestones(vault, 3)
    (h,) = [h for h in _read_hints("r/n.md") if h["code"] == "history.recorded"]
    assert h["why"].startswith("3 past change(s)")
    # The query rides in suggested_op only; the line does not repeat it (H3 reply-byte budget).
    assert "milestones" not in h["why"] and "path='r/n.md'" in h["suggested_op"]["sql"]
    assert "confidence" not in h and h["source"] == "history"  # medium is the omitted default
    toc = hints.finalize(ops.read_note("r/n.md", mode="toc"), tool="read_note").get("hints") or []
    assert not [x for x in toc if x["code"] == "history.recorded"]  # never on the outline
    monkeypatch.setenv("APO_SURFACE", "cli")
    assert any("apo-local history --path r/n.md" in h["why"] for h in _read_hints("r/n.md"))
    (vault / "r/n.history.yaml").write_text("milestones: [", encoding="utf-8")
    assert not [h for h in _read_hints("r/n.md") if h["code"] == "history.recorded"]


def test_history_hint_survives_undecodable_sidecar(vault):
    (vault / "r/n.history.yaml").write_bytes(b"history_version: \"0.1\"\n\xff\xfe\n")
    out = ops.read_note("r/n.md")
    assert out["ok"] and "history_hint" not in out


def test_git_mode_pairs_each_milestone_with_the_next_commit(vault):
    def git(*a, date=None):
        import os

        env = dict(os.environ, GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date) if date else None
        subprocess.run(["git", "-C", str(vault), *a], check=True, capture_output=True, text=True, env=env)

    git("init")
    git("config", "user.email", "test@example.com")
    git("config", "user.name", "Test")
    git("add", "-A")
    git("commit", "-m", "init", date="2026-12-01T09:00:00+00:00")
    (vault / "r/n.md").write_text(NOTE.replace("v0", "v1"), encoding="utf-8")
    git("commit", "-am", "sync 1", date="2026-12-02T12:00:00+00:00")
    (vault / "r/n.md").write_text(NOTE.replace("v0", "v2"), encoding="utf-8")
    git("commit", "-am", "sync 2", date="2026-12-03T12:00:00+00:00")
    cfg = vault / "system" / "config"
    cfg.mkdir(parents=True)
    (cfg / "git-contract.schema.yaml").write_text(
        "git_contract_version: '0.1'\nremote: 'https://example.com/r.git'\nhost: local\n", encoding="utf-8")
    _milestones(vault, 4)  # dated 2026-12-01..04 at 10:00-05:00 (15:00Z)
    out = ops.history(path="r/n.md", limit=2)
    assert len(out["commits"]) == 2
    hashes = {c["subject"]: c["hash"] for c in ops.history(path="r/n.md", limit=10)["commits"]}
    got = [m.get("commit_after") for m in out["milestones"]]
    # 12-03 15:00Z -> no later commit; 12-04 -> none
    assert got == [None, None]
    full = ops.history(path="r/n.md", limit=10)
    pairs = [m.get("commit_after") for m in full["milestones"]]
    assert pairs[:2] == [hashes["sync 1"], hashes["sync 2"]]   # 12-01 15:00Z -> 12-02; 12-02 -> 12-03
    assert pairs[2:] == [None, None]
