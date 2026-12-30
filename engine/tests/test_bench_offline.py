"""The agent bench's offline checks run as part of the suite: fixtures build, new-task ground truth holds,
checkers accept right answers and reject wrong ones, write checkers fail on an untouched vault, the loop
plumbing works against a scripted stand-in, and the vault CLI runs against the bench fixture.

Each check runs in its own process (the bench harness sets HOME and vault env for the process).
No model server is called.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parents[1]
BENCH = ENGINE / "benchmarks" / "sql_bakeoff"


def _run(*args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONPATH": str(ENGINE / "src")}
    return subprocess.run([sys.executable, *args], capture_output=True, text=True, env=env, timeout=600)


@pytest.mark.parametrize("suite", ["base", "hard", "family", "history", "multi", "restraint"])
def test_bench_suite_offline(suite):
    p = _run(str(BENCH / "validate.py"), "--suites", suite)
    assert p.returncode == 0, p.stdout[-2000:] + p.stderr[-2000:]


def test_bench_scale_keeps_ground_truth():
    p = _run(str(BENCH / "validate.py"), "--suites", "hard", "--scales", "0,300")
    assert p.returncode == 0 and "battery same as scale 0" in p.stdout, p.stdout[-2000:] + p.stderr[-2000:]


def test_bench_cli_offline():
    p = _run(str(BENCH / "cli_offline.py"))
    assert p.returncode == 0, p.stdout[-2000:] + p.stderr[-2000:]


def test_has_writes_covers_every_suite():
    import importlib
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks" / "sql_bakeoff"))
    bench = importlib.import_module("bench")
    assert set(bench.HAS_WRITES) == set(bench.ALL_SUITES)
