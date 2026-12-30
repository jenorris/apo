"""Git extension: vault git sync, ``ref=`` reads and search at a git tip, ``git log`` in history."""

from __future__ import annotations

import threading
from typing import Any

from apo_engine.extensions import Extension


class GitExtension(Extension):
    name = "git"
    summary = "Git: commit/push/pull sync (git-contract), read_note/search_notes ref=, list_refs, git log in history."

    def __init__(self) -> None:
        self._controllers: dict[str, Any] = {}
        self._lock = threading.Lock()

    def instructions(self) -> str:
        return "ref= reads a git tip; never on writes."

    def services(self) -> dict[str, Any]:
        from apo_engine.ext.git import api

        return {"git": api}

    def contract_checkers(self) -> dict[str, Any]:
        from apo_engine.ext.git.git_contract import check_contract

        return {"git-contract": check_contract}

    def watch_hooks(self, binding: Any, *, verbose: bool = False) -> list[tuple[str, Any]]:
        from apo_engine import watch_health
        from apo_engine.ext.git.git_sync import VaultSyncController

        root = binding.root  # the watcher keys apo_writes on the same unresolved root
        ctl = VaultSyncController(root, verbose=verbose, label=binding.name)
        with self._lock:
            self._controllers[str(root)] = ctl
        return [(watch_health.GIT_SYNC, lambda *, index_busy: ctl.tick(index_busy=index_busy))]

    def on_event(self, name: str, payload: dict[str, Any]) -> None:
        # The watcher saw Apo's own writes land: arm the commit debounce.
        if name == "apo_writes":
            with self._lock:
                ctl = self._controllers.get(str(payload.get("root")))
            if ctl is not None:
                ctl.note_apo_writes()
