"""``apo_admin invoke okf_types``: change a vault's OKF type registry, with the host's OK.

Contract files stay host-controlled (``protected_control_plane`` on every note
tool). This capability is the one confirmed exception, and it is narrow:

- ``list``: registered types, their profiles and the folder rules (read-only).
- ``add_type``: a ``type_profiles.<T>`` entry with ``class``, ``history_fields``,
  ``field_types`` and ``dated_lists``. ``computed`` templates stay host-only.
- ``rename_type``: the profile key, every rule and ``legacy_type_map`` value that
  names it, and the type field of every note that carries it, in one
  :class:`note_txn.NoteTxn`.
- ``add_rule``: a **soft** folder rule for a registered type. Hard and exempt
  enforcement, link fields and every other contract stay host-only.

Each call validates the edited contract (``check_contract``) and simulates it
(``okf_dry_run``) before anything is written; ``dry_run=true`` stops there and
returns the diff. The contract is edited with the comment-preserving round trip
(``yaml_rt``), so the operator's comments and layout survive.
"""

from __future__ import annotations

import difflib
import re
from pathlib import Path
from typing import Any

from apo_engine import note_txn, vaults, yaml_rt
from apo_engine.atomic_io import note_write_lock
from apo_engine.ops_common import OpsError, _binding, _err

OPS = ("list", "add_type", "rename_type", "add_rule")
_TYPE_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9 _-]{0,63}$")
_PROFILE_KEYS = ("class", "history_fields", "field_types", "dated_lists")
_FIELD_TYPES = ("number", "text", "list")
_DATED = ("oldest_first", "newest_first")


def _name(value: Any, what: str) -> str:
    name = str(value or "").strip()
    if not _TYPE_NAME.match(name):
        raise OpsError("bad_request", f"{what} must be 1-64 characters: a letter, then letters, digits, space, _ or -")
    return name


def _str_list(value: Any, what: str) -> list[str] | None:
    if value is None:
        return None
    if isinstance(value, str):
        value = [v.strip() for v in value.split(",") if v.strip()]
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise OpsError("bad_request", f"{what} must be a list of field names")
    return [v.strip() for v in value]


def _registered(data: Any) -> set[str]:
    names = set((data.get("type_profiles") or {}).keys())
    for rule in data.get("path_rules") or []:
        if isinstance(rule, dict) and rule.get("okf_type"):
            names.add(str(rule["okf_type"]))
    if data.get("default_okf_type"):
        names.add(str(data["default_okf_type"]))
    return names


def _apply(data: Any, op: str, p: dict[str, Any]) -> dict[str, Any]:
    """Edit ``data`` (a round-trip mapping) in place; return a short summary."""
    if op == "add_type":
        name = _name(p.get("type"), "type")
        profiles = data.get("type_profiles")
        if profiles is None:
            data["type_profiles"] = profiles = yaml_rt.CommentedMap()
        if name in profiles or name.casefold() in {str(k).casefold() for k in profiles}:
            raise OpsError("type_exists", f"type {name!r} is already registered; rename_type or edit the contract")
        prof = yaml_rt.CommentedMap()
        cls = p.get("class")
        if cls is not None:
            if cls not in ("living", "record"):
                raise OpsError("bad_request", "class must be living or record")
            prof["class"] = cls
        hist = _str_list(p.get("history_fields"), "history_fields")
        if hist:
            if prof.get("class") != "living":
                raise OpsError("bad_request", "history_fields needs class: living")
            prof["history_fields"] = hist
        ft = p.get("field_types")
        if ft is not None:
            if not isinstance(ft, dict) or any(v not in _FIELD_TYPES for v in ft.values()):
                raise OpsError("bad_request", f"field_types maps field -> one of {', '.join(_FIELD_TYPES)}")
            prof["field_types"] = dict(ft)
        dl = p.get("dated_lists")
        if dl is not None:
            if dl not in _DATED:
                raise OpsError("bad_request", f"dated_lists must be {' or '.join(_DATED)}")
            prof["dated_lists"] = dl
        unknown = sorted(set(p) - {"op", "type", "vault", "dry_run", *_PROFILE_KEYS})
        if unknown:
            raise OpsError("bad_request", f"add_type does not take {', '.join(unknown)} (host-only or unknown)")
        profiles[name] = prof
        return {"type": name, "profile": dict(prof)}

    if op == "add_rule":
        name = _name(p.get("type"), "type")
        if name not in _registered(data):
            raise OpsError("type_unregistered", f"register {name!r} first (op=add_type)")
        match = str(p.get("match") or "").strip()
        if not match or match.startswith("/") or ".." in match.split("/"):
            raise OpsError("bad_request", "match must be a vault-relative glob, e.g. npcs/**")
        enforcement = str(p.get("enforcement") or "soft")
        if enforcement != "soft":
            raise OpsError("host_only", "only soft rules can be added here; hard and exempt rules are host-only")
        rules = data.get("path_rules")
        if rules is None:
            data["path_rules"] = rules = yaml_rt.CommentedSeq()
        if any(isinstance(r, dict) and str(r.get("match")) == match for r in rules):
            raise OpsError("rule_exists", f"a rule for {match!r} already exists; edit the contract on the host")
        rule = yaml_rt.CommentedMap()
        rule["match"] = match
        rule["okf_type"] = name
        rule["enforcement"] = "soft"
        rf = _str_list(p.get("required_fields"), "required_fields")
        if rf:
            rule["required_fields"] = rf
        if p.get("notes"):
            rule["notes"] = str(p["notes"])[:200]
        rules.append(rule)
        return {"rule": dict(rule), "position": len(rules) - 1}

    if op == "rename_type":
        old = _name(p.get("type"), "type")
        new = _name(p.get("to"), "to")
        if old == new:
            raise OpsError("bad_request", "to is the same as type")
        if old not in _registered(data):
            raise OpsError("type_unregistered", f"{old!r} is not a registered type")
        if new in _registered(data):
            raise OpsError("type_exists", f"{new!r} is already registered; merging types is host-only")
        touched: list[str] = []
        profiles = data.get("type_profiles")
        if profiles is not None and old in profiles:
            # Keep the profile's position (and comments) under its new key.
            items = list(profiles.items())
            idx = [k for k, _ in items].index(old)
            value = profiles.pop(old)
            profiles.insert(idx, new, value)
            touched.append(f"type_profiles.{old}")
        for i, rule in enumerate(data.get("path_rules") or []):
            if not isinstance(rule, dict):
                continue
            if rule.get("okf_type") == old:
                rule["okf_type"] = new
                touched.append(f"path_rules[{i}].okf_type")
            types = rule.get("types")
            if isinstance(types, list) and old in types:
                types[types.index(old)] = new
                touched.append(f"path_rules[{i}].types")
        ltm = data.get("legacy_type_map")
        if isinstance(ltm, dict):
            for k, v in list(ltm.items()):
                if v == old:
                    ltm[k] = new
                    touched.append(f"legacy_type_map.{k}")
        if data.get("default_okf_type") == old:
            data["default_okf_type"] = new
            touched.append("default_okf_type")
        return {"from": old, "to": new, "contract_keys": touched}

    raise OpsError("bad_request", f"op must be one of {', '.join(OPS)}")


def _notes_with_type(root: Path, fields: list[str], old: str) -> list[str]:
    from apo_engine.ext import okf
    from apo_engine.index_db import _iter_notes, _load_ignore

    out = []
    for p in _iter_notes(root, _load_ignore()):
        rel = p.relative_to(root).as_posix()
        try:
            scalars = okf.parse_scalars(p.read_text(encoding="utf-8"), rel)
        except (OSError, UnicodeDecodeError):
            continue
        if any(str(scalars.get(f) or "").strip() == old for f in fields):
            out.append(rel)
    return sorted(out)


def _retyped(text: str, rel: str, fields: list[str], old: str, new: str) -> str:
    from apo_engine.ext import okf

    scalars = okf.parse_scalars(text, rel)
    updates = {f: new for f in fields if str(scalars.get(f) or "").strip() == old}
    return okf.set_fields(text, updates, rel_path=rel) if updates else text


def okf_types(vault: str = "", *, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Run one ``okf_types`` op. ``params`` carries ``op`` and the op's fields."""
    from apo_engine.ext import okf
    from apo_engine.ext.okf.contract import check_contract, clear_contract_cache, resolve_contract_path

    p = dict(params or {})
    op = str(p.get("op") or "list").strip()
    dry_run = bool(p.get("dry_run"))
    try:
        b = _binding(vault, write=op != "list")
    except OpsError as e:
        return _err(error=e.code, message=e.message)
    root = b.resolved().root
    cpath = resolve_contract_path(root)
    if cpath is None:
        return _err(error="no_okf_contract", message="this vault has no OKF contract; the operator creates one "
                    "with `apo-engine okf init` (contracts are host-controlled)")
    text = cpath.read_text(encoding="utf-8")
    data = yaml_rt.load(text)
    if not isinstance(data, dict):
        return _err(error="contract_unparseable", message=f"{cpath.relative_to(root)} is not a YAML mapping; "
                    "fix it on the host")
    rel_contract = cpath.relative_to(root).as_posix()

    if op == "list":
        rules = [
            {k: r.get(k) for k in ("match", "okf_type", "enforcement", "class", "types") if r.get(k) is not None}
            for r in (data.get("path_rules") or []) if isinstance(r, dict)
        ]
        return {"ok": True, "op": "list", "vault": b.name, "contract": rel_contract,
                "types": sorted(_registered(data)),
                "type_profiles": {k: dict(v or {}) for k, v in (data.get("type_profiles") or {}).items()},
                "path_rules": rules, "default_okf_type": data.get("default_okf_type")}

    try:
        summary = _apply(data, op, p)
    except OpsError as e:
        return _err(error=e.code, message=e.message, op=op)
    new_text = yaml_rt.dump(data)
    before_codes = {(f.get("code"), f.get("field")) for f in check_contract(yaml_rt_plain(yaml_rt.load(text) or {}))}
    # Only problems this edit introduces block it; the operator's own warnings are theirs.
    errors = [f for f in check_contract(yaml_rt_plain(data))
              if f.get("code") in ("contract.invalid_shape", "contract.invalid_value")
              and (f.get("code"), f.get("field")) not in before_codes]
    if errors:
        return _err(error="contract_invalid", message="the edited contract would not load cleanly",
                    findings=errors, op=op)
    report = okf.okf_dry_run(root, b.name, new_text)
    if not report.get("ok"):
        return _err(error="contract_invalid", message=str(report.get("message")), op=op)

    retype: list[str] = []
    fields: list[str] = []
    if op == "rename_type":
        fields = [str(data.get("type_field") or "okf_type")]
        spec = str(data.get("spec_type_field") or "type")
        legacy = str(data.get("legacy_type_field") or "type")
        fields += [f for f in (spec, legacy) if f not in fields]
        with vaults.bind(b):
            retype = _notes_with_type(root, fields, summary["from"])

    diff = "".join(difflib.unified_diff(text.splitlines(True), new_text.splitlines(True),
                                        fromfile=rel_contract, tofile=rel_contract))
    out: dict[str, Any] = {
        "ok": True, "op": op, "vault": b.name, "contract": rel_contract, **summary,
        "diff": diff,
        "dry_run_report": {k: report.get(k) for k in ("reclassified", "newly_flawed", "shadowed_rules")},
    }
    if retype:
        out["notes_retyped" if not dry_run else "notes_to_retype"] = retype
    if dry_run:
        out["dry_run"] = True
        return out

    lock_paths = [cpath.resolve(), *((root / r).resolve() for r in retype)]
    edits: dict[str, tuple[str, str]] = {}
    with note_write_lock(*lock_paths):
        if cpath.read_text(encoding="utf-8") != text:
            return _err(error="stale_write", message="the contract changed while this ran; run the op again", op=op)
        txn = note_txn.NoteTxn()
        txn.write(cpath, new_text)
        for rel in retype:
            full = root / rel
            before = full.read_text(encoding="utf-8")
            after = _retyped(before, rel, fields, summary["from"], summary["to"])
            if after != before:
                txn.write(full, after)
                edits[rel] = (before, after)
        try:
            txn.commit()
        except note_txn.TxnError as e:
            return _err(error="io_error", message=f"nothing changed: {e}", op=op)
    clear_contract_cache()
    from apo_engine import vault_contracts

    vault_contracts.clear_yaml_cache()
    from apo_engine.history_stamp import stamp_after_write
    from apo_engine.ops_guard import _enqueue_index

    warnings = []
    for rel, (before, after) in edits.items():
        if (w := stamp_after_write(root, rel, before, after)):
            warnings.append(w)
        _enqueue_index(b, root / rel)
    if retype:
        out["notes_retyped"] = sorted(edits)
    if warnings:
        out["warning"] = " | ".join(warnings)
    return out


def admin_handler(params: dict[str, Any], *, vault: str = "") -> dict[str, Any]:
    """The ``apo_admin`` handler: string flags parsed, ``vault`` from the call or the params."""
    from apo_engine.apo_admin import flag

    p = dict(params)
    if "dry_run" in p:
        p["dry_run"] = flag(p.get("dry_run"), "dry_run")
    return okf_types(vault or str(p.pop("vault", "") or ""), params=p)


def yaml_rt_plain(data: Any) -> Any:
    """Round-trip containers as plain dicts/lists for ``check_contract``."""
    if isinstance(data, dict):
        return {k: yaml_rt_plain(v) for k, v in data.items()}
    if isinstance(data, list):
        return [yaml_rt_plain(v) for v in data]
    return data
