"""Core must not import extensions (D24). Every import counts, lazy ones included.

Extensions live under ``apo_engine.ext``; core reaches them only through the
registry in :mod:`apo_engine.extensions` (hooks and services). S0–S5 ratcheted an
allowlist of existing imports down to zero; S6 removed it.

Also checks ``extension_requirements.txt``: every listed test still exists.
"""

from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
PKG = ENGINE / "src" / "apo_engine"
REQUIREMENTS = Path(__file__).with_name("extension_requirements.txt")


def _module_names() -> dict[str, Path]:
    out = {}
    for p in PKG.rglob("*.py"):
        parts = p.relative_to(PKG).with_suffix("").parts
        if parts[-1] == "__init__":
            parts = parts[:-1]
        out[".".join(parts)] = p
    return out


def is_extension(module: str) -> bool:
    return module == "ext" or module.startswith("ext.")


def _resolve_from(name: str, path: Path, node: ast.ImportFrom) -> str:
    if node.level:
        pkg = name.split(".") if path.name == "__init__.py" else name.split(".")[:-1]
        pkg = pkg[: len(pkg) - (node.level - 1)] if node.level > 1 else pkg
        return ".".join([*pkg, *([node.module] if node.module else [])])
    mod = node.module or ""
    if mod == "apo_engine":
        return ""
    return mod[len("apo_engine.") :] if mod.startswith("apo_engine.") else "\0"


def core_to_extension_imports() -> set[tuple[str, str]]:
    mods = _module_names()
    pairs: set[tuple[str, str]] = set()
    for name, path in mods.items():
        if is_extension(name):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            targets: list[str] = []
            if isinstance(node, ast.ImportFrom):
                base = _resolve_from(name, path, node)
                if base == "\0":
                    continue
                targets = [f"{base}.{a.name}".strip(".") for a in node.names] + [base]
            elif isinstance(node, ast.Import):
                targets = [a.name[len("apo_engine.") :] for a in node.names if a.name.startswith("apo_engine.")]
            for t in targets:
                if t and is_extension(t):
                    pairs.add((name, t))
    return pairs


class ExtensionBoundaryTest(unittest.TestCase):
    def test_core_imports_no_extension(self):
        found = core_to_extension_imports()
        self.assertFalse(
            found,
            "core imports an extension (use a hook or service in apo_engine.extensions):\n"
            + "\n".join(f"  {a} -> {b}" for a, b in sorted(found)),
        )

    def test_registry_is_core(self):
        self.assertFalse(is_extension("extensions"))
        self.assertTrue(is_extension("ext.history.history_stamp"))

    def test_requirements_list_only_existing_tests(self):
        stale = []
        for line in REQUIREMENTS.read_text(encoding="utf-8").splitlines():
            if line.startswith("#") or "->" not in line:
                continue
            node = line.rpartition(" -> ")[0]
            file_part, *names = node.split("::")
            src = ENGINE / file_part
            text = src.read_text(encoding="utf-8") if src.is_file() else ""
            if not names or not re.search(rf"\bdef {re.escape(names[-1])}\b", text):
                stale.append(node)
        self.assertFalse(stale, "listed tests no longer exist:\n" + "\n".join(stale))

if __name__ == "__main__":
    unittest.main()
