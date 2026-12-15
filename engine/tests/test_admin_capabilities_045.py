"""0.45 apo_admin capabilities: status, lint_fix, vault_clone, import_note."""

from __future__ import annotations

import unittest

from apo_engine import apo_admin


class AdminCapabilitiesTest(unittest.TestCase):
    def _invoke(self, name, params=None, confirm=False):
        calls = []
        handlers = {name: lambda p, **k: calls.append(p) or {"ok": True}}
        out = apo_admin.admin_invoke(name, parameters=params or {}, confirm=confirm, handlers=handlers)
        return out, calls

    def test_lint_fix_and_import_need_confirm(self):
        for name in ("lint_fix", "import_note"):
            out, calls = self._invoke(name, {"src": "/x.md", "dst": "a.md"})
            self.assertEqual(out["error"], "confirm_required", name)
            self.assertEqual(calls, [])
            out, calls = self._invoke(name, {"src": "/x.md", "dst": "a.md"}, confirm=True)
            self.assertTrue(out["ok"], out)

    def test_vault_clone_dry_run_needs_no_confirm(self):
        out, _ = self._invoke("vault_clone", {"to": "b", "dry_run": True})
        self.assertTrue(out["ok"], out)
        out, _ = self._invoke("vault_clone", {"to": "b"})
        self.assertEqual(out["error"], "confirm_required")

    def test_status_is_listed_and_memory_status_is_gone(self):
        names = {c["name"] for c in apo_admin.admin_list()["capabilities"]}
        self.assertTrue({"status", "lint_fix", "vault_clone", "import_note"} <= names)
        self.assertEqual(apo_admin.admin_describe("memory_status")["error"], "bad_name")

    def test_reindex_deferred_is_gone(self):
        self.assertNotIn("reindex_deferred", apo_admin.ADMIN_NAMES)



class LintFixReadOnlyTest(unittest.TestCase):
    """lint fix=true honours a read_only mount, like every other mutator."""

    def test_fix_on_read_only_vault_is_refused_and_files_untouched(self):
        import shutil
        import tempfile
        from pathlib import Path
        from unittest import mock

        from apo_engine import ops_common, vaults
        from apo_engine.ops_vault import vault_op

        tmp = Path(tempfile.mkdtemp(prefix="apo-ro-lint-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        root = tmp / "ro"
        root.mkdir()
        note = root / "n.md"
        note.write_text("---\ntitle: n\n---\n\nbody   \n", encoding="utf-8")
        before = note.read_bytes()
        binding = vaults.VaultBinding("ro", root, tmp / "ro.db", "ro", read_only=True)
        with mock.patch.object(ops_common.vaults, "load_bindings", return_value=("ro", {"ro": binding})):
            out = vault_op("lint", vault="ro", fix=True, confirm=True, _route="admin")
        self.assertFalse(out.get("ok"), out)
        self.assertEqual(out.get("error"), "read_only_vault")
        self.assertEqual(note.read_bytes(), before)


class AdminParameterTest(unittest.TestCase):
    def test_string_false_is_false(self):
        self.assertFalse(apo_admin.flag("false"))
        self.assertFalse(apo_admin.flag("0"))
        self.assertTrue(apo_admin.flag("true"))
        self.assertTrue(apo_admin.flag(True))
        with self.assertRaises(ValueError):
            apo_admin.flag("maybe", "force")

    def test_dry_run_false_string_needs_confirm(self):
        out = apo_admin.admin_invoke("vault_clone", parameters={"to": "b", "dry_run": "false"},
                                     confirm=False, handlers={"vault_clone": lambda p, **k: {"ok": True}})
        self.assertEqual(out["error"], "confirm_required")

    def test_bad_values_are_bad_parameters(self):
        def handler(p, **k):
            int(p["limit"])
            return {"ok": True}

        out = apo_admin.admin_invoke("status", parameters={"limit": "abc"}, confirm=True,
                                     handlers={"status": handler})
        self.assertEqual(out["error"], "bad_parameters")

if __name__ == "__main__":
    unittest.main()
