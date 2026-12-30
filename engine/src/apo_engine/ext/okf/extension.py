"""OKF extension: typed notes (Open Knowledge Format) — stamp and validate on write, type
profiles and computed fields, link-field declarations, the ``okf`` CLI and type tools.

Off, notes are written as given: no stamping, no type validation, default link fields,
and the ``types``/``within``/``edges`` query views are empty.
"""

from __future__ import annotations

from typing import Any

from apo_engine.extensions import Extension


class OkfExtension(Extension):
    name = "okf"
    summary = "OKF typed notes: stamp/validate on write, type profiles and computed fields, link fields, okf CLI, vault types."

    def services(self) -> dict[str, Any]:
        from apo_engine.ext.okf import api

        return {"okf": api}

    def contract_checkers(self) -> dict[str, Any]:
        from apo_engine.ext.okf.contract import check_contract

        return {"okf-contract": check_contract, "okf-profile": check_contract}

    def write_prepare(
        self, text: str, *, path: str, vault: str, okf_result: Any = None, format_only: bool = False
    ) -> tuple[str, list[dict[str, Any]]]:
        """Unregistered-type flaw, then computed fields (type_profiles) rebuilt on every write."""
        flaws: list[dict[str, Any]] = []
        root = _root(vault)
        if okf_result is not None and not format_only and getattr(okf_result, "okf_type", None) and vault:
            from apo_engine.ext.okf.contract import get_contract
            from apo_engine.ext.okf.type_registry import flaw_unregistered_type

            try:
                contract = get_contract(root) if root is not None else None
            except Exception:  # noqa: BLE001 - no contract: nothing to compare against
                contract = None
            if (unreg := flaw_unregistered_type(okf_result.okf_type, contract, path=path, vault=vault)):
                flaws.append(unreg)
        if path.lower().endswith(".md"):
            from apo_engine.ext.okf import type_profiles

            text, changed = type_profiles.apply_computed(root, text, path)
            skipped = [c[len(type_profiles.SKIPPED_PREFIX):] for c in changed if c.startswith(type_profiles.SKIPPED_PREFIX)]
            rebuilt = [c for c in changed if not c.startswith(type_profiles.SKIPPED_PREFIX)]
            if rebuilt:
                flaws.append({"code": "field.computed", "severity": "info", "path": path, "vault": vault or None,
                              "status": "fixed", "remediation": "auto",
                              "message": "rebuilt computed: " + "; ".join(rebuilt)})
            if skipped:
                flaws.append({"code": "field.computed_skipped", "severity": "warn", "path": path,
                              "vault": vault or None, "remediation": "human",
                              "message": "computed mirror " + "; ".join(skipped)})
        return text, flaws

    def vault_actions(self) -> dict[str, Any]:
        return {"okf_dry_run": _okf_dry_run, "types": _types}

    def admin_handlers(self) -> dict[str, Any]:
        from apo_engine.ext.okf.okf_types_admin import admin_handler

        return {"okf_types": admin_handler}

    def cli_commands(self, subparsers: Any) -> None:
        from apo_engine.ext.okf import okf_cli

        okf_cli.add_parser(subparsers)


def _root(vault: str) -> Any | None:
    if not vault:
        return None
    from apo_engine.ops_common import _binding

    try:
        return _binding(vault).resolved().root
    except Exception:  # noqa: BLE001 - no binding: nothing to compute against
        return None


def _okf_dry_run(*, vault: str = "", vaults: list[str] | None = None, contract: str = "", **_: Any) -> dict[str, Any]:
    from apo_engine.ext.okf import okf_dry_run
    from apo_engine.ops_common import OpsError, _binding, _err

    if vaults:
        return _err(error="bad_request", message="okf_dry_run accepts vault= (single vault), not vaults=")
    key = (vault or "").strip()
    try:
        b = _binding(key) if key else _binding("")
    except OpsError as e:
        return _err(error=e.code, message=e.message)
    if not (contract or "").strip():
        return _err(error="bad_request", message="okf_dry_run requires contract=<proposed YAML text>")
    return okf_dry_run(b.resolved().root, b.name, contract)


def _types(
    *, vault: str = "", vaults: list[str] | None = None, limit: int | None = 50, offset: int = 0,
    full: bool = False, **_: Any,
) -> dict[str, Any]:
    from apo_engine.ext.okf.type_discovery import discover_types, page_types_report
    from apo_engine.ops_common import OpsError, _binding, _err

    if vaults:
        return _err(error="bad_request", message="types accepts vault= (single vault), not vaults=")
    key = (vault or "").strip()
    try:
        b = _binding(key) if key else _binding("")
    except OpsError as e:
        return _err(error=e.code, message=e.message)
    out = discover_types(b.resolved().root, b.name)
    return page_types_report(out, limit=limit, offset=offset, full=full)
