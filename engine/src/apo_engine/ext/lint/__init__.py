"""Lint extension (library scribe): write-time format auto-fixes, ``flaws[]``, archival hints, corpus lint.

Off, Apo writes exactly the text it is given (after the core frontmatter
repair) and reports no corpus flaws.
"""

from __future__ import annotations

from typing import Any

from apo_engine.extensions import Extension


class LintExtension(Extension):
    name = "lint"
    summary = (
        "Library scribe: write-time format auto-fixes and flaws[], archival suggestions, "
        "read_note(lint=true), vault(action=lint) and apo_admin lint_fix, skill-contract lint."
    )

    def write_prepare(
        self, text: str, *, path: str, vault: str, okf_result: Any = None, format_only: bool = False
    ) -> tuple[str, list[dict[str, Any]]]:
        from apo_engine.ext.lint import note_lint

        flaws: list[dict[str, Any]] = []
        if okf_result is not None and not format_only:
            flaws.extend(note_lint.flaws_from_okf(okf_result, path=path, vault=vault))
        text, fmt_flaws = note_lint.apply_auto_fixes(text, path=path, vault=vault, enabled=True)
        return text, flaws + fmt_flaws

    def write_review(self, root: Any, path: str, *, content: str | None = None) -> tuple[list[Any], str | None]:
        from apo_engine.ext.lint import archival_contract

        return archival_contract.evaluate_write_path(root, path, content=content)

    def read_flaws(self, text: str, *, path: str, vault_root: Any, vault: str, vault_roots: Any) -> list[Any] | None:
        from apo_engine.ext.lint import note_lint

        _, flaws = note_lint.lint_note(
            text,
            path=path,
            vault_root=vault_root,
            vault=vault,
            include_links=True,
            include_usage=True,
            include_format=True,
            vault_roots=vault_roots,
            auto_fix=False,
        )
        return flaws

    def vault_actions(self) -> dict[str, Any]:
        from apo_engine.ext.lint.vault_lint import vault_lint

        return {"lint": vault_lint}

    def contract_checkers(self) -> dict[str, Any]:
        from apo_engine.ext.lint.archival_contract import check_contract

        return {"archival-contract": check_contract}
