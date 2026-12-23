"""Bench job planning: --resume keeps finished rows and retries crashes; HTTP 4xx is a failure, not a crash;
model profiles; --write-tasks alone skips reads. No model server is called."""
from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
BENCH = ENGINE / "benchmarks" / "sql_bakeoff"
sys.path.insert(0, str(BENCH))
J = importlib.import_module("jobs")


def _rows(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def test_fresh_plan_is_every_repeat_round_by_round():
    assert J.plan("", ["a", "b"], ["v1"], 2, resume=False) == [("a", "v1"), ("b", "v1"), ("a", "v1"), ("b", "v1")]


def test_resume_keeps_finished_rows_and_retries_crashes(tmp_path):
    out = tmp_path / "reads.jsonl"
    _rows(out, [
        {"task": "a", "arm": "v1", "passed": True, "detail": ""},
        {"task": "a", "arm": "v1", "passed": False, "detail": "missing x"},
        {"task": "b", "arm": "v1", "passed": False, "detail": "worker crashed"},
        {"task": "b", "arm": "v1", "passed": False, "detail": "model server HTTP 400 (run failed)"},
    ])
    jobs = J.plan(str(out), ["a", "b"], ["v1"], 3, resume=True)
    assert sorted(jobs) == [("a", "v1"), ("b", "v1"), ("b", "v1")]
    kept = [json.loads(ln) for ln in out.read_text(encoding="utf-8").splitlines()]
    assert len(kept) == 3 and not any(J.is_crash(r) for r in kept)


def test_resume_without_a_file_runs_everything(tmp_path):
    assert len(J.plan(str(tmp_path / "none.jsonl"), ["a"], ["v1"], 4, resume=True)) == 4


def test_http_4xx_is_a_failed_run_not_a_crash():
    row = J.no_result_row("a", "v1", "Traceback…\nSystemExit: model server HTTP 400: context overflow", {})
    assert (row["passed"], row["http_status"]) == (False, 400)
    assert not J.is_crash(row)


def test_http_5xx_and_connection_errors_are_crashes():
    for err in ("model server HTTP 500: boom", "ConnectionRefusedError: [Errno 61] Connection refused", ""):
        assert J.is_crash(J.no_result_row("a", "v1", err, {}))


def test_profile_sets_env_but_the_environment_wins(tmp_path, monkeypatch):
    bench = importlib.import_module("bench")
    prof = tmp_path / "models.json"
    prof.write_text(json.dumps({"m": {"thinking": True, "effort": "low"}}), encoding="utf-8")
    monkeypatch.setattr(bench, "PROFILES", prof)
    monkeypatch.delenv("BAKEOFF_THINKING", raising=False)
    monkeypatch.delenv("BAKEOFF_REASONING_EFFORT", raising=False)
    assert bench.profile_env("m") == {"BAKEOFF_THINKING": "1", "BAKEOFF_REASONING_EFFORT": "low"}
    monkeypatch.setenv("BAKEOFF_REASONING_EFFORT", "high")
    assert bench.profile_env("m") == {"BAKEOFF_THINKING": "1"}
    assert bench.profile_env("other") == {}


def test_resume_reuses_an_earlier_days_run_dir(tmp_path, monkeypatch):
    bench = importlib.import_module("bench")
    monkeypatch.setattr(bench, "RESULTS", tmp_path)
    for d in ("2026-12-20-m-t", "2026-12-21-m-t", "2026-12-22-m-t2"):
        (tmp_path / "bench" / d).mkdir(parents=True)
    assert bench.resume_date("m-t") == "2026-12-21"
    assert bench.resume_date("m-x") is None


def _dry(*args: str) -> str:
    env = {**os.environ, "PYTHONPATH": str(ENGINE / "src")}
    p = subprocess.run([sys.executable, str(BENCH / "bench.py"), *args, "--dry-run"],
                       capture_output=True, text=True, env=env, timeout=60)
    assert p.returncode == 0, p.stderr
    return p.stdout


def test_write_tasks_alone_skips_reads():
    out = _dry("hard", "--write-tasks", "wh_log_gate")
    assert "hard writes" in out and "hard reads" not in out


def test_resume_passes_through_to_the_runner():
    assert "--resume" in _dry("hard", "--tasks", "h8_deep", "--resume")
