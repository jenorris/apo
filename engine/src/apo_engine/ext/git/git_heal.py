"""Recovery for vault git sync (``sync.self_heal``, default on).

* A push rejected because the remote moved (``[rejected] … (fetch first)`` /
  ``(non-fast-forward)``: another clone of the vault won the race) is not a
  block. ``git_sync._push`` fetches, replays local commits onto the new remote
  tip and pushes again, up to ``PUSH_RACE_RETRIES`` times. A rebase conflict
  still aborts and blocks.
* ``blocked`` is not a permanent latch. The watcher's tick probes a blocked
  vault on a backoff (``git_sync.blocked_backoff_seconds``) via
  ``heal_block``: commit pending writes locally, fetch, fast-forward or
  rebase onto the upstream, push. The vault unblocks once all of that works,
  including when someone fixed it by hand with plain git. Anything that still
  fails (conflict, auth, refused push, unsafe git state, never_commit) stays
  blocked, keeps the original ``blocked_at`` and does not run the block
  notification again.
* ``health_flags`` puts ``git_sync_blocked`` (and a long ``offline``) into
  ``index_health`` / ``apo-engine doctor``.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from apo_engine.ext.git import git_sync

# Rebase-and-retry attempts when a push loses the race to another clone.
PUSH_RACE_RETRIES = 2
# An offline stretch longer than this is a health flag.
OFFLINE_FLAG_AFTER_S = 86400.0


def is_push_race(err: str | None) -> bool:
    """True if a push was refused only because the remote has commits we lack.

    ``[remote rejected]`` (hooks, branch protection, file size) is a different
    refusal and does not match.
    """
    text = (err or "").lower()
    return "[rejected]" in text and ("fetch first" in text or "non-fast-forward" in text)


def health_flags(vault_root: Path, *, now: datetime | None = None) -> list[str]:
    """``index_health()``-style flags for a vault whose git sync is stuck.

    Empty when sync is off: a status file left from before it was turned off
    is not a stuck vault.
    """
    if not git_sync.status_path(vault_root).is_file() or not git_sync.sync_enabled(vault_root):
        return []
    st = git_sync.read_status(vault_root)
    if st.get("state") == "blocked":
        return ["git_sync_blocked"]
    if st.get("state") == "offline" and st.get("offline_since"):
        try:
            since = datetime.fromisoformat(str(st["offline_since"]))
        except ValueError:
            return []
        if since.tzinfo is None:
            since = since.replace(tzinfo=timezone.utc)
        if ((now or git_sync._utcnow()) - since).total_seconds() > OFFLINE_FLAG_AFTER_S:
            return ["git_sync_offline"]
    return []


def _upstream(vault_root: Path, settings: git_sync.SyncSettings) -> str | None:
    """Remote-tracking branch HEAD syncs with, or None.

    ``@{u}``, as in ``pull_ff_only``; without one, ``origin/<default_branch>``
    if that is the branch checked out. Never another branch's remote.
    """
    proc = git_sync._run_git(vault_root, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    if proc.returncode == 0 and (proc.stdout or "").strip():
        return (proc.stdout or "").strip()
    cur = git_sync._run_git(vault_root, "rev-parse", "--abbrev-ref", "HEAD")
    if cur.returncode == 0 and (cur.stdout or "").strip() == settings.default_branch:
        return f"origin/{settings.default_branch}"
    return None


def _ahead_behind(vault_root: Path, upstream: str) -> tuple[int, int] | None:
    """``(ahead, behind)`` of HEAD against a fetched remote-tracking branch."""
    proc = git_sync._run_git(vault_root, "rev-list", "--left-right", "--count", f"HEAD...{upstream}")
    try:
        ahead, behind = (int(x) for x in (proc.stdout or "").split())
    except ValueError:
        return None
    return ahead, behind


def rebase_local_onto(vault_root: Path, upstream: str) -> str | None:
    """Replay local commits onto a fetched ``upstream``. Call inside :func:`git_sync.worktree_gate`.

    Returns None on success, else an error. A conflict is aborted at once, so
    the work tree never carries conflict markers into an indexed note. Dirty
    tracked files are refused up front: git would refuse them too, with no
    rebase to abort.
    """
    dirty = git_sync._run_git(vault_root, "status", "--porcelain", "--untracked-files=no", "--ignore-submodules=dirty")
    if dirty.returncode != 0 or (dirty.stdout or "").strip():
        return "rebase_refused: uncommitted changes to tracked files"
    proc = git_sync._run_git(vault_root, "rebase", upstream)
    if proc.returncode == 0:
        return None
    err = (proc.stderr or proc.stdout or "git rebase failed").strip()
    abort = git_sync._run_git(vault_root, "rebase", "--abort")
    if abort.returncode != 0:
        abort_err = (abort.stderr or abort.stdout or "").strip()[:200]
        err = f"{err} (rebase --abort also failed: {abort_err}; working tree may still be mid-rebase)"
    return f"rebase_conflict: {err}"


def replay_after_race(vault_root: Path, settings: git_sync.SyncSettings) -> dict[str, Any] | None:
    """Fetch and rebase after a lost push race. None on success, else the failed result."""
    from apo_engine.atomic_io import NoteLockTimeout

    fetch = git_sync._run_git_network(vault_root, "fetch", "--end-of-options")
    if fetch.returncode != 0:
        err = (fetch.stderr or fetch.stdout or "git fetch failed").strip()
        return git_sync._network_failure(vault_root, err, "fetch_failed")
    upstream = _upstream(vault_root, settings)
    if upstream is None:
        err = "push rejected and the branch has no upstream to rebase onto"
        git_sync._block(vault_root, err)
        return {"ok": False, "error": "no_upstream", "message": err, "status": git_sync.read_status(vault_root)}
    try:
        with git_sync.worktree_gate(vault_root):
            # A note written since our commit would make git refuse the rebase.
            local = git_sync._commit_local(vault_root, while_blocked=True)
            rebase_err = rebase_local_onto(vault_root, upstream) if local["ok"] else None
    except NoteLockTimeout as e:
        return git_sync._busy(vault_root, e)
    if not local["ok"]:
        return local
    if rebase_err:
        git_sync._block(vault_root, rebase_err)
        return {"ok": False, "error": "rebase_conflict", "message": rebase_err[:500], "status": git_sync.read_status(vault_root)}
    return None


def heal_block(vault_root: Path) -> dict[str, Any]:
    """Self-heal probe for a blocked vault; the caller holds ``_lock_for``.

    1. Commit pending writes locally (refused while git is mid-operation).
    2. Fetch.
    3. Diverged → rebase local commits onto the upstream (a conflict aborts);
       behind → fast-forward; ahead or equal → nothing to do.
    4. Push any backlog, then unblock.

    The vault stays blocked until step 4 succeeds, so a failure anywhere keeps
    the original ``blocked_at``, backs off further and does not notify again.
    A vault someone fixed by hand passes straight through. Work-tree steps run
    under :func:`git_sync.worktree_gate`; fetch and push do not.
    """
    from apo_engine.atomic_io import NoteLockTimeout

    settings = git_sync.sync_settings(vault_root)
    before = git_sync.read_status(vault_root)
    if before.get("state") != "blocked":
        return {"ok": True, "healed": False, "status": before}
    original_error = str(before.get("error") or "")

    def still_blocked(code: str, err: str, *, record: str | None = None) -> dict[str, Any]:
        git_sync._block(vault_root, record or err)
        return {"ok": False, "healed": False, "error": code, "message": err[:500], "status": git_sync.read_status(vault_root)}

    def busy(result: dict[str, Any]) -> dict[str, Any]:
        # Not a failed probe: try again after the base delay, reason and count unchanged.
        st = git_sync.read_status(vault_root)
        st["next_retry_at"] = (git_sync._utcnow() + timedelta(seconds=git_sync._BLOCKED_BASE_DELAY_S)).isoformat(timespec="seconds")
        return {**result, "healed": False, "status": git_sync.write_status(vault_root, st)}

    try:
        with git_sync.worktree_gate(vault_root):
            local = git_sync._commit_local(vault_root, while_blocked=True)
        if not local["ok"]:
            return {**local, "healed": False}
        committed = bool(local["committed"])

        fetch = git_sync._run_git_network(vault_root, "fetch", "--end-of-options")
        if fetch.returncode != 0:
            err = (fetch.stderr or fetch.stdout or "git fetch failed").strip()
            # An outage says nothing about why the vault blocked: keep that reason.
            keep = original_error if git_sync._is_transient_network_error(err) else None
            return still_blocked("fetch_failed", err, record=keep)

        upstream = _upstream(vault_root, settings)
        relation = _ahead_behind(vault_root, upstream) if upstream else None
        if upstream is None or relation is None:
            return still_blocked("no_upstream", f"cannot compare HEAD with {upstream or 'an upstream branch'}")

        with git_sync.worktree_gate(vault_root):
            # Notes may have been written during the fetch.
            local = git_sync._commit_local(vault_root, while_blocked=True)
            if not local["ok"]:
                return {**local, "healed": False}
            committed = committed or bool(local["committed"])
            ahead, behind = _ahead_behind(vault_root, upstream) or relation
            if ahead and behind:
                rebase_err = rebase_local_onto(vault_root, upstream)
                if rebase_err:
                    return still_blocked("rebase_conflict", rebase_err)
                how = f"rebased {ahead} local commit(s) onto {upstream} (+{behind})"
            elif behind:
                ff = git_sync._run_git(vault_root, "merge", "--ff-only", upstream)
                if ff.returncode != 0:
                    err = (ff.stderr or ff.stdout or "git merge --ff-only failed").strip()
                    return still_blocked("pull_failed", err)
                how = f"fast-forwarded {behind} commit(s) from {upstream}"
            else:
                how = f"already up to date with {upstream} (ahead {ahead})"
    except NoteLockTimeout as e:
        return busy(git_sync._busy(vault_root, e))

    pushed = False
    if ahead and settings.auto_push:
        push_result = git_sync._push(vault_root, settings)
        if push_result.get("error") == "busy":
            return busy(push_result)
        if not push_result["ok"]:
            return {**push_result, "healed": False}
        pushed = True

    st = git_sync.read_status(vault_root)
    at = git_sync._utcnow().isoformat(timespec="seconds")
    st["state"] = "ok"
    st["error"] = None
    st["blocked_at"] = None
    git_sync._clear_offline(st)
    st["last_pull"] = {"at": at, "ok": True, "summary": f"self-heal: {how}"}
    st["last_heal"] = {"at": at, "summary": how, "cleared_error": original_error[:400]}
    git_sync.write_status(vault_root, st)
    return {
        "ok": True,
        "healed": True,
        "summary": how,
        "committed": committed,
        "pushed": pushed,
        "status": git_sync.read_status(vault_root),
    }


class SelfHeal:
    """The watcher's self-heal probes for one vault: when the next may run, and its outcome.

    A probe that raises (a local git step timed out, the status file cannot be written)
    backs off like one that fails. That clock is also kept in memory, because recording
    it in the status file may be the very thing that fails.
    """

    def __init__(self, vault_root: Path, label: str) -> None:
        self.root = vault_root
        self.label = label
        self.reset()

    def reset(self) -> None:
        """Forget earlier errors: the vault is not blocked, or a probe ran to its end."""
        self._errors = 0
        self._not_before = 0.0  # monotonic

    def due(self, status: dict[str, Any]) -> bool:
        return git_sync.blocked_retry_due(status) and time.monotonic() >= self._not_before

    def run(self, blocked: dict[str, Any]) -> None:
        """Run one probe for a vault whose status is ``blocked`` and log the outcome."""
        with git_sync._lock_for(self.root):
            try:
                result = heal_block(self.root)
            except Exception:
                self._not_before = time.monotonic() + git_sync.blocked_backoff_seconds(self._errors)
                self._errors += 1
                try:
                    if git_sync.is_blocked(self.root):  # keep the reason it blocked
                        git_sync._block(self.root, str(blocked.get("error") or "self-heal failed"))
                except OSError as e:
                    git_sync.logger.warning("[%s] git-sync self-heal: cannot record the failed probe: %s", self.label, e)
                raise
        self.reset()
        if result.get("healed"):
            git_sync.logger.info(
                "[%s] git-sync self-heal: unblocked, %s%s",
                self.label,
                result.get("summary"),
                " (pushed backlog)" if result.get("pushed") else "",
            )
            return
        st = result.get("status") or {}
        git_sync.logger.warning(
            "[%s] git-sync self-heal: still %s (%s), next try %s: %s",
            self.label,
            st.get("state"),
            result.get("error"),
            st.get("next_retry_at"),
            result.get("message"),
        )
