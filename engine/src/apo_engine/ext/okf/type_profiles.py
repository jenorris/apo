"""Per-type note behaviour from the OKF contract's ``type_profiles``.

- ``computed``: fields built from other fields by a template, optionally
  mirrored as the whole body of one section. They are rebuilt on every write
  and cannot be set directly.
- ``field_types``: number / text / list; set_field values are coerced or refused.
- ``dated_lists``: oldest_first | newest_first, the default direction for a
  dated list too short to tell (else the contract's top-level ``dated_lists``,
  else oldest_first).
- ``class``: living | record, for history sidecars (``class_for``); a path
  rule's ``class`` (optionally limited by ``types``) applies to types that are
  not records. ``history_fields``: the keys whose change stamps a
  milestone on a living note (``history_fields``).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from apo_engine.list_items import ORDERS, ListItemError, _computed_spec, coerce_field, computed_values, template_fields

# A ``changed`` entry with this prefix is a skip a person should look at, not a fix.
SKIPPED_PREFIX = "skipped: "


def _contract(root: Path | None):
    if root is None:
        return None
    from apo_engine.ext.okf.contract import get_contract

    return get_contract(root)


def frontmatter_of(content: str) -> dict[str, Any]:
    if not content.startswith("---"):
        return {}
    lines = content.split("\n")
    for i in range(1, len(lines)):
        if lines[i].strip() in ("---", "..."):
            try:
                d = yaml.safe_load("\n".join(lines[1:i])) or {}
            except yaml.YAMLError:
                return {}
            return d if isinstance(d, dict) else {}
    return {}


def _profile(c: Any, okf_type: Any) -> dict[str, Any]:
    """The contract's profile for a frontmatter type value; {} when there is none.

    The value is whatever YAML held: an unquoted ``type: [[Meeting]]`` is a nested
    list, which cannot be a dict key.
    """
    prof = (c.type_profiles or {}).get(okf_type) if isinstance(okf_type, str) else None
    return prof if isinstance(prof, dict) else {}


def profile_for(root: Path | None, content: str) -> tuple[str | None, dict[str, Any], Any]:
    c = _contract(root)
    if c is None:
        return None, {}, None
    fm = frontmatter_of(content)
    okf_type = fm.get(c.type_field) or fm.get(c.legacy_type_field)
    return okf_type, _profile(c, okf_type), c


def class_for(root: Path | None, rel: str, content: str) -> str | None:
    """History-sidecar class of a note: ``living``, ``record`` or None (no class).

    1. A type whose profile says ``class: record`` is always a record.
    2. Else the first path rule that matches ``rel``, sets ``class`` and, when it
       lists ``types``, lists the note's type (a missing type counts as the
       contract's ``default_okf_type``; case-insensitive).
    3. Else the type profile's ``class``.
    No contract, a sidecar path, or an unknown value: None.
    docs/contracts/history-sidecar.md.
    """
    return class_for_fm(_contract(root), rel, frontmatter_of(content))


def class_for_fm(c: Any, rel: str, fm: dict[str, Any]) -> str | None:
    """``class_for`` on an already-parsed frontmatter mapping and loaded contract."""
    from apo_engine.note_format import HISTORY_SIDECAR_GLOB
    from apo_engine.ext.okf.contract import NOTE_CLASSES, path_glob_match

    rel = (rel or "").replace("\\", "/").lstrip("/")
    if c is None or rel.endswith(HISTORY_SIDECAR_GLOB.lstrip("*")):
        return None
    okf_type = fm.get(c.type_field) or fm.get(c.legacy_type_field)
    prof = _profile(c, okf_type)
    type_cls = str(prof.get("class") or "").strip().lower()
    if type_cls == "record":
        return "record"
    note_type = str(okf_type or c.default_okf_type or "").lower()
    for rule in c.path_rules if rel else ():
        if not rule.note_class or not path_glob_match(rel, rule.match):
            continue
        if rule.class_types and note_type not in {t.lower() for t in rule.class_types}:
            continue
        return rule.note_class
    return type_cls if type_cls in NOTE_CLASSES else None


def history_fields(root: Path | None, content: str) -> list[str] | None:
    """Frontmatter keys whose change stamps a milestone; None = every non-engine key."""
    _, prof, _ = profile_for(root, content)
    raw = prof.get("history_fields")
    if not isinstance(raw, list):
        return None
    return [str(x) for x in raw if isinstance(x, str) and x.strip()]


def default_order(root: Path | None, content: str) -> tuple[str, str]:
    okf_type, prof, c = profile_for(root, content)
    if prof.get("dated_lists") in ORDERS:
        return prof["dated_lists"], f"default for {okf_type} notes"
    if c is not None and c.dated_lists in ORDERS:
        return c.dated_lists, "vault's default"
    return "oldest_first", "default"


def prepare_ops(root: Path | None, content: str, ops: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Inject list defaults, refuse writes to computed fields, coerce typed fields."""
    if not any(op.get("op") in ("add_item", "set_field") for op in ops):
        return ops
    from apo_engine.fm_path import top_level_key

    okf_type, prof, _ = profile_for(root, content)
    computed = prof.get("computed") or {}
    types = prof.get("field_types") or {}
    out = []
    for op in ops:
        kind = op.get("op")
        if kind == "add_item":
            order, source = default_order(root, content)
            op = {**op, "_default_order": order, "_default_source": source}
        elif kind == "set_field":
            name = top_level_key(str(op.get("field") or ""))
            if name in computed:
                ins = ", ".join(template_fields(_computed_spec(computed[name])["template"]))
                raise ListItemError(f"field {name!r} is computed from {ins} ({okf_type} notes): set those instead",
                                    code="computed_field")
            if name in types:
                op = {**op, "value": coerce_field(name, op.get("value"), str(types[name]))}
        out.append(op)
    return out


def apply_computed(root: Path | None, content: str, rel: str | None = None) -> tuple[str, list[str]]:
    """Rebuild computed fields and their mirror sections. Returns (content, what changed, readable)."""
    okf_type, prof, _ = profile_for(root, content)
    computed = prof.get("computed") or {}
    if not computed:
        return content, []
    from apo_engine.markdown_patch import (
        PatchError,
        _set_field_lines,
        apply_replace_section,
        find_section,
        has_subsections,
        join_lines,
        normalize_lines,
    )

    fm = frontmatter_of(content)
    had_nl = content.endswith("\n")
    lines = normalize_lines(content)
    changed = []
    for name, val in computed_values(fm, computed, rel).items():
        if fm.get(name) != val:
            lines = _set_field_lines(lines, name, val)
            changed.append(f"{name} = {json.dumps(val, ensure_ascii=False)}")
        sec = _computed_spec(computed[name]).get("section")
        if not sec:
            continue
        try:
            s = find_section(lines, sec, exact_only=True)
        except PatchError:
            continue
        if has_subsections(lines, s):
            # The mirror would replace the whole body, sub-sections included.
            changed.append(f"{SKIPPED_PREFIX}section '{sec}' not updated: it holds sub-sections")
            continue
        if [ln for ln in lines[s.body_start:s.body_end] if ln.strip()] != [val]:
            lines, _ = apply_replace_section(lines, sec, val)
            changed.append(f"section '{sec}' updated to match")
    return join_lines(lines, had_nl), changed
