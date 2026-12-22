"""The vault's OKF type registry, as write-time signals.

A vault "keeps a registry" once its OKF contract names types (``type_profiles``,
typed folder rules or ``legacy_type_map`` targets). Writes with a type outside
it get ``type.unregistered``; a case-only variant gets ``type.spelling`` with the
registered spelling. Registry changes go through ``apo_admin invoke okf_types``.
"""

from __future__ import annotations

from typing import Any

from apo_engine.note_lint import Flaw


def registered_types(contract: Any) -> set[str]:
    """Type names a contract knows: profiles, typed folder rules, legacy targets, the default."""
    if contract is None:
        return set()
    names = set((contract.type_profiles or {}).keys())
    names.update(r.okf_type for r in (contract.path_rules or []) if getattr(r, "okf_type", None))
    names.update(v for v in (contract.legacy_type_map or {}).values() if v)
    if names and contract.default_okf_type:
        names.add(contract.default_okf_type)
    return names


def flaw_unregistered_type(okf_type: str | None, contract: Any, *, path: str, vault: str = "") -> dict[str, Any] | None:
    """``type.unregistered`` when a vault keeps a type registry and this type is not in it."""
    if not okf_type:
        return None
    known = registered_types(contract)
    if not known or okf_type in known:
        return None
    same = next((k for k in sorted(known) if k.casefold() == okf_type.casefold()), None)
    if same is not None:
        return Flaw(
            code="type.spelling",
            severity="warn",
            path=path,
            vault=vault or None,
            evidence={"okf_type": okf_type, "registered": same},
            remediation="llm",
            suggested_op={"tool": "patch_note", "ops": [{"op": "set_field", "field": "okf_type", "value": same}]},
            message=f"okf_type {okf_type!r} is registered as {same!r}; use that spelling",
        ).as_dict()
    listed = ", ".join(sorted(known))
    return Flaw(
        code="type.unregistered",
        severity="warn",
        path=path,
        vault=vault or None,
        evidence={"okf_type": okf_type, "registered": sorted(known)},
        remediation="llm",
        suggested_op=None,
        message=(
            f"okf_type {okf_type!r} is not a registered type ({listed}). Use one of those, or register it: "
            "apo_admin invoke okf_types op=add_type (the host confirms)"
        ),
    ).as_dict()
