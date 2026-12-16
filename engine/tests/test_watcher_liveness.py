"""F9: watcher liveness comes from watch.lock, not only the launchd pid file."""

from __future__ import annotations

import fcntl
import os
from pathlib import Path

from apo_engine import ops_admin


def test_hand_started_watcher_without_pid_file_is_running(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCH_PID_DIR", str(tmp_path))
    monkeypatch.setattr(ops_admin, "WATCH_PID_FILE", tmp_path / "watch.pid")
    lock = tmp_path / "watch.lock"
    assert ops_admin.watcher_status()["running"] is False
    fd = open(lock, "a+", encoding="utf-8")  # what watch._acquire_watch_lock holds
    try:
        fcntl.flock(fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        st = ops_admin.watcher_status()
        assert st["running"] is True and st["detected_by"] == "watch.lock"
        assert not (tmp_path / "watch.pid").exists()
    finally:
        fd.close()
    assert ops_admin.watcher_status()["running"] is False  # lock released = not running


def test_probe_does_not_keep_the_lock(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCH_PID_DIR", str(tmp_path))
    (tmp_path / "watch.lock").write_text("", encoding="utf-8")
    assert ops_admin.watch_lock_held() is False
    fd = os.open(tmp_path / "watch.lock", os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)  # would fail if the probe held it
    finally:
        os.close(fd)
