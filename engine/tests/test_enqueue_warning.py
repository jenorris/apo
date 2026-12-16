"""OQ5: a failed index enqueue still writes, but the reply says search will lag."""

from __future__ import annotations

from pathlib import Path
from unittest import mock

from apo_engine import config, deferred, ops


def test_failed_enqueue_is_reported(tmp_path: Path):
    vault = tmp_path / "v"
    vault.mkdir()
    with mock.patch.object(config, "NOTES_ROOT", vault), mock.patch.object(config, "INDEX_PATH", tmp_path / "i.db"), \
            mock.patch.object(deferred, "enqueue_index", side_effect=OSError("disk full")):
        out = ops.write_note("a.md", "# A\n")
    assert out["ok"] is True, out
    assert (vault / "a.md").exists()
    assert "index enqueue failed" in out["warning"]
    with mock.patch.object(config, "NOTES_ROOT", vault), mock.patch.object(config, "INDEX_PATH", tmp_path / "i.db"):
        again = ops.write_note("b.md", "# B\n")
    assert "index enqueue failed" not in (again.get("warning") or "")  # flag does not leak
