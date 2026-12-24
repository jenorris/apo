"""apo_engine.extensions: discovery, APO_EXTENSIONS selection, requires order (D24)."""

from __future__ import annotations

import os
import unittest
from unittest import mock

from apo_engine import extensions as ex


def _ext(name: str, requires: tuple[str, ...] = (), text: str = "") -> ex.Extension:
    cls = type(
        f"E_{name}",
        (ex.Extension,),
        {"name": name, "requires": requires, "summary": f"{name} ext", "instructions": lambda self: text},
    )
    return cls()


class _EP:
    def __init__(self, name, obj=None, error=None):
        self.name, self._obj, self._error = name, obj, error

    def load(self):
        if self._error:
            raise self._error
        return self._obj


class SelectionTest(unittest.TestCase):
    def test_parse(self):
        self.assertIsNone(ex.parse_selection(None))
        self.assertIsNone(ex.parse_selection(" All "))
        self.assertEqual(ex.parse_selection("none"), set())
        self.assertEqual(ex.parse_selection("okf, lint,"), {"okf", "lint"})


class ResolveTest(unittest.TestCase):
    def test_requires_order_and_name_ties(self):
        found = [_ext("lint", ("okf",)), _ext("okf"), _ext("auth"), _ext("history", ("okf",))]
        loaded, skipped = ex.resolve(found, None)
        self.assertEqual([e.name for e in loaded], ["auth", "okf", "history", "lint"])
        self.assertEqual(skipped, [])

    def test_none_loads_nothing(self):
        loaded, skipped = ex.resolve([_ext("okf"), _ext("git")], set())
        self.assertEqual(loaded, [])
        self.assertEqual({s.name for s in skipped}, {"okf", "git"})

    def test_missing_requirement_skips_dependents_transitively(self):
        found = [_ext("okf"), _ext("lint", ("okf",)), _ext("x", ("lint",))]
        loaded, skipped = ex.resolve(found, {"lint", "x"})
        self.assertEqual(loaded, [])
        reasons = {s.name: s.reason for s in skipped}
        self.assertEqual(reasons["lint"], "requires okf")
        self.assertEqual(reasons["x"], "requires lint")

    def test_unknown_selection_is_reported(self):
        _, skipped = ex.resolve([_ext("okf")], {"okf", "nope"})
        self.assertIn(ex.Skipped("nope", "not installed"), skipped)

    def test_cycle_is_skipped(self):
        loaded, skipped = ex.resolve([_ext("a", ("b",)), _ext("b", ("a",))], None)
        self.assertEqual(loaded, [])
        self.assertEqual({s.reason for s in skipped}, {"requires cycle"})


class RegistryTest(unittest.TestCase):
    def tearDown(self):
        ex.reset()

    def _with_entry_points(self, eps, env=None):
        ex.reset()
        environ = {k: v for k, v in os.environ.items() if k != ex.ENV}
        if env is not None:
            environ[ex.ENV] = env
        with mock.patch.dict(os.environ, environ, clear=True), \
                mock.patch.dict(ex.BUILTINS, clear=True), \
                mock.patch.object(ex.metadata, "entry_points", return_value=eps):
            return ex.registry()

    def test_discovers_classes_and_factories(self):
        okf = _ext("okf")
        reg = self._with_entry_points([_EP("okf", type(okf)), _EP("git", lambda: _ext("git"))])
        self.assertEqual(reg.names(), ["git", "okf"])
        self.assertIn("okf", reg)
        self.assertIsNone(reg.get("history"))

    def test_broken_or_bad_entry_points_do_not_stop_core(self):
        reg = self._with_entry_points(
            [_EP("bad", error=ImportError("boom")), _EP("notext", object()), _EP("git", lambda: _ext("git"))]
        )
        self.assertEqual(reg.names(), ["git"])
        reasons = {s.name: s.reason for s in reg.skipped}
        self.assertIn("boom", reasons["bad"])
        self.assertIn("load failed", reasons["notext"])

    def test_duplicate_names_keep_the_first(self):
        reg = self._with_entry_points([_EP("a", lambda: _ext("git")), _EP("b", lambda: _ext("git"))])
        self.assertEqual(reg.names(), ["git"])
        self.assertEqual(reg.skipped[0].reason, "duplicate name (entry point 'b')")

    def test_env_selects(self):
        eps = [_EP("okf", lambda: _ext("okf")), _EP("git", lambda: _ext("git"))]
        self.assertEqual(self._with_entry_points(eps, env="okf").names(), ["okf"])
        reg = self._with_entry_points(eps, env="none")
        self.assertEqual(reg.names(), [])
        self.assertEqual(reg.status()["selection"], "none")

    def test_status_shape(self):
        reg = self._with_entry_points([_EP("okf", lambda: _ext("okf"))], env="okf,nope")
        st = reg.status()
        self.assertEqual(st["loaded"][0]["name"], "okf")
        self.assertEqual(st["loaded"][0]["summary"], "okf ext")
        self.assertIn("version", st["loaded"][0])
        self.assertEqual(st["skipped"], [{"name": "nope", "reason": "not installed"}])

    def test_instructions_append_loaded_fragments_in_order(self):
        eps = [_EP("lint", lambda: _ext("lint", ("okf",), "Lint: flaws[].")),
               _EP("okf", lambda: _ext("okf", (), "OKF: typed notes.")),
               _EP("git", lambda: _ext("git"))]
        self._with_entry_points(eps)
        self.assertEqual(ex.instructions(" Core. "), "Core. OKF: typed notes. Lint: flaws[].")

    def test_no_extensions_leaves_core_instructions_unchanged(self):
        self._with_entry_points([])
        self.assertEqual(ex.instructions("Core text."), "Core text.")


class BuiltinsTest(unittest.TestCase):
    def tearDown(self):
        ex.reset()

    def test_table_matches_pyproject(self):
        import tomllib
        from pathlib import Path

        data = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(ex.BUILTINS, data["project"]["entry-points"][ex.ENTRY_POINT_GROUP])

    def test_builtins_load_when_installed_metadata_is_stale(self):
        environ = {k: v for k, v in os.environ.items() if k != ex.ENV}
        for eps in ([], [_EP("git", lambda: _ext("git"))]):
            ex.reset()
            with mock.patch.dict(os.environ, environ, clear=True), \
                    mock.patch.object(ex.metadata, "entry_points", return_value=eps), \
                    self.assertLogs(ex.logger, "WARNING") as log:
                self.assertEqual(set(ex.registry().names()), set(ex.BUILTINS))
            self.assertIn("uv sync", "\n".join(log.output))

    def test_a_builtin_that_fails_to_load_is_reported(self):
        ex.reset()
        environ = {k: v for k, v in os.environ.items() if k != ex.ENV}
        with mock.patch.dict(os.environ, environ, clear=True), \
                mock.patch.dict(ex.BUILTINS, {"git": "apo_engine.nope:Nope"}, clear=True), \
                mock.patch.object(ex.metadata, "entry_points", return_value=[]):
            reg = ex.registry()
        self.assertEqual([s.name for s in reg.skipped], ["git"])


class StatusReportsExtensionsTest(unittest.TestCase):
    def test_apo_admin_status_has_extensions(self):
        from apo_engine.mcp import server

        out = server._status_sync()
        self.assertIn("extensions", out)
        self.assertEqual(set(out["extensions"]) - {"skipped"}, {"selection", "loaded"})


if __name__ == "__main__":
    unittest.main()
