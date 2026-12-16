"""The scoped bench arm's offline smoke (benchmarks/sql_bakeoff/scoped.py --smoke) passes.

Runs in a subprocess: the bench harness rewrites HOME and the vault env for its process.
No model server is called.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]


def test_scoped_bench_smoke_passes():
    env = {k: v for k, v in os.environ.items() if not k.startswith(("APO_", "OTEL_"))}
    env["PYTHONPATH"] = str(ENGINE / "src")
    p = subprocess.run([sys.executable, str(ENGINE / "benchmarks/sql_bakeoff/scoped.py"), "--smoke"],
                       capture_output=True, text=True, timeout=300, env=env, cwd=ENGINE)
    assert p.returncode == 0, p.stdout[-3000:] + p.stderr[-2000:]
    assert "FAIL" not in p.stdout
