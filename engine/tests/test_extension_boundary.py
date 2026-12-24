"""Core must not import extensions (D24). Ratchet until the allowlist is empty.

Every import counts, including lazy ``import`` statements inside functions:
a lazy import still couples core to the extension's code.

``EXTENSION_MODULES`` names the modules that belong to an extension family and
have not moved to ``apo_engine.ext`` yet; anything under ``apo_engine.ext`` is an
extension too. ``extension_boundary_allowlist.txt`` lists today's core → extension
imports as ``core_module -> extension_module`` lines. The test fails when

- a core module imports an extension and the pair is not allowlisted (new coupling:
  go through a hook in ``apo_engine.extensions`` instead), or
- an allowlisted pair no longer exists (delete the line, so the list only shrinks).

Regenerate the list (only when moving modules, never to admit new coupling):
``python tests/test_extension_boundary.py --write``.
"""

from __future__ import annotations

import ast
import re
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
PKG = ENGINE / "src" / "apo_engine"
ALLOWLIST = Path(__file__).with_name("extension_boundary_allowlist.txt")

# Family -> module-name pattern (relative to apo_engine). Mirrors the D24 plan;
# a family's line goes when its modules move under apo_engine.ext.
EXTENSION_MODULES = {
    "okf": r"okf(\..*)?|okf_cli|okf_types_admin|type_registry|type_discovery|type_profiles",
    "lint": r"note_lint|hygiene_apply|archival_contract|note_shape|skill_registry",
    "git": r"git_sync|git_contract|git_catalog|ref_catalog",
    "history": r"history_sidecar|history_stamp|history_migrate",
    "mermaid": r"mermaid_\w+",
    "projection": r"host_projection|vault_project|vault_desk",
    "telemetry": r"tool_metrics\w*|metrics_backend|otlp_backend|telemetry_ops",
    "rerank": r"rerank|search_eval",
    "auth": r"mcp_auth",
}
_EXT_RE = re.compile(r"^(ext(\..*)?|" + "|".join(f"(?:{p})" for p in EXTENSION_MODULES.values()) + r")$")


def _module_names() -> dict[str, Path]:
    out = {}
    for p in PKG.rglob("*.py"):
        parts = p.relative_to(PKG).with_suffix("").parts
        if parts[-1] == "__init__":
            parts = parts[:-1]
        out[".".join(parts)] = p
    return out


def is_extension(module: str) -> bool:
    return bool(_EXT_RE.match(module))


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
                for alias in node.names:
                    sub = f"{base}.{alias.name}".strip(".")
                    targets.append(sub if sub in mods else base)
            elif isinstance(node, ast.Import):
                targets = [a.name[len("apo_engine.") :] for a in node.names if a.name.startswith("apo_engine.")]
            for t in targets:
                while t and t not in mods:  # apo_engine.okf.contract.x -> okf.contract
                    t = t.rpartition(".")[0]
                if t and t != name and is_extension(t):
                    pairs.add((name, t))
    return pairs


def read_allowlist() -> set[tuple[str, str]]:
    out = set()
    for line in ALLOWLIST.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            src, _, dst = line.partition("->")
            out.add((src.strip(), dst.strip()))
    return out


def write_allowlist(pairs: set[tuple[str, str]]) -> None:
    header = (
        "# Core -> extension imports that exist today (D24). This list only shrinks:\n"
        "# route the call through apo_engine.extensions, then delete the line.\n"
        "# Checked by tests/test_extension_boundary.py.\n"
    )
    ALLOWLIST.write_text(header + "".join(f"{a} -> {b}\n" for a, b in sorted(pairs)), encoding="utf-8")


class ExtensionBoundaryTest(unittest.TestCase):
    def test_no_new_core_to_extension_imports(self):
        new = core_to_extension_imports() - read_allowlist()
        self.assertFalse(
            new,
            "core imports an extension (use a hook in apo_engine.extensions):\n"
            + "\n".join(f"  {a} -> {b}" for a, b in sorted(new)),
        )

    def test_allowlist_has_no_stale_entries(self):
        stale = read_allowlist() - core_to_extension_imports()
        self.assertFalse(
            stale,
            "these allowlisted imports are gone; delete them from "
            f"{ALLOWLIST.name}:\n" + "\n".join(f"  {a} -> {b}" for a, b in sorted(stale)),
        )

    def test_extensions_registry_is_core(self):
        self.assertFalse(is_extension("extensions"))
        self.assertTrue(is_extension("ext.history"))
        self.assertTrue(is_extension("okf.contract"))


if __name__ == "__main__":
    if "--write" in sys.argv:
        write_allowlist(core_to_extension_imports())
        print(f"wrote {ALLOWLIST}")
    else:
        unittest.main()
