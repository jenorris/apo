"""Discover vault contracts for the ``vault`` management tool.

Preferred live home: ``<vault>/system/contracts/*.yaml``.
Legacy (still discovered): ``system/config/*-contract.schema.yaml`` and
``okf-profile.schema.yaml``. When the same contract id exists in both places,
``system/contracts/`` wins.

Discovery is read-only for agents/harnesses. Two things are shared with the
engine-side loaders that live beside each contract's reader (``search_contract``,
``table_contract``, ``git_contract``, …):

* ``load_yaml_cached`` — one mtime/size-keyed YAML cache, so hot paths (indexer
  per file, watcher per tick, ``patch_table`` per op) do not re-parse a contract
  that has not changed.
* ``check_contract`` — per-id shape checks (unknown keys, bad enums, wrong
  container types). Findings are advisory: they ride on ``vault(contracts)``
  entries as ``warnings`` and on ``vault(lint)`` as ``contract.*`` flaws. A
  contract the engine cannot read still degrades to "contract off" at runtime;
  the checks exist so that silent drift (a key the engine never reads, a
  ``tables:`` mapping the loader used to drop) is visible instead of silent.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import yaml

CONTRACTS_DIR = Path("system") / "contracts"
LEGACY_CONFIG_DIR = Path("system") / "config"

# Legacy filenames under system/config/ (id → relative name).
_LEGACY_FILES: dict[str, str] = {
    "okf-contract": "okf-contract.schema.yaml",
    "okf-profile": "okf-profile.schema.yaml",
    "git-contract": "git-contract.schema.yaml",
    "local-web-contract": "local-web-contract.schema.yaml",
}

_yaml_cache_lock = threading.Lock()
_yaml_cache: dict[tuple[str, int, int], dict[str, Any]] = {}
_parsed_cache: dict[tuple[str, str, int, int], "ContractParse"] = {}
_YAML_CACHE_MAX = 64


@dataclass(frozen=True)
class ContractParse:
    """One family-owned normalization and advisory-check result."""

    normalized: Any
    findings: tuple[dict[str, str], ...] = ()


def single_vault_override(value: str) -> str:
    """Return an ``APO_*_CONTRACT`` env path only when exactly one vault is configured.

    One env path cannot be right for several vaults, so with more than one vault
    the override is ignored and each vault resolves its own ``system/contracts/``.
    If the registry cannot be loaded, the override is kept (legacy behavior).
    """
    if not value:
        return ""
    from apo_engine import vaults

    try:
        _default, bindings = vaults.load_bindings()
    except Exception:
        return value
    return value if len(bindings) <= 1 else ""


def load_yaml_cached(path: Path) -> dict[str, Any] | None:
    """Parse a contract YAML mapping, cached on ``(path, mtime_ns, size)``.

    Returns None when the file is missing, unreadable, invalid YAML, or not a
    mapping — the same "contract off" contract every loader already had. The
    returned dict is a shallow copy; callers may add keys but must not mutate
    nested containers in place.
    """
    path = path.expanduser().resolve()
    try:
        st = path.stat()
        key = (str(path), st.st_mtime_ns, st.st_size)
    except OSError:
        return None
    with _yaml_cache_lock:
        hit = _yaml_cache.get(key)
    if hit is not None:
        return dict(hit)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return None
    if not isinstance(data, dict):
        return None
    with _yaml_cache_lock:
        if len(_yaml_cache) > _YAML_CACHE_MAX:
            _yaml_cache.clear()
        _yaml_cache[key] = data
    return dict(data)


def load_parsed_cached(
    path: Path,
    family: str,
    parser: Callable[[dict[str, Any]], ContractParse],
) -> ContractParse | None:
    """Parse and normalize a contract YAML once per ``(family, path, mtime_ns, size)``."""
    resolved = path.expanduser().resolve()
    try:
        st = resolved.stat()
        pkey = (family, str(resolved), st.st_mtime_ns, st.st_size)
    except OSError:
        return None
    with _yaml_cache_lock:
        hit = _parsed_cache.get(pkey)
    if hit is not None:
        return hit
    data = load_yaml_cached(resolved)
    if data is None:
        return None
    parsed = parser(data)
    with _yaml_cache_lock:
        if len(_parsed_cache) > _YAML_CACHE_MAX:
            _parsed_cache.clear()
        _parsed_cache[pkey] = parsed
    return parsed


def clear_yaml_cache() -> None:
    """Drop the shared contract YAML cache (tests; contract rewrites in-process)."""
    with _yaml_cache_lock:
        _yaml_cache.clear()
        _parsed_cache.clear()


# --- shape-check helpers ---------------------------------------------------------


def finding(code: str, field: str, message: str) -> dict[str, str]:
    return {"code": code, "field": field, "message": message}


def unknown_key_findings(
    data: dict[str, Any], known: frozenset[str] | set[str], *, prefix: str = ""
) -> list[dict[str, str]]:
    """One ``contract.unknown_key`` finding per top-level key the engine never reads."""
    out: list[dict[str, str]] = []
    for key in data:
        if not isinstance(key, str) or key in known:
            continue
        field = f"{prefix}.{key}" if prefix else key
        out.append(
            finding(
                "contract.unknown_key",
                field,
                f"{field}: not read by the engine (known: {', '.join(sorted(known))})",
            )
        )
    return out


def enum_finding(
    value: Any, allowed: tuple[str, ...] | frozenset[str], field: str
) -> dict[str, str] | None:
    """``contract.invalid_value`` when ``value`` is set and outside ``allowed``."""
    if value is None:
        return None
    text = str(value).strip().lower()
    if text in {a.lower() for a in allowed}:
        return None
    return finding(
        "contract.invalid_value",
        field,
        f"{field} {value!r} not in {'|'.join(sorted(allowed))}",
    )


def str_list_findings(value: Any, field: str) -> list[dict[str, str]]:
    """``contract.invalid_shape`` unless ``value`` is absent or a list of strings."""
    if value is None:
        return []
    if not isinstance(value, list):
        return [finding("contract.invalid_shape", field, f"{field} must be a list of strings")]
    bad = [i for i, x in enumerate(value) if not isinstance(x, str) or not x.strip()]
    if bad:
        return [
            finding(
                "contract.invalid_shape",
                f"{field}[{bad[0]}]",
                f"{field} entries must be non-empty strings",
            )
        ]
    return []


def mapping_finding(value: Any, field: str) -> dict[str, str] | None:
    """``contract.invalid_shape`` when ``value`` is set and not a mapping."""
    if value is None or isinstance(value, dict):
        return None
    return finding("contract.invalid_shape", field, f"{field} must be a mapping")


def _checker_for(cid: str) -> Callable[[dict[str, Any]], list[dict[str, str]]] | None:
    # Lazy: the contract modules import this module for the helpers above.
    if cid in ("okf-contract", "okf-profile"):
        from apo_engine.okf.contract import check_contract as fn
    elif cid == "search-contract":
        from apo_engine.search_contract import check_contract as fn
    elif cid == "table-contract":
        from apo_engine.table_contract import check_contract as fn
    elif cid == "git-contract":
        from apo_engine.git_contract import check_contract as fn
    elif cid == "mermaid-contract":
        from apo_engine.mermaid_contract import check_contract as fn
    elif cid == "archival-contract":
        from apo_engine.archival_contract import check_contract as fn
    elif cid == "usage-contract":
        from apo_engine.usage_contract import check_contract as fn
    else:
        from apo_engine import extensions as apo_extensions

        return apo_extensions.contract_checker(cid)
    return fn


def check_contract(cid: str, data: dict[str, Any] | None) -> list[dict[str, str]]:
    """Advisory shape findings for one parsed contract; ``[]`` for ids without a checker.

    Contracts the engine does not interpret (read and vault-private schemas)
    have no checker — their keys belong to other consumers. The
    usage-contract checker covers only the fields discovery and desk projection
    read; its other keys stay harness-owned.
    """
    if not isinstance(data, dict):
        return []
    fn = _checker_for(cid)
    if fn is None:
        return []
    try:
        return list(fn(data))
    except Exception as exc:  # a checker bug must never break discovery
        return [finding("contract.check_failed", "$", f"contract check crashed: {exc}")]


# --- discovery --------------------------------------------------------------------


def contract_id_from_name(filename: str) -> str:
    """Map ``okf-contract.schema.yaml`` → ``okf-contract``."""
    name = filename.strip()
    for suffix in (".schema.yaml", ".schema.yml", ".yaml", ".yml"):
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return Path(name).stem


def is_legacy_contract_name(filename: str) -> bool:
    """``*.schema.yaml`` / ``*.schema.yml``: the pre-0.45 name of a contract file."""
    return filename.endswith((".schema.yaml", ".schema.yml"))


def _overlay_dir(vault_root: Path) -> Path | None:
    from apo_engine import vault_remotes

    d = vault_remotes.contracts_overlay_dir(vault_root)
    return d if d is not None and d.is_dir() else None


def contract_path(vault_root: Path, cid: str) -> Path | None:
    """The file that holds contract ``cid`` (e.g. ``git-contract``), or None.

    Looks for the 0.45 name first, then the older names, so vaults work whether
    or not ``apo-engine contracts migrate`` has run: ``system/contracts/<cid>.yaml``,
    ``<cid>.schema.yaml``, then ``system/config/<cid>.schema.yaml``.
    A registered contracts overlay (``APO_VAULTS`` ``contracts``) is checked first
    and wins per file.
    """
    overlay = _overlay_dir(vault_root)
    if overlay is not None:
        for name in (f"{cid}.yaml", f"{cid}.yml", f"{cid}.schema.yaml", f"{cid}.schema.yml"):
            p = overlay / name
            if p.is_file():
                return p
    root = vault_root
    for rel in (CONTRACTS_DIR / f"{cid}.yaml", CONTRACTS_DIR / f"{cid}.yml",
                CONTRACTS_DIR / f"{cid}.schema.yaml", CONTRACTS_DIR / f"{cid}.schema.yml",
                LEGACY_CONFIG_DIR / f"{cid}.schema.yaml", LEGACY_CONFIG_DIR / f"{cid}.yaml"):
        p = root / rel
        if p.is_file():
            return p
    return None


def migrate_contract_names(vault_root: Path, *, apply: bool = False) -> dict[str, Any]:
    """Rename ``system/contracts/<id>.schema.yaml`` to ``<id>.yaml``.

    Dry run unless ``apply``. A target that already exists is reported as a
    duplicate and left alone. Legacy ``system/config/`` files are listed, not moved.
    """
    root = vault_root.resolve()
    renames, duplicates = [], []
    cdir = root / CONTRACTS_DIR
    if cdir.is_dir():
        for path in sorted(cdir.iterdir()):
            if not (path.is_file() and is_legacy_contract_name(path.name)):
                continue
            target = path.with_name(contract_id_from_name(path.name) + (".yml" if path.name.endswith(".yml") else ".yaml"))
            rel_src, rel_dst = str(path.relative_to(root)), str(target.relative_to(root))
            if target.exists():
                duplicates.append({"src": rel_src, "existing": rel_dst})
                continue
            renames.append({"src": rel_src, "dst": rel_dst})
            if apply:
                from apo_engine.atomic_io import BULK_LOCK_WAIT_S, NoteLockTimeout, note_write_lock

                try:
                    with note_write_lock(path.resolve(), target.resolve(), timeout=BULK_LOCK_WAIT_S):
                        if target.exists():  # created while we waited
                            renames.pop()
                            duplicates.append({"src": rel_src, "existing": rel_dst})
                            continue
                        path.rename(target)
                except NoteLockTimeout:
                    renames[-1]["skipped"] = "busy"
    legacy = []
    ldir = root / LEGACY_CONFIG_DIR
    if ldir.is_dir():
        legacy = [str(p.relative_to(root)) for p in sorted(ldir.glob("*-contract.schema.y*ml"))]
    if apply:
        clear_yaml_cache()
    return {"ok": True, "applied": bool(apply), "renames": renames, "duplicates": duplicates,
            "legacy_config_files": legacy}


def _parse_yaml_file(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as e:
        return None, f"unreadable: {e}"
    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as e:
        return None, f"invalid yaml: {e}"
    if data is None:
        return {}, None
    if not isinstance(data, dict):
        return None, "contract root must be a mapping"
    return data, None


def _entry(
    *,
    cid: str,
    rel: str,
    source: str,
    data: dict[str, Any] | None,
    error: str | None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": cid,
        "path": rel.replace("\\", "/"),
        "source": source,  # contracts | legacy | overlay
    }
    if error:
        out["ok"] = False
        out["error"] = error
    else:
        out["ok"] = True
        out["data"] = data if data is not None else {}
        warnings = check_contract(cid, data)
        if warnings:
            out["warnings"] = warnings
    return out


def discover_contracts(vault_root: Path) -> dict[str, dict[str, Any]]:
    """Return contract id → entry for one vault root.

    Entries include parsed ``data`` when readable, plus ``warnings`` (shape
    findings) when the id has a checker and it found drift. Ids from
    ``system/contracts/`` override legacy ``system/config/`` for the same id.
    """
    found: dict[str, dict[str, Any]] = {}
    root = vault_root.resolve()

    contracts_dir = root / CONTRACTS_DIR
    if contracts_dir.is_dir():
        for path in sorted(contracts_dir.iterdir()):
            if not path.is_file():
                continue
            if path.suffix.lower() not in {".yaml", ".yml"}:
                continue
            cid = contract_id_from_name(path.name)
            if not cid or cid.startswith("."):
                continue
            rel = str(CONTRACTS_DIR / path.name)
            legacy_name = is_legacy_contract_name(path.name)
            prior = found.get(cid)
            if prior is not None:
                # Both <id>.yaml and <id>.schema.yaml: the 0.45 name wins.
                if legacy_name:
                    prior["duplicate"] = rel
                    continue
                data, err = _parse_yaml_file(path)
                entry = _entry(cid=cid, rel=rel, source="contracts", data=data, error=err)
                entry["duplicate"] = prior["path"]
                found[cid] = entry
                continue
            data, err = _parse_yaml_file(path)
            found[cid] = _entry(
                cid=cid, rel=rel, source="contracts", data=data, error=err
            )
            if legacy_name:
                found[cid]["legacy_name"] = True

    legacy_dir = root / LEGACY_CONFIG_DIR
    if legacy_dir.is_dir():
        # Prefer the explicit legacy map, then any *-contract.schema.yaml.
        candidates: list[tuple[str, Path]] = []
        seen_names: set[str] = set()
        for cid, name in _LEGACY_FILES.items():
            p = legacy_dir / name
            if p.is_file():
                candidates.append((cid, p))
                seen_names.add(name)
        for path in sorted(legacy_dir.glob("*-contract.schema.yaml")):
            if path.name in seen_names:
                continue
            candidates.append((contract_id_from_name(path.name), path))
        for path in sorted(legacy_dir.glob("*-contract.schema.yml")):
            if path.name in seen_names:
                continue
            candidates.append((contract_id_from_name(path.name), path))

        for cid, path in candidates:
            if cid in found:
                continue  # system/contracts/ wins
            # Collapse legacy okf-profile under okf-contract when that id is free
            # but okf-contract.schema.yaml is absent — keep distinct ids so
            # harnesses see what is on disk.
            rel = str(LEGACY_CONFIG_DIR / path.name)
            data, err = _parse_yaml_file(path)
            found[cid] = _entry(
                cid=cid, rel=rel, source="legacy", data=data, error=err
            )

    overlay = _overlay_dir(root)
    if overlay is not None:
        # The overlay wins per id; ``overrides`` names the repo file it replaces.
        picked: dict[str, Path] = {}
        for path in sorted(overlay.iterdir()):
            if not path.is_file() or path.suffix.lower() not in {".yaml", ".yml"}:
                continue
            cid = contract_id_from_name(path.name)
            if not cid or cid.startswith("."):
                continue
            if cid in picked and is_legacy_contract_name(path.name):
                continue
            picked[cid] = path
        for cid, path in picked.items():
            data, err = _parse_yaml_file(path)
            entry = _entry(cid=cid, rel=str(path), source="overlay", data=data, error=err)
            if cid in found:
                entry["overrides"] = found[cid]["path"]
            found[cid] = entry

    return dict(sorted(found.items()))


def contract_ids(vault_root: Path) -> list[str]:
    return list(discover_contracts(vault_root))


def contract_fingerprint(vault_root: Path) -> str:
    """``rel:mtime_ns`` for every contract file on disk — cache keys for sweeps."""
    root = vault_root.resolve()
    parts: list[str] = []
    paths: list[Path] = []
    contracts_dir = root / CONTRACTS_DIR
    if contracts_dir.is_dir():
        paths.extend(p for p in sorted(contracts_dir.iterdir()) if p.is_file())
    legacy_dir = root / LEGACY_CONFIG_DIR
    if legacy_dir.is_dir():
        for name in _LEGACY_FILES.values():
            p = legacy_dir / name
            if p.is_file():
                paths.append(p)
        paths.extend(sorted(legacy_dir.glob("*-contract.schema.y*ml")))
    overlay = _overlay_dir(root)
    if overlay is not None:
        paths.extend(p for p in sorted(overlay.iterdir()) if p.is_file())
    seen: set[str] = set()
    for p in paths:
        rel = (str(p.relative_to(root)) if p.is_relative_to(root) else str(p)).replace("\\", "/")
        if rel in seen:
            continue
        seen.add(rel)
        try:
            parts.append(f"{rel}:{p.stat().st_mtime_ns}")
        except OSError:
            parts.append(rel)
    return "|".join(parts) or "none"


def summarize_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """Strip parsed ``data`` — id/path/source/ok (+ error / warnings)."""
    out: dict[str, Any] = {
        "id": entry["id"],
        "path": entry["path"],
        "source": entry["source"],
        "ok": entry.get("ok", True),
    }
    if not out["ok"] and entry.get("error"):
        out["error"] = entry["error"]
    if entry.get("warnings"):
        out["warnings"] = entry["warnings"]
    return out


def present_contracts(
    contracts: dict[str, dict[str, Any]], *, full: bool
) -> dict[str, dict[str, Any]]:
    """Return contracts with or without YAML bodies (default: summaries)."""
    if full:
        return contracts
    return {cid: summarize_entry(entry) for cid, entry in contracts.items()}


def contracts_summary(vault_root: Path) -> list[dict[str, Any]]:
    """Ids + paths without parsed bodies (for ``list``)."""
    return [
        summarize_entry(entry) for entry in discover_contracts(vault_root).values()
    ]


def is_contracts_rel(rel: str) -> bool:
    """True when a vault-relative path is under ``system/contracts/``."""
    r = (rel or "").replace("\\", "/").lstrip("/")
    return r == "system/contracts" or r.startswith("system/contracts/")
