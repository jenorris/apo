"""Search contract loader — per-vault default exclude globs for unscoped search.

Active when ``system/contracts/search-contract.schema.yaml`` (or legacy
``system/config/search-contract.schema.yaml``) exists under the vault root.
Used by ``search`` and ``history`` browse when ``exclude=`` is omitted and
``folder=`` is empty.

Also carries ``boost_vocab`` — a per-vault list of architecture/system terms
consumed by :mod:`apo_engine.ranking` to decide when an unscoped query counts
as an "architecture query" (vault-wide diagram/mermaid boost). A vault with no
``boost_vocab`` key gets no such boost at all — there is no built-in fallback
list.

Fallback: ``APO_SEARCH_EXCLUDE`` env (deprecated desk-wide default).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from apo_engine import config
from apo_engine import vault_contracts as vc

SEARCH_CONTRACT_CANDIDATES = (
    Path("system") / "contracts" / "search-contract.yaml",  # 0.45 name (contract instance, not a schema)
    Path("system") / "contracts" / "search-contract.schema.yaml",
    Path("system") / "config" / "search-contract.schema.yaml",
)
SEARCH_CONTRACT_REL = SEARCH_CONTRACT_CANDIDATES[0]


def resolve_search_contract_path(vault_root: Path, explicit: str | None = None) -> Path | None:
    if explicit is None:
        explicit = vc.single_vault_override(os.environ.get("APO_SEARCH_CONTRACT", "").strip())
    if explicit:
        p = Path(explicit).expanduser()
        return p if p.is_file() else None
    for rel in SEARCH_CONTRACT_CANDIDATES:
        candidate = vault_root / rel
        if candidate.is_file():
            return candidate
    return None


def load_search_contract(vault_root: Path, explicit: str | None = None) -> dict[str, Any] | None:
    """Parse search-contract YAML if present. Returns None when missing/unreadable."""
    path = resolve_search_contract_path(vault_root, explicit)
    if path is None:
        return None
    return vc.load_yaml_cached(path)


def _normalize_str_list(raw: Any) -> list[str]:
    """Filter a YAML value down to its non-empty, stripped string entries."""
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    for item in raw:
        if isinstance(item, str) and item.strip():
            out.append(item.strip())
    return out


def _query_has_any(query: str, tokens: list[str]) -> bool:
    q = (query or "").lower()
    return any(str(t).strip().lower() in q for t in tokens if str(t).strip())


def _folder_exclude_globs(
    data: dict[str, Any],
    *,
    folder_clean: str,
    query: str = "",
) -> list[str]:
    """Return folder-scoped exclude globs from search-contract ``folder_exclude``."""
    rules = data.get("folder_exclude")
    if not isinstance(rules, list) or not folder_clean:
        return []
    folder = folder_clean.strip("/")
    out: list[str] = []
    for rule in rules:
        if not isinstance(rule, dict):
            continue
        when = str(rule.get("folder") or rule.get("when_folder") or "").strip("/")
        if not when or folder != when:
            continue
        unless = _normalize_str_list(rule.get("unless_query"))
        if unless and _query_has_any(query, unless):
            continue
        out.extend(_normalize_str_list(rule.get("exclude")))
    return out


def resolve_search_exclude(
    vault_root: Path,
    *,
    caller_exclude: list[str] | None,
    folder_clean: str,
    query: str = "",
) -> tuple[list[str] | None, list[str] | None, str]:
    """Resolve effective exclude globs for one vault.

    Returns ``(effective_exclude, applied_default, source)`` where ``source`` is
    ``caller`` | ``folder`` | ``folder_exclude`` | ``vault`` | ``env`` | ``none``.
    """
    if caller_exclude:
        return list(caller_exclude), None, "caller"
    root = vault_root.resolve()
    contract_path = resolve_search_contract_path(root)
    parsed = (
        vc.load_parsed_cached(contract_path, "search", parse_contract)
        if contract_path is not None
        else None
    )
    data = parsed.normalized if parsed is not None else None
    if folder_clean:
        folder_ex = _folder_exclude_globs(data or {}, folder_clean=folder_clean, query=query)
        if folder_ex:
            return folder_ex, folder_ex, "folder_exclude"
        return None, None, "folder"
    if data is not None:
        vault_defaults = data["default_exclude"]
        if vault_defaults:
            return vault_defaults, vault_defaults, "vault"
        return None, None, "vault"
    if config.SEARCH_EXCLUDE_DEFAULT:
        env_defaults = list(config.SEARCH_EXCLUDE_DEFAULT)
        return env_defaults, env_defaults, "env"
    return None, None, "none"


def load_boost_vocab(vault_root: Path, explicit: str | None = None) -> list[str]:
    """Vault-specific architecture/system vocabulary for ranking's arch-query boost.

    Returns ``[]`` when the contract is missing, or present without a
    ``boost_vocab`` key — callers must treat that as "no boost", never a
    fallback to some other vault's vocabulary.
    """
    contract_path = resolve_search_contract_path(vault_root, explicit)
    if contract_path is None:
        return []
    parsed = vc.load_parsed_cached(contract_path, "search", parse_contract)
    return parsed.normalized["boost_vocab"] if parsed is not None else []


def clear_default_exclude_cache() -> None:
    """Invalidate cached contract reads (shared contract YAML cache)."""
    vc.clear_yaml_cache()


KNOWN_TOP_KEYS = frozenset(
    {"search_contract_version", "default_exclude", "folder_exclude", "boost_vocab"}
)
KNOWN_FOLDER_RULE_KEYS = frozenset({"folder", "when_folder", "exclude", "unless_query", "notes"})


def _check_contract(data: dict[str, Any]) -> list[dict[str, str]]:
    """Shape findings for a parsed search contract (advisory, never blocks)."""
    findings = vc.unknown_key_findings(data, KNOWN_TOP_KEYS)
    findings.extend(vc.str_list_findings(data.get("default_exclude"), "default_exclude"))
    findings.extend(vc.str_list_findings(data.get("boost_vocab"), "boost_vocab"))
    rules = data.get("folder_exclude")
    if rules is None:
        return findings
    if not isinstance(rules, list):
        findings.append(
            vc.finding(
                "contract.invalid_shape",
                "folder_exclude",
                "folder_exclude must be a list of {folder, exclude[, unless_query]} rules",
            )
        )
        return findings
    for i, rule in enumerate(rules):
        where = f"folder_exclude[{i}]"
        if not isinstance(rule, dict):
            findings.append(vc.finding("contract.invalid_shape", where, "rule must be a mapping"))
            continue
        findings.extend(vc.unknown_key_findings(rule, KNOWN_FOLDER_RULE_KEYS, prefix=where))
        if not str(rule.get("folder") or rule.get("when_folder") or "").strip():
            findings.append(
                vc.finding("contract.invalid_shape", f"{where}.folder", "rule needs folder=")
            )
        if not _normalize_str_list(rule.get("exclude")):
            findings.append(
                vc.finding(
                    "contract.invalid_shape",
                    f"{where}.exclude",
                    "rule has no exclude globs; it never applies",
                )
            )
        findings.extend(vc.str_list_findings(rule.get("unless_query"), f"{where}.unless_query"))
    return findings


def parse_contract(data: dict[str, Any]) -> vc.ContractParse:
    """Normalize every search key once and return its checker findings."""
    normalized = dict(data)
    normalized["default_exclude"] = _normalize_str_list(data.get("default_exclude"))
    normalized["boost_vocab"] = _normalize_str_list(data.get("boost_vocab"))
    normalized["folder_exclude"] = [
        rule for rule in (data.get("folder_exclude") or []) if isinstance(rule, dict)
    ]
    return vc.ContractParse(normalized, tuple(_check_contract(data)))


def check_contract(data: dict[str, Any]) -> list[dict[str, str]]:
    return list(parse_contract(data).findings)
