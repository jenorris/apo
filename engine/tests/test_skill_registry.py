from __future__ import annotations

import datetime as dt
import tempfile
import unittest
from pathlib import Path

from apo_engine.ext.lint import skill_registry


def _write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


SKILL_DUP = """---
okf_type: Skill
name: graphify
status: active
upstream: "[[resources/upstreams/graphify]]"
installs:
  - {host: claude, path: /a/graphify, sha: aaa}
  - {host: claude, path: /b/graphify, sha: aaa}
---
# graphify
"""

SKILL_DRIFT = SKILL_DUP.replace("sha: aaa}\n---", "sha: bbb}\n---")

SKILL_RETIRED = """---
okf_type: Skill
name: hermes-agent
status: retired
upstream: https://github.com/NousResearch/hermes-agent
installs:
  - {host: claude, path: /c/hermes-agent, sha: ccc}
---
"""

SKILL_NO_UPSTREAM = """---
okf_type: Skill
name: gooseworks
status: active
upstream: unknown
installs:
  - {host: claude, path: /d/gooseworks, sha: ddd}
---
"""

UPSTREAM = """---
okf_type: Upstream
title: "Upstream: x/y"
url: https://github.com/x/y
kind: skill-pack
pin: abc123
cadence: {cadence}
{checked}
---
"""


class SkillFlawsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def codes(self, flaws):
        return sorted(f.code for f in flaws)

    def test_identical_duplicate_install_is_info(self):
        _write(self.root, "services/skills/graphify.md", SKILL_DUP)
        flaws = skill_registry.skill_flaws(self.root, vault="grid")
        self.assertEqual(self.codes(flaws), ["skill.duplicate_install"])
        self.assertEqual(flaws[0].severity, "info")
        self.assertEqual(flaws[0].evidence["paths"], ["/a/graphify", "/b/graphify"])

    def test_drifted_duplicate_install_is_warn(self):
        _write(self.root, "services/skills/graphify.md", SKILL_DRIFT)
        flaws = skill_registry.skill_flaws(self.root)
        self.assertEqual(flaws[0].severity, "warn")
        self.assertEqual(flaws[0].evidence["shas"], ["aaa", "bbb"])

    def test_retired_still_installed(self):
        _write(self.root, "services/skills/hermes-agent.md", SKILL_RETIRED)
        flaws = skill_registry.skill_flaws(self.root)
        self.assertEqual(self.codes(flaws), ["skill.retired_installed"])
        self.assertEqual(flaws[0].severity, "warn")

    def test_deprecated_still_installed_is_info(self):
        _write(
            self.root,
            "services/skills/hermes-agent.md",
            SKILL_RETIRED.replace("status: retired", "status: deprecated"),
        )
        flaws = skill_registry.skill_flaws(self.root)
        self.assertEqual(self.codes(flaws), ["skill.deprecated_installed"])
        self.assertEqual(flaws[0].severity, "info")

    def test_no_upstream_suggests_local(self):
        _write(self.root, "services/skills/gooseworks.md", SKILL_NO_UPSTREAM)
        flaws = skill_registry.skill_flaws(self.root)
        self.assertEqual(self.codes(flaws), ["skill.no_upstream"])
        self.assertEqual(flaws[0].suggested_op["frontmatter_patch"], {"upstream": "local"})

    def test_duplicate_record(self):
        _write(self.root, "services/skills/a.md", SKILL_NO_UPSTREAM.replace("unknown", "local"))
        _write(self.root, "services/skills/b.md", SKILL_NO_UPSTREAM.replace("unknown", "local"))
        self.assertEqual(
            self.codes(skill_registry.skill_flaws(self.root)),
            ["skill.duplicate_record", "skill.duplicate_record"],
        )

    def test_folder_scope_and_other_types_ignored(self):
        _write(self.root, "services/skills/hermes-agent.md", SKILL_RETIRED)
        _write(self.root, "notes/plain.md", "---\nokf_type: Note\nname: x\n---\n")
        self.assertEqual(skill_registry.skill_flaws(self.root, folder="notes"), [])
        self.assertEqual(len(skill_registry.skill_flaws(self.root, folder="services")), 1)


class UpstreamFlawsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.today = dt.date(2026, 11, 28)

    def tearDown(self):
        self._tmp.cleanup()

    def run_with(self, cadence, checked):
        _write(
            self.root,
            "resources/upstreams/y.md",
            UPSTREAM.format(cadence=cadence, checked=checked),
        )
        return skill_registry.upstream_flaws(self.root, today=self.today)

    def test_weekly_overdue(self):
        flaws = self.run_with("weekly", "checked_at: '2026-11-01'")
        self.assertEqual([f.code for f in flaws], ["upstream.overdue"])
        self.assertEqual(flaws[0].evidence["due"], "2026-11-08")
        self.assertEqual(flaws[0].evidence["days_overdue"], 20)

    def test_weekly_fresh(self):
        self.assertEqual(self.run_with("weekly", "checked_at: '2026-11-25'"), [])

    def test_never_checked(self):
        self.assertEqual(
            [f.code for f in self.run_with("monthly", "")], ["upstream.never_checked"]
        )

    def test_manual_cadence_not_enforced(self):
        self.assertEqual(self.run_with("manual", ""), [])


class DeriveKnownSkillsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.atlas = Path(self._tmp.name) / "atlas"
        self.grid = Path(self._tmp.name) / "grid"
        _write(self.grid, "services/skills/hermes-agent.md", SKILL_RETIRED)
        _write(self.grid, "services/skills/graphify.md", SKILL_DUP)

    def tearDown(self):
        self._tmp.cleanup()

    def test_no_contract_is_no_op(self):
        self.assertIsNone(skill_registry.derive_known_skills(self.atlas, vault="atlas"))

    def test_contract_pulls_names_from_other_vault_plus_also_known(self):
        _write(
            self.atlas,
            "system/contracts/skill-contract.schema.yaml",
            "derive_known_skills: true\n"
            "known_skill_vaults: [grid, missing]\n"
            "also_known: [code-review]\n",
        )
        roots = {"grid": self.grid}
        names = skill_registry.derive_known_skills(
            self.atlas, vault="atlas", resolve_root=roots.get
        )
        self.assertEqual(names, ["code-review", "graphify", "hermes-agent"])

    def test_contract_off_flag_is_no_op(self):
        _write(
            self.atlas,
            "system/contracts/skill-contract.schema.yaml",
            "derive_known_skills: false\n",
        )
        self.assertIsNone(skill_registry.derive_known_skills(self.atlas, vault="atlas"))


if __name__ == "__main__":
    unittest.main()


class RecordNameTest(unittest.TestCase):
    def test_skill_md_without_name_uses_directory(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            _write(root, "services/windmill-mcp-usage/SKILL.md", "---\nokf_type: Skill\nupstream: unknown\n---\n")
            flaws = skill_registry.skill_flaws(root)
            self.assertEqual(flaws[0].evidence["name"], "windmill-mcp-usage")
