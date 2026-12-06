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

    def test_status_is_listed_and_memory_status_says_deprecated(self):
        names = {c["name"] for c in apo_admin.admin_list()["capabilities"]}
        self.assertTrue({"status", "lint_fix", "vault_clone", "import_note"} <= names)
        self.assertIn("Deprecated", apo_admin.admin_describe("memory_status")["description"])

    def test_reindex_deferred_is_gone(self):
        self.assertNotIn("reindex_deferred", apo_admin.ADMIN_NAMES)


if __name__ == "__main__":
    unittest.main()
