from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _manual_status_run(
    tmp_path: Path,
    *,
    canonical: str = "",
    legacy: str = "",
    canonical_reconcile: str = "",
    legacy_reconcile: str = "",
    extra: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    script = tmp_path / "watch.sh"
    script.write_text((ROOT / "watch.sh").read_text(encoding="utf-8"))
    env = os.environ.copy()
    for key in (
        "APO_WATCH_INTERVAL",
        "WATCH_INTERVAL",
        "APO_WATCH_RECONCILE_INTERVAL",
        "WATCH_RECONCILE_INTERVAL",
    ):
        env.pop(key, None)
    for key, value in (
        ("APO_WATCH_INTERVAL", canonical),
        ("WATCH_INTERVAL", legacy),
        ("APO_WATCH_RECONCILE_INTERVAL", canonical_reconcile),
        ("WATCH_RECONCILE_INTERVAL", legacy_reconcile),
    ):
        if value:
            env[key] = value
    env["WATCH_PID_DIR"] = str(tmp_path / "run")
    env.update(extra or {})
    return subprocess.run(
        ["bash", "-x", str(script), "status"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _launchd_run(
    tmp_path: Path,
    *,
    canonical: str = "",
    legacy: str = "",
    canonical_reconcile: str = "",
    legacy_reconcile: str = "",
    with_env_example: bool = False,
    extra: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    script = tmp_path / "launchd-watch.sh"
    script.write_text((ROOT / "launchd-watch.sh").read_text(encoding="utf-8"))
    if with_env_example:
        (tmp_path / ".env").write_text(
            (ROOT / ".env.example").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
    engine = tmp_path / "apo-engine"
    engine.write_text(
        "#!/bin/sh\n"
        'printf "args=%s\\n" "$*"\n'
        'printf "canonical=%s\\n" "${APO_WATCH_INTERVAL-}"\n'
        'printf "legacy=%s\\n" "${WATCH_INTERVAL-}"\n'
        'printf "canonical_reconcile=%s\\n" "${APO_WATCH_RECONCILE_INTERVAL-}"\n'
        'printf "legacy_reconcile=%s\\n" "${WATCH_RECONCILE_INTERVAL-}"\n',
        encoding="utf-8",
    )
    engine.chmod(0o755)
    notes = tmp_path / "notes"
    notes.mkdir()

    env = os.environ.copy()
    for key in (
        "APO_WATCH_INTERVAL",
        "WATCH_INTERVAL",
        "APO_WATCH_RECONCILE_INTERVAL",
        "WATCH_RECONCILE_INTERVAL",
    ):
        env.pop(key, None)
    for key, value in (
        ("APO_WATCH_INTERVAL", canonical),
        ("WATCH_INTERVAL", legacy),
        ("APO_WATCH_RECONCILE_INTERVAL", canonical_reconcile),
        ("WATCH_RECONCILE_INTERVAL", legacy_reconcile),
    ):
        if value:
            env[key] = value
    env.update(
        {
            "APO_ENGINE_BIN": str(engine),
            "APO_NOTES_ROOT": str(notes),
            "APO_INDEX": str(tmp_path / "index.db"),
            "APO_EMBED_BACKEND": "fastembed",
            "WATCH_PID_DIR": str(tmp_path / "run"),
        }
    )
    env.update(extra or {})
    return subprocess.run(
        ["bash", str(script)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_launchd_passes_the_canonical_interval(tmp_path: Path) -> None:
    result = _launchd_run(tmp_path, canonical="17")
    assert result.returncode == 0, result.stderr
    assert "args=watch --interval 17" in result.stdout


def test_launchd_ignores_the_pre_1_0_generic_names(tmp_path: Path) -> None:
    result = _launchd_run(tmp_path, legacy="18", legacy_reconcile="901", with_env_example=True)
    assert result.returncode == 0, result.stderr
    assert "args=watch --interval 30" in result.stdout
    assert "canonical_reconcile=900" in result.stdout


@pytest.mark.parametrize(("canonical", "legacy", "expected"), [("17", "", "17"), ("", "18", "30")])
def test_manual_wrapper_reads_only_the_canonical_interval(
    tmp_path: Path, canonical: str, legacy: str, expected: str
) -> None:
    result = _manual_status_run(tmp_path, canonical=canonical, legacy=legacy)
    assert result.returncode == 0
    assert "Watcher STOPPED" in result.stdout
    assert f"+ WATCH_INTERVAL_VALUE={expected}" in result.stderr


@pytest.mark.parametrize(
    ("old", "new"),
    [("APO_COLLECTION", "APO_RUNTIME_COLLECTION"), ("APO_COLLECTION_ROOT", "APO_VAULTS_ROOT")],
)
def test_wrappers_refuse_renamed_apo_names(tmp_path: Path, old: str, new: str) -> None:
    for result in (
        _manual_status_run(tmp_path, extra={old: "x"}),
        _launchd_run(tmp_path, extra={old: "x"}),
    ):
        assert result.returncode != 0
        assert f"{old} was renamed {new}" in result.stderr


def test_wrappers_and_example_use_canonical_names_only() -> None:
    for name in ("watch.sh", "launchd-watch.sh", ".env.example"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "${WATCH_INTERVAL:" not in text and "${WATCH_INTERVAL-" not in text
        assert "${WATCH_RECONCILE_INTERVAL" not in text
