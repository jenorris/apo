"""git_sync self-heal: push races, blocked re-probe, health flags.

Real git throughout: a bare remote and two clones standing in for two hosts'
Apo, each with the vault git contract enabled.
"""

from __future__ import annotations

import contextlib
import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from apo_engine import atomic_io, config
from apo_engine.ext.git import git_contract, git_heal, git_sync

pytestmark = pytest.mark.extensions("git")

STATUS = ".apo/git-sync-status.json"
CONTRACT_PATH = "system/contracts/git-contract.schema.yaml"
CONTRACT = """\
git_contract_version: "0.1"
default_branch: main
never_commit:
  - ".apo/"
  - "*.db"
sync:
  enabled: true
  debounce_seconds: 1
"""


def git(root: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True)
    return proc.stdout.strip()


def _identity(root: Path, name: str) -> None:
    git(root, "config", "user.name", name)
    git(root, "config", "user.email", f"{name}@example.invalid")


@pytest.fixture()
def clones(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    (tmp_path / "gitconfig").write_text("[init]\n\tdefaultBranch = main\n")
    # Keep vault registry lookups (read-only check) away from the host config.
    monkeypatch.setattr(git_sync, "_is_read_only_vault", lambda root: False)
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    seed = tmp_path / "seed"
    subprocess.run(["git", "clone", "-q", str(remote), str(seed)], check=True, capture_output=True)
    _identity(seed, "seed")
    (seed / "system" / "contracts").mkdir(parents=True)
    (seed / "system" / "contracts" / "git-contract.schema.yaml").write_text(CONTRACT)
    (seed / ".gitignore").write_text(".apo/\n")
    (seed / "notes").mkdir()
    (seed / "notes" / "shared.md").write_text("# shared\n")
    git(seed, "add", "-A")
    git(seed, "commit", "-qm", "seed")
    git(seed, "push", "-q", "-u", "origin", "main")

    def clone(name: str) -> Path:
        root = tmp_path / name
        subprocess.run(["git", "clone", "-q", str(remote), str(root)], check=True, capture_output=True)
        _identity(root, name)
        return root

    return clone("here"), clone("there")


def write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def push_from(root: Path, rel: str, text: str) -> None:
    write(root, rel, text)
    git(root, "add", "-A")
    git(root, "commit", "-qm", f"edit {rel}")
    git(root, "push", "-q")


def remote_head(root: Path) -> str:
    git(root, "fetch", "-q")
    return git(root, "rev-parse", "origin/main")


# ---- push race -------------------------------------------------------------


def test_push_race_rebases_and_pushes_instead_of_blocking(clones):
    here, there = clones
    push_from(there, "notes/there.md", "from there\n")
    write(here, "notes/here.md", "from here\n")

    result = git_sync.commit_and_push(here)

    assert result["ok"] and result["pushed"], result
    assert git_sync.read_status(here)["state"] == "ok"
    assert git(here, "rev-parse", "HEAD") == remote_head(here)
    files = git(here, "ls-tree", "-r", "--name-only", "HEAD")
    assert "notes/there.md" in files and "notes/here.md" in files


def test_push_race_with_conflict_still_blocks_cleanly(clones):
    here, there = clones
    push_from(there, "notes/shared.md", "their version\n")
    write(here, "notes/shared.md", "our version\n")

    result = git_sync.commit_and_push(here)

    assert not result["ok"] and result["error"] == "rebase_conflict"
    st = git_sync.read_status(here)
    assert st["state"] == "blocked"
    assert git_sync.unsafe_git_state(here) is None  # rebase aborted
    assert "<<<<<<<" not in (here / "notes/shared.md").read_text()


def test_push_race_not_retried_when_self_heal_off(clones):
    here, there = clones
    contract = here / CONTRACT_PATH
    contract.write_text(CONTRACT.replace("enabled: true", "enabled: true\n  self_heal: false"))
    git(here, "commit", "-qam", "self_heal off")
    git(here, "push", "-q")
    git(there, "pull", "-q")
    push_from(there, "notes/there.md", "from there\n")
    write(here, "notes/here.md", "from here\n")

    result = git_sync.commit_and_push(here)

    assert not result["ok"] and result["error"] == "push_failed"
    assert git_sync.read_status(here)["state"] == "blocked"


def test_remote_rejected_is_not_a_race():
    assert git_heal.is_push_race(" ! [rejected]        main -> main (fetch first)")
    assert git_heal.is_push_race(" ! [rejected]        main -> main (non-fast-forward)")
    assert not git_heal.is_push_race(" ! [remote rejected] main -> main (protected branch hook declined)")


# ---- blocked re-probe ------------------------------------------------------


def _legacy_block(root: Path, error: str = "To x\n ! [rejected] main -> main (fetch first)") -> None:
    """A block as the old engine wrote it: no next_retry_at."""
    status = {
        "state": "blocked",
        "enabled": True,
        "last_commit": None,
        "last_push": None,
        "last_pull": None,
        "error": error,
        "blocked_at": "2026-12-09T01:46:38+00:00",
        "updated_at": "2026-12-09T01:46:38+00:00",
        "offline_since": None,
        "retry_count": 0,
        "next_retry_at": None,
    }
    write(root, STATUS, json.dumps(status))


def test_legacy_block_is_due_immediately(clones):
    here, _ = clones
    _legacy_block(here)
    assert git_sync.blocked_retry_due(git_sync.read_status(here))


def test_heal_after_manual_fix_unblocks(clones):
    """Someone fixed git by hand; only the latch remained."""
    here, there = clones
    push_from(there, "notes/there.md", "from there\n")
    git(here, "pull", "-q", "--ff-only")
    _legacy_block(here)

    result = git_heal.heal_block(here)

    assert result["ok"] and result["healed"], result
    st = git_sync.read_status(here)
    assert st["state"] == "ok" and st["error"] is None and st["blocked_at"] is None
    assert "fetch first" in st["last_heal"]["cleared_error"]


def test_heal_commits_pending_writes_and_reconciles_with_remote(clones):
    """Behind the remote and dirty with writes made while blocked."""
    here, there = clones
    push_from(there, "notes/there.md", "from there\n")
    _legacy_block(here)
    write(here, "notes/new-while-blocked.md", "pending\n")
    write(here, "notes/shared.md", "# shared\nedited while blocked\n")

    result = git_heal.heal_block(here)

    assert result["ok"] and result["healed"] and result["committed"] and result["pushed"], result
    assert git_sync.read_status(here)["state"] == "ok"
    assert git(here, "status", "--porcelain", "--untracked-files=no") == ""
    head = git(here, "rev-parse", "HEAD")
    assert head == remote_head(here)
    files = git(here, "ls-tree", "-r", "--name-only", head)
    assert "notes/there.md" in files and "notes/new-while-blocked.md" in files


def test_heal_conflict_stays_blocked_quietly_with_backoff(clones, monkeypatch):
    here, there = clones
    push_from(there, "notes/shared.md", "their version\n")
    _legacy_block(here)
    write(here, "notes/shared.md", "our version\n")
    notified: list[str] = []
    monkeypatch.setattr(git_sync, "_notify_blocked", lambda root, err: notified.append(err))

    first = git_heal.heal_block(here)
    st1 = git_sync.read_status(here)
    second = git_heal.heal_block(here)
    st2 = git_sync.read_status(here)

    assert not first["ok"] and first["error"] == "rebase_conflict"
    assert not second["ok"]
    assert st2["state"] == "blocked"
    assert st2["blocked_at"] == "2026-12-09T01:46:38+00:00"  # original kept
    assert st2["retry_count"] == st1["retry_count"] + 1
    assert not git_sync.blocked_retry_due(st2)
    assert notified == []
    assert git_sync.unsafe_git_state(here) is None
    assert "<<<<<<<" not in (here / "notes/shared.md").read_text()


def test_heal_refuses_mid_rebase(clones):
    here, _ = clones
    _legacy_block(here)
    gd = here / ".git" / "rebase-merge"
    gd.mkdir()
    result = git_heal.heal_block(here)
    assert not result["ok"] and result["error"] == "unsafe_git_state"
    assert git_sync.read_status(here)["state"] == "blocked"


def test_tick_heals_due_block_and_skips_when_not_due(clones, monkeypatch):
    here, there = clones
    push_from(there, "notes/there.md", "from there\n")
    git(here, "pull", "-q", "--ff-only")
    ctl = git_sync.VaultSyncController(here, verbose=True, label="here")

    _legacy_block(here)
    st = git_sync.read_status(here)
    st["next_retry_at"] = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()
    write(here, STATUS, json.dumps(st))
    ctl.tick()
    assert git_sync.read_status(here)["state"] == "blocked"

    _legacy_block(here)
    ctl.tick()
    assert git_sync.read_status(here)["state"] == "ok"


def test_tick_does_not_heal_when_index_busy(clones):
    here, _ = clones
    _legacy_block(here)
    git_sync.VaultSyncController(here).tick(index_busy=True)
    assert git_sync.read_status(here)["state"] == "blocked"


def test_block_notifies_once_and_schedules_retry(clones, monkeypatch):
    here, _ = clones
    notified: list[str] = []
    monkeypatch.setattr(git_sync, "_notify_blocked", lambda root, err: notified.append(err))
    git_sync._block(here, "first")
    git_sync._block(here, "second")
    st = git_sync.read_status(here)
    assert notified == ["first"]
    assert st["retry_count"] == 1 and st["next_retry_at"]


def test_run_action_heal(clones):
    here, _ = clones
    _legacy_block(here)
    out = git_sync.run_action(here, "heal")
    assert out["action"] == "heal" and out["healed"]
    status = git_sync.run_action(here, "status")
    assert status["blocked"] is False and status["self_heal"] is True


# ---- alongside agents writing notes, other branches, refused pushes ----------


def _reject_pushes(root: Path) -> None:
    """Make the remote refuse every push, as GitHub does for an oversized file."""
    hook = Path(git(root, "remote", "get-url", "origin")) / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\necho 'GH001: Large files detected' >&2\nexit 1\n")
    hook.chmod(0o755)


def test_refused_push_stays_blocked_without_repeat_alerts(clones, monkeypatch):
    """Fetch works and push does not: one block episode, not a new alert per probe."""
    here, _ = clones
    _reject_pushes(here)
    notified: list[str] = []
    monkeypatch.setattr(git_sync, "_notify_blocked", lambda root, err: notified.append(err))
    write(here, "notes/big.md", "big\n")

    assert git_sync.commit_and_push(here)["error"] == "push_failed"
    since = git_sync.read_status(here)["blocked_at"]
    for probe in (1, 2):
        result = git_heal.heal_block(here)
        st = git_sync.read_status(here)
        assert not result["ok"] and not result["healed"]
        assert st["state"] == "blocked" and st["blocked_at"] == since
        assert st["retry_count"] == probe
    assert len(notified) == 1


def test_race_commits_a_note_written_after_our_commit(clones, monkeypatch):
    """An agent saves a tracked note between the commit and the push."""
    here, there = clones
    push_from(there, "notes/there.md", "from there\n")
    write(here, "notes/here.md", "from here\n")
    real, calls = git_sync._run_git_network, []

    def network(root, *args):
        if args[0] == "push" and not calls:
            write(here, "notes/shared.md", "# shared\nsaved during the push\n")
        calls.append(args[0])
        return real(root, *args)

    monkeypatch.setattr(git_sync, "_run_git_network", network)
    result = git_sync.commit_and_push(here)

    assert result["ok"] and result["pushed"], result
    assert "saved during the push" in git(here, "show", "origin/main:notes/shared.md")
    assert git(here, "status", "--porcelain", "--untracked-files=no") == ""


def test_other_branch_is_never_rebased_onto_the_default_branch(clones):
    here, there = clones
    git(here, "checkout", "-qb", "draft")
    push_from(there, "notes/there.md", "from there\n")
    before = git(here, "rev-parse", "HEAD")
    _legacy_block(here)

    result = git_heal.heal_block(here)

    assert not result["ok"] and result["error"] == "no_upstream"
    assert git(here, "rev-parse", "HEAD") == before
    git(here, "push", "-q", "-u", "origin", "draft")
    assert git_heal.heal_block(here)["healed"]
    assert git(here, "rev-parse", "HEAD") == before


def test_worktree_steps_wait_for_note_writes(clones, monkeypatch):
    """A held note lock defers the probe: nothing moves, no backoff step, no alert."""
    here, there = clones
    push_from(there, "notes/there.md", "from there\n")
    _legacy_block(here)
    before, reason = git(here, "rev-parse", "HEAD"), git_sync.read_status(here)["error"]

    def held(*args, **kwargs):
        raise atomic_io.NoteLockTimeout("notes are being written")

    with monkeypatch.context() as m:
        m.setattr(atomic_io, "all_notes_lock", held)
        result = git_heal.heal_block(here)
    st = git_sync.read_status(here)
    assert result["error"] == "busy" and not result["healed"]
    assert st["state"] == "blocked" and st["error"] == reason and st["retry_count"] == 0
    assert not git_sync.blocked_retry_due(st)
    assert git(here, "rev-parse", "HEAD") == before
    assert git_heal.heal_block(here)["healed"]


def test_rebase_and_fast_forward_run_inside_the_gate(clones, monkeypatch):
    here, there = clones
    depth, outside = [0], []
    real_gate, real_git = git_sync.worktree_gate, git_sync._run_git

    @contextlib.contextmanager
    def gate(root):
        with real_gate(root):
            depth[0] += 1
            try:
                yield
            finally:
                depth[0] -= 1

    def run(root, *args, **kwargs):
        if args[0] in ("rebase", "merge", "add", "commit") and not depth[0]:
            outside.append(args)
        if {"push", "fetch"} & set(args) and depth[0]:
            outside.append(args)
        return real_git(root, *args, **kwargs)

    monkeypatch.setattr(git_sync, "worktree_gate", gate)
    monkeypatch.setattr(git_sync, "_run_git", run)
    push_from(there, "notes/a.md", "a\n")
    write(here, "notes/b.md", "b\n")
    assert git_sync.commit_and_push(here)["pushed"]  # race: rebase
    git(there, "pull", "-q")
    push_from(there, "notes/c.md", "c\n")
    _legacy_block(here)
    assert git_heal.heal_block(here)["healed"]  # behind: fast-forward
    assert outside == []


def test_outage_during_a_probe_keeps_the_reason(clones):
    here, _ = clones
    _legacy_block(here, "rebase_conflict: notes/shared.md")
    git(here, "remote", "set-url", "origin", "http://127.0.0.1:9/none.git")
    write(here, "notes/while-blocked.md", "x\n")

    result = git_heal.heal_block(here)

    st = git_sync.read_status(here)
    assert result["error"] == "fetch_failed"
    assert st["state"] == "blocked" and st["error"] == "rebase_conflict: notes/shared.md"
    assert "notes/while-blocked.md" in git(here, "ls-tree", "-r", "--name-only", "HEAD")


def test_write_during_a_heal_is_still_committed(clones, monkeypatch):
    here, _ = clones
    _legacy_block(here)
    ctl = git_sync.VaultSyncController(here)
    real = git_heal.heal_block

    def heal(root):
        out = real(root)
        write(here, "notes/late.md", "late\n")
        ctl.note_apo_writes()
        return out

    monkeypatch.setattr(git_heal, "heal_block", heal)
    ctl.tick()
    assert git_sync.read_status(here)["state"] == "ok" and ctl.pending_commit()


def test_tick_does_not_heal_when_self_heal_is_off(clones):
    here, _ = clones
    (here / CONTRACT_PATH).write_text(CONTRACT.replace("enabled: true", "enabled: true\n  self_heal: false"))
    _legacy_block(here)
    git_sync.VaultSyncController(here).tick()
    assert git_sync.read_status(here)["state"] == "blocked"


def test_heal_needs_a_git_contract(clones):
    """Without one there is no never_commit list, so nothing may be committed."""
    here, _ = clones
    (here / CONTRACT_PATH).unlink()
    _legacy_block(here)
    before = git(here, "rev-parse", "HEAD")
    assert git_sync.run_action(here, "heal")["error"] == "sync_inactive"
    assert git(here, "rev-parse", "HEAD") == before


def test_contract_lint_knows_self_heal():
    findings = git_contract.parse_contract({"sync": {"self_heal": False}}).findings
    assert not [f for f in findings if "self_heal" in str(f)]


# ---- health flags ----------------------------------------------------------


def test_health_flags(clones):
    root, _ = clones
    assert git_heal.health_flags(root) == []
    write(root, STATUS, json.dumps({"state": "blocked"}))
    assert git_heal.health_flags(root) == ["git_sync_blocked"]
    now = datetime.now(timezone.utc)
    recent = {"state": "offline", "offline_since": (now - timedelta(hours=1)).isoformat()}
    write(root, STATUS, json.dumps(recent))
    assert git_heal.health_flags(root) == []
    stale = {"state": "offline", "offline_since": (now - timedelta(days=2)).isoformat()}
    write(root, STATUS, json.dumps(stale))
    assert git_heal.health_flags(root) == ["git_sync_offline"]
    write(root, STATUS, json.dumps({"state": "ok"}))
    assert git_heal.health_flags(root) == []


def test_health_flags_ignore_a_status_left_from_when_sync_was_on(clones):
    here, _ = clones
    _legacy_block(here)
    (here / CONTRACT_PATH).write_text(CONTRACT.replace("enabled: true", "enabled: false"))
    assert git_heal.health_flags(here) == []


def test_index_health_reports_a_blocked_vault(clones, monkeypatch, tmp_path):
    from apo_engine import core

    here, _ = clones
    monkeypatch.setattr(config, "NOTES_ROOT", here)
    monkeypatch.setattr(config, "INDEX_PATH", tmp_path / "index.db")
    core.connect().close()
    assert "git_sync_blocked" not in core.index_health()["flags"]
    _legacy_block(here)
    assert "git_sync_blocked" in core.index_health()["flags"]


def test_backoff_caps():
    assert git_sync.blocked_backoff_seconds(0) == 120
    assert git_sync.blocked_backoff_seconds(3) == 960
    assert git_sync.blocked_backoff_seconds(50) == 3600


@pytest.mark.parametrize("status_writable", [True, False])
def test_a_probe_that_raises_backs_off(clones, monkeypatch, status_writable):
    here, _ = clones
    _legacy_block(here, "why it blocked")
    probes: list[int] = []

    def boom(root):
        probes.append(1)
        raise subprocess.TimeoutExpired("git commit", 120)

    clock = [1000.0]
    monkeypatch.setattr(git_heal.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(git_heal, "heal_block", boom)
    if not status_writable:
        monkeypatch.setattr(git_sync, "write_status", lambda *a: (_ for _ in ()).throw(OSError(28, "disk full")))
    ctl = git_sync.VaultSyncController(here)
    with pytest.raises(subprocess.TimeoutExpired):
        ctl.tick()
    ctl.tick()  # the next watcher trigger
    assert len(probes) == 1
    st = git_sync.read_status(here)
    assert st["state"] == "blocked" and st["error"] == "why it blocked"
    if status_writable:
        assert st["next_retry_at"] and st["retry_count"] == 1
        return
    clock[0] += git_sync.blocked_backoff_seconds(0)
    with pytest.raises(subprocess.TimeoutExpired):
        ctl.tick()
    clock[0] += git_sync.blocked_backoff_seconds(0)
    ctl.tick()  # the second wait is longer
    assert len(probes) == 2
