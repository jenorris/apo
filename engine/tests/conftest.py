"""Shared test isolation — no test may touch the real ~/.apo runtime directory.

Redirects deferred queues, tool-metrics SQLite, and the watcher PID probe into a
per-test tmp dir. Applies to unittest.TestCase tests too (autouse side effects).
"""
from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

# Session-wide fake HOME, set BEFORE apo_engine is imported. Several modules
# capture ``Path.home() / ".apo"`` at import time (vaults._FALLBACK_ID_STORE,
# metrics_backend.DEFAULT_EMBEDDED_PATH, deferred/tool_metrics DEFERRED_DIR), and
# some tests re-import apo_engine from scratch (test_mcp_server_vault_registry
# purges sys.modules), which re-evaluates those constants against the *real*
# home. A per-test monkeypatch cannot cover that; redirecting HOME can.
REAL_HOME = Path.home()
_SESSION_HOME = Path(tempfile.mkdtemp(prefix="apo-test-home-")).resolve()
atexit.register(shutil.rmtree, _SESSION_HOME, True)
os.environ["HOME"] = str(_SESSION_HOME)
os.environ["USERPROFILE"] = str(_SESSION_HOME)
# config.INDEX_PATH / NOTES_ROOT default to engine/index.db and ~/Notes when the
# env vars are unset — tests that never configure a vault would otherwise create
# engine/index.db in the source tree or read the developer's real notes.
# Host configuration must not reach the suite: `just test` loads the checkout's
# .env (embed backend, metrics backend, OTLP endpoint, strict deprecations, ...)
# and config reads it at import. Clear every APO_*/OTEL_* name first; tests that
# need one set it themselves. APO_UPDATE_REPLY_SHAPES is a test switch, not config:
# keep it so `APO_UPDATE_REPLY_SHAPES=1 just test tests/test_reply_shapes.py` works.
# APO_TEST_EXTENSIONS is the same kind of switch: the core-only CI job runs the
# suite with APO_TEST_EXTENSIONS=none, which becomes APO_EXTENSIONS here (D24 S6).
_TEST_EXTENSIONS = os.environ.get("APO_TEST_EXTENSIONS")
for _key in [k for k in os.environ if k.startswith(("APO_", "OTEL_")) and k not in ("APO_UPDATE_REPLY_SHAPES", "APO_TEST_EXTENSIONS")]:
    del os.environ[_key]
if _TEST_EXTENSIONS is not None:
    os.environ["APO_EXTENSIONS"] = _TEST_EXTENSIONS
os.environ["APO_INDEX"] = str(_SESSION_HOME / "default-index.db")
os.environ["APO_NOTES_ROOT"] = str(_SESSION_HOME / "default-notes")

import pytest  # noqa: E402

from apo_engine import (  # noqa: E402
    ops_admin,
    config,
    deferred,
    ops,
    vaults,
)
from apo_engine.ext.telemetry import tool_metrics  # noqa: E402


def engine_modules() -> dict:
    return {n: m for n, m in sys.modules.items() if n == "apo_engine" or n.startswith("apo_engine.")}


def restore_engine_modules(saved: dict) -> None:
    """Put back the ``saved`` engine modules and drop copies a re-import left behind.

    A module that is not in ``saved`` stays if it was imported normally: then its
    parent package has it as an attribute. A re-import builds new packages, so its
    leftovers are not on the original ones, and they hold references to other copies.
    """
    sys.modules.update(saved)
    for name, mod in engine_modules().items():
        parent, _, leaf = name.rpartition(".")
        if name not in saved and getattr(sys.modules.get(parent), leaf, None) is not mod:
            del sys.modules[name]


@pytest.fixture(autouse=True, scope="module")
def _original_engine_modules():
    """Some files re-import apo_engine to load the server under another environment.

    Left in place, the copies split later files: ``mock.patch`` and an import inside a
    test hit the copy, while names bound at collection still point at the original.
    """
    saved = engine_modules()
    yield
    restore_engine_modules(saved)


@pytest.fixture(autouse=True)
def _isolated_apo_runtime(tmp_path, tmp_path_factory, monkeypatch):
    runtime = tmp_path / "apo-runtime"
    monkeypatch.setattr(deferred, "DEFERRED_DIR", runtime)
    monkeypatch.setattr(tool_metrics, "DEFERRED_DIR", runtime)
    # Deterministic watcher state (missing pid file → not running) regardless of host.
    monkeypatch.setattr(ops_admin, "WATCH_PID_FILE", runtime / "watch.pid")
    monkeypatch.setenv("APO_DEFERRED_DIR", str(runtime))
    # watch.py's `_configure_logging` defaults its rotating log file under
    # `WATCH_PID_DIR` (falling back to `~/.apo`) — any test that exercises
    # `run_watch`/`_watch_one` (even with `_watch_one` mocked out) must not
    # open/rotate the real `~/.apo/watch.log`.
    monkeypatch.setenv("WATCH_PID_DIR", str(runtime))
    # A dev shell exporting APO_VAULTS must not leak real vaults into tests
    # (tests that need a registry set it explicitly).
    for key in (
        "APO_VAULTS",
        "APO_VAULT_PATHS",
        "APO_COLLECTION_ROOT",
        "APO_DEFAULT_VAULT",
    ):
        monkeypatch.delenv(key, raising=False)
    # Non-git vault roots in tests (plain tempdirs) hit compute_collection_id's
    # fallback path — must not write into the real ~/.apo/vault-ids.json.
    monkeypatch.setattr(vaults, "_FALLBACK_ID_STORE", runtime / "vault-ids.json")
    # Per-test default index + notes root (see session HOME block above). A fresh
    # path per test also avoids stale ``_schema_ready`` entries for a shared file.
    # The index dir is a sibling of ``tmp_path`` (not inside it) so tests that assert
    # on the exact contents of ``tmp_path`` still see what they created. The notes
    # root is deliberately never created: it only has to not be ``~/Notes``.
    defaults = tmp_path_factory.mktemp("apo-defaults")
    monkeypatch.setattr(config, "INDEX_PATH", defaults / "index.db")
    monkeypatch.setattr(config, "NOTES_ROOT", defaults / "notes")
    vaults._vault_id_cache.clear()
    # load_bindings() is cached (perf fix) — same leak risk as _vault_id_cache above.
    vaults.invalidate_bindings_cache()
    # read_usage_layout() is cached too — same leak risk, same fix.
    vaults._usage_layout_cache.clear()
    yield
    # Queued metrics events must land (or be dropped) before the runtime redirect is undone.
    tool_metrics.flush()


# --------------------------------------------------------------------------- #
# Extension requirements (D24 S6): skip a test whose extensions are not loaded,
# so `APO_TEST_EXTENSIONS=none` runs core alone. Sources: the marker
# @pytest.mark.extensions("okf", ...) and tests/extension_requirements.txt.
# --------------------------------------------------------------------------- #

_REQUIREMENTS = Path(__file__).with_name("extension_requirements.txt")


def _load_requirements() -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for line in _REQUIREMENTS.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip() if line.lstrip().startswith("#") else line.strip()
        if not line or "->" not in line:
            continue
        node, _, exts = line.rpartition(" -> ")
        out[node.strip()] = {e.strip() for e in exts.split(",") if e.strip()}
    return out


def pytest_configure(config) -> None:
    config.addinivalue_line("markers", "extensions(*names): the test needs these Apo extensions loaded")


def pytest_collection_modifyitems(config, items) -> None:
    from apo_engine import extensions as apo_extensions

    loaded = set(apo_extensions.registry().names())
    apo_extensions.reset()  # tests build their own registry views
    requirements = _load_requirements()
    for item in items:
        need = set(requirements.get(item.nodeid.split("[", 1)[0], ()))
        for mark in item.iter_markers("extensions"):
            need.update(mark.args)
        missing = sorted(need - loaded)
        if missing:
            item.add_marker(pytest.mark.skip(reason=f"needs extension(s) {', '.join(missing)}"))
