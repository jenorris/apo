"""OKF contract loading, path rules, and glob matching.

The contract is a per-vault YAML file (``system/contracts/okf-contract.schema.yaml``).
When absent the engine stays convention-agnostic and OKF is off for that vault.
"""

from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from apo_engine.config import env_renamed

# Compiled glob patterns for path_rules (``**`` support on Py < 3.13).
_GLOB_RE_CACHE: dict[str, re.Pattern[str]] = {}


_CONTRACT_LOCK = threading.Lock()
_CONTRACT_CACHE: dict[str, tuple[float | None, "OkfContract | None"]] = {}


def _compile_glob(pat: str) -> re.Pattern[str]:
    """Compile a POSIX path glob with ``**`` (recursive) support."""
    out: list[str] = ["^"]
    i = 0
    n = len(pat)
    while i < n:
        if pat.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pat.startswith("**", i):
            out.append(".*")
            i += 2
        elif pat[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pat[i] == "?":
            out.append("[^/]")
            i += 1
        elif pat[i] == "[":
            j = i + 1
            if j < n and pat[j] == "!":
                j += 1
            if j < n and pat[j] == "]":
                j += 1
            while j < n and pat[j] != "]":
                j += 1
            if j >= n:
                out.append(re.escape(pat[i]))
                i += 1
            else:
                cls = pat[i : j + 1]
                if cls.startswith("[!"):
                    cls = "[^" + cls[2:]
                out.append(cls)
                i = j + 1
        else:
            out.append(re.escape(pat[i]))
            i += 1
    out.append("$")
    return re.compile("".join(out))


def path_glob_match(rel: str, pat: str) -> bool:
    """Match a vault-relative path against a glob (``**`` works on 3.11+).

    Uses ``PurePath.full_match`` on 3.13+; otherwise a ``**``-aware regex
    backport. Does not use ``fnmatch`` / ``Path.match`` — those treat ``*`` as
    crossing ``/`` or as a suffix match, which breaks OKF path_rules on CI.
    """
    rel = rel.replace("\\", "/").lstrip("/")
    pat = pat.replace("\\", "/")
    if not pat:
        return False
    path = PurePosixPath(rel)
    if hasattr(path, "full_match"):
        try:
            return bool(path.full_match(pat))
        except ValueError:
            return False
    compiled = _GLOB_RE_CACHE.get(pat)
    if compiled is None:
        compiled = _compile_glob(pat)
        _GLOB_RE_CACHE[pat] = compiled
    return compiled.fullmatch(rel) is not None


def match_rule(contract: OkfContract, rel_path: str) -> PathRule | None:
    rel = rel_path.replace("\\", "/").lstrip("/")
    path = PurePosixPath(rel)
    for rule in contract.path_rules:
        if rule.class_only:
            continue
        if path_glob_match(rel, rule.match):
            return rule
    name = path.name
    if name in contract.reserved_filenames and rel != "index.md":
        return PathRule(match=name, enforcement="reserved")
    if rel == "index.md":
        return PathRule(match="index.md", enforcement="exempt")
    return None


@dataclass
class PathRule:
    match: str
    enforcement: str = "soft"  # exempt | reserved | soft | hard
    okf_type: str | None = None
    required_fields: list[str] = field(default_factory=list)
    notes: str = ""
    # Extra (key, kind) link fields for notes this rule matches — extends the top level.
    link_fields: list[tuple[str, str]] = field(default_factory=list)
    # History-sidecar class for notes this rule matches (``class:`` in YAML):
    # living | record | None. See type_profiles.class_for for precedence.
    note_class: str | None = None
    # ``types:`` — okf_types the class applies to (case-insensitive). Empty = any type.
    class_types: list[str] = field(default_factory=list)
    # A rule with only match/class/types/notes sets a class and nothing else, so
    # match_rule skips it: it must not shadow enforcement rules for the same paths.
    class_only: bool = False
    # key → (under, folder_note) for this rule's folder-scoped link fields.
    link_scopes: dict[str, tuple[str, str | None]] = field(default_factory=dict)


@dataclass
class OkfContract:
    path: Path
    okf_version: str = "0.1"
    type_field: str = "okf_type"
    legacy_type_field: str = "type"
    core_required: list[str] = field(default_factory=lambda: ["okf_type", "description", "timestamp"])
    core_soft: list[str] = field(default_factory=lambda: ["title", "resource"])
    default_enforcement: str = "soft"
    default_okf_type: str = "Note"
    reserved_filenames: list[str] = field(default_factory=lambda: ["index.md", "log.md"])
    path_rules: list[PathRule] = field(default_factory=list)
    legacy_type_map: dict[str, str] = field(default_factory=dict)
    # Per-type agent/harness settings (computed fields, field_types, dated_lists, ...).
    type_profiles: dict[str, Any] = field(default_factory=dict)
    # Which way a dated list runs when it has too few dates to tell.
    dated_lists: str | None = None
    # --- OKF interchange conformance (SPEC §11) -------------------------------
    # SPEC requires a non-empty ``type`` on every concept frontmatter block.
    # Apo's native field is ``okf_type``; ``type`` is emitted alongside it so a
    # stamped vault is a conformant bundle. Unknown extra keys are explicitly
    # tolerated by SPEC §11 consumer obligations, so dual-emission is spec-legal.
    spec_type_field: str = "type"
    # fill   — write ``type`` only when absent/empty (preserves legacy taxonomies)
    # mirror — always force ``type`` to the resolved OKF type
    # off    — never emit ``type``
    spec_type_policy: str = "fill"
    # Consumer/spec validation profile: SPEC §11 requires exactly this much.
    spec_required: list[str] = field(default_factory=lambda: ["type"])
    # --- v0.2 producer provenance (SPEC §5, §13.1) ---------------------------
    # off     — emit nothing (default; v0.1 `timestamp` remains the only stamp)
    # forward — stamp `generated: {by, at}` on writes, alongside `timestamp`
    generated_policy: str = "off"
    #: Actor recorded in ``generated.by``. SPEC §7 forms: ``<producer>/<version>``,
    #: ``human:<id>``, ``process:<id>``.
    generated_by: str = "apo/engine"
    # --- Typed links (docs/links.md) -------------------------------------------
    #: Frontmatter fields that are links, as (fm_path key, edge kind). None = the
    #: engine defaults (links.DEFAULT_LINK_FIELDS); [] = no frontmatter links.
    link_fields: list[tuple[str, str]] | None = None
    #: Extra edge kinds ``query``'s ``within`` view treats as containment: kinds of
    #: ``link_fields`` entries marked ``contains: true`` plus ``containment_kinds:``.
    containment_kinds: list[str] = field(default_factory=list)
    #: (from kind, to kind) pairs ``query``'s ``edges`` view joins; [] = route_from/route_to.
    edge_kinds: list[tuple[str, str]] = field(default_factory=list)
    #: Folder-scoped link fields: key → (``under`` prefix, optional ``folder_note``
    #: stem). A plain id resolves only to a note under ``under`` whose stem is the
    #: id, or to ``<id>/<folder_note>``.
    link_scopes: dict[str, tuple[str, str | None]] = field(default_factory=dict)


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def resolve_contract_path(vault_root: Path, explicit: str | None = None) -> Path | None:
    if explicit is None:
        from apo_engine.vault_contracts import single_vault_override

        explicit = single_vault_override(env_renamed("APO_OKF_CONTRACT", "APO_OKF_PROFILE"))
    if explicit:
        p = Path(explicit).expanduser()
        return p if p.is_file() else None
    names = ("okf-contract.yaml", "okf-contract.schema.yaml", "okf-profile.schema.yaml")
    from apo_engine.vault_contracts import _overlay_dir

    overlay = _overlay_dir(vault_root)
    bases = [vault_root / "system" / "contracts", vault_root / "system" / "config"]
    if overlay is not None:
        bases.insert(0, overlay)  # overlay wins per file
    for base in bases:
        for name in names:
            candidate = base / name
            if candidate.is_file():
                return candidate
    return None


def enforcement_override() -> str | None:
    raw = os.environ.get("APO_OKF_ENFORCEMENT", "").strip().lower()
    if raw in {"off", "soft", "hard"}:
        return raw
    return None


def spec_type_policy_override() -> str | None:
    """``APO_OKF_SPEC_TYPE=fill|mirror|off`` — escape hatch for ``type`` emission."""
    raw = os.environ.get("APO_OKF_SPEC_TYPE", "").strip().lower()
    if raw in {"fill", "mirror", "off"}:
        return raw
    return None


def generated_policy_override() -> str | None:
    """``APO_OKF_GENERATED=off|forward`` — escape hatch for provenance emission."""
    raw = os.environ.get("APO_OKF_GENERATED", "").strip().lower()
    if raw in {"off", "forward"}:
        return raw
    return None


def generated_updates(
    contract: OkfContract,
    scalars: dict[str, str],
    *,
    refreshed: bool = False,
    now: str | None = None,
) -> dict[str, dict[str, str]]:
    """Return the ``{generated: …}`` update for a write, or ``{}``.

    SPEC §13.1 supersedes the v0.1 ``timestamp`` with ``generated: {by, at}``.
    Emission is **forward-only**: a concept gets ``generated`` when it is first
    written under this policy, and its ``at`` is refreshed only when the same
    write also refreshed ``timestamp``. Existing notes are never backfilled —
    the engine does not know who generated content it did not write, and
    inventing an actor would poison the trust family it is meant to feed.

    The value is a real mapping; ``frontmatter.set_structured_fields`` renders
    it as a single-line flow mapping in Markdown frontmatter (the scalar setter
    would quote it into a string) and as a nested block in YAML notes.
    """
    policy = generated_policy_override() or contract.generated_policy
    if policy != "forward":
        return {}
    existing = (scalars.get("generated") or "").strip()
    if existing and not refreshed:
        return {}
    return {
        "generated": {
            "by": contract.generated_by or "apo/engine",
            "at": now or utc_now(),
        }
    }


def spec_type_updates(
    contract: OkfContract,
    scalars: dict[str, str],
    resolved_type: str,
) -> dict[str, str]:
    """Return the ``{type: …}`` update needed to make this concept OKF-conformant.

    SPEC §11 conformance clause 2 requires a non-empty ``type`` on every
    frontmatter block. Apo keeps ``okf_type`` as its native field and emits
    ``type`` alongside it; SPEC §11 forbids consumers rejecting a bundle for
    unknown additional keys, so carrying both is conformant.

    Under the default ``fill`` policy an existing non-empty ``type`` is left
    untouched — vaults that use ``type`` as a legacy taxonomy (Apo's
    ``legacy_type_map``) stay conformant on their own value rather than having
    it overwritten.
    """
    spec_field = (contract.spec_type_field or "").strip()
    policy = spec_type_policy_override() or contract.spec_type_policy
    if policy == "off" or not spec_field or spec_field == contract.type_field:
        return {}
    value = (resolved_type or "").strip()
    if not value:
        return {}
    existing = (scalars.get(spec_field) or "").strip()
    if policy == "mirror":
        return {} if existing == value else {spec_field: value}
    return {} if existing else {spec_field: value}


def load_contract(path: Path) -> OkfContract:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"OKF contract must be a mapping: {path}")
    return parse_contract(data, path=path).normalized


# History-sidecar classes (docs/contracts/history-sidecar.md).
NOTE_CLASSES = ("living", "record")


_CLASS_ONLY_KEYS = frozenset({"match", "class", "types", "notes"})


def _note_class(raw: Any) -> str | None:
    """``living`` / ``record``, else None (unknown values are a check finding, not a class)."""
    text = str(raw).strip().lower() if raw is not None else ""
    return text if text in NOTE_CLASSES else None


def _contract_from_data(path: Path, data: dict[str, Any]) -> OkfContract:
    rules: list[PathRule] = []
    for raw in data.get("path_rules") or []:
        if not isinstance(raw, dict) or not raw.get("match"):
            continue
        req = raw.get("required_fields") or []
        if not isinstance(req, list):
            req = []
        rules.append(
            PathRule(
                match=str(raw["match"]),
                enforcement=str(raw.get("enforcement") or "soft").lower(),
                okf_type=str(raw["okf_type"]) if raw.get("okf_type") else None,
                required_fields=[str(x) for x in req],
                notes=str(raw.get("notes") or ""),
                link_fields=parse_link_fields(raw.get("link_fields")) or [],
                note_class=_note_class(raw.get("class")),
                class_types=[str(x) for x in (raw.get("types") or []) if isinstance(x, str) and x.strip()]
                if isinstance(raw.get("types"), list) else [],
                class_only="class" in raw and set(raw) <= _CLASS_ONLY_KEYS,
                link_scopes=parse_link_scopes(raw.get("link_fields")),
            )
        )

    legacy = data.get("legacy_type_map") or {}
    if not isinstance(legacy, dict):
        legacy = {}

    spec_policy = str(data.get("spec_type_policy") or "fill").lower()
    if spec_policy not in {"fill", "mirror", "off"}:
        spec_policy = "fill"

    gen_policy = str(data.get("generated_policy") or "off").lower()
    if gen_policy not in {"off", "forward"}:
        gen_policy = "off"

    tp = data.get("type_profiles") or {}
    if not isinstance(tp, dict):
        tp = {}
    dl = data.get("dated_lists")
    dl = dl if dl in ("oldest_first", "newest_first") else None
    return OkfContract(
        path=path,
        okf_version=str(data.get("okf_version") or "0.1"),
        type_field=str(data.get("type_field") or "okf_type"),
        legacy_type_field=str(data.get("legacy_type_field") or "type"),
        spec_type_field=str(data.get("spec_type_field") or "type"),
        spec_type_policy=spec_policy,
        spec_required=[str(x) for x in (data.get("spec_required") or ["type"])],
        generated_policy=gen_policy,
        generated_by=str(data.get("generated_by") or "apo/engine"),
        core_required=[str(x) for x in (data.get("core_required") or ["okf_type", "description", "timestamp"])],
        core_soft=[str(x) for x in (data.get("core_soft") or ["title", "resource"])],
        default_enforcement=str(data.get("default_enforcement") or "soft").lower(),
        default_okf_type=str(data.get("default_okf_type") or "Note"),
        reserved_filenames=[str(x) for x in (data.get("reserved_filenames") or ["index.md", "log.md"])],
        path_rules=rules,
        legacy_type_map={str(k): str(v) for k, v in legacy.items()},
        link_fields=parse_link_fields(data.get("link_fields")),
        containment_kinds=_containment_kinds(data),
        edge_kinds=parse_edge_kinds(data.get("edge_kinds")),
        link_scopes=parse_link_scopes(data.get("link_fields")),
        type_profiles=tp,
        dated_lists=dl,
    )


def _link_field_entry(raw: Any) -> tuple[str, str] | None:
    """``{key, kind}`` mapping, or a bare key string (kind = the key's last segment)."""
    from apo_engine import fm_path, links

    if isinstance(raw, str):
        key, kind = raw.strip(), ""
    elif isinstance(raw, dict):
        key, kind = str(raw.get("key") or "").strip(), str(raw.get("kind") or "").strip()
    else:
        return None
    if not key or "[]" in key:
        return None
    try:
        fm_path.split_path(key)
    except fm_path.FmPathError:
        return None
    kind = kind or key.rsplit(".", 1)[-1].split("[", 1)[0]
    kind = kind.lower().replace(" ", "_")
    return (key, kind) if links.is_kind_slug(kind) else None


def _kind_slug(raw: Any) -> str | None:
    from apo_engine import links

    kind = str(raw or "").strip().lower().replace(" ", "_")
    return kind if links.is_kind_slug(kind) else None


def _containment_kinds(data: dict[str, Any]) -> list[str]:
    """Kinds marked ``contains: true`` in any link_fields entry, plus ``containment_kinds:``."""
    out: list[str] = []
    raw_lists = [data.get("link_fields")] + [
        r.get("link_fields") for r in (data.get("path_rules") or []) if isinstance(r, dict)
    ]
    for raw in raw_lists:
        for item in raw if isinstance(raw, list) else []:
            if isinstance(item, dict) and item.get("contains") is True:
                entry = _link_field_entry(item)
                if entry and entry[1] not in out:
                    out.append(entry[1])
    extra = data.get("containment_kinds")
    for item in extra if isinstance(extra, list) else []:
        kind = _kind_slug(item)
        if kind and kind not in out:
            out.append(kind)
    return out


def parse_edge_kinds(raw: Any) -> list[tuple[str, str]]:
    """Contract ``edge_kinds: [{from, to}]`` → [(from_kind, to_kind)]; bad entries dropped."""
    out: list[tuple[str, str]] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        a, b = _kind_slug(item.get("from")), _kind_slug(item.get("to"))
        if a and b and (a, b) not in out:
            out.append((a, b))
    return out


def parse_link_fields(raw: Any) -> list[tuple[str, str]] | None:
    """Contract ``link_fields`` → [(key, kind)]; None when absent (engine defaults apply)."""
    if raw is None or not isinstance(raw, list):
        return None
    out: list[tuple[str, str]] = []
    for item in raw:
        entry = _link_field_entry(item)
        if entry and entry not in out:
            out.append(entry)
    return out


def _scope_under(raw: Any) -> str | None:
    """``under`` → normalized ``dir/`` prefix (lowercase), or None when invalid."""
    if not isinstance(raw, str):
        return None
    v = raw.strip().replace("\\", "/").strip("/")
    if not v or v.startswith(".") or "/../" in f"/{v}/" or "*" in v:
        return None
    return v.translate(_ASCII_LOWER) + "/"


def _scope_note(raw: Any) -> str | None | bool:
    """``folder_note`` → lowercase stem, None when absent, False when invalid."""
    if raw is None:
        return None
    if not isinstance(raw, str):
        return False
    from apo_engine import links

    v = raw.strip()
    return v.lower() if v and links.is_kind_slug(v.lower()) and v == v.strip() and " " not in v else False


_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def parse_link_scopes(raw: Any) -> dict[str, tuple[str, str | None]]:
    """Folder-scoped entries of a ``link_fields`` list → {key: (under, folder_note)}."""
    out: dict[str, tuple[str, str | None]] = {}
    if not isinstance(raw, list):
        return out
    for item in raw:
        if not isinstance(item, dict) or "under" not in item:
            continue
        entry = _link_field_entry(item)
        under = _scope_under(item.get("under"))
        note = _scope_note(item.get("folder_note"))
        if entry is None or under is None or note is False:
            continue
        out.setdefault(entry[0], (under, note))
    return out


def link_scopes_for(contract: OkfContract | None, rel_path: str) -> dict[str, tuple[str, str | None]]:
    """Folder scopes for one note: contract top level plus its path rule's extras."""
    if contract is None:
        return {}
    out = dict(contract.link_scopes)
    rule = match_rule(contract, rel_path)
    if rule is not None:
        for k, v in rule.link_scopes.items():
            out.setdefault(k, v)
    return out


def link_fields_for(contract: OkfContract | None, rel_path: str) -> tuple[tuple[str, str], ...]:
    """Link fields for one note: contract top level (or defaults), plus its path rule's extras."""
    from apo_engine import links

    if contract is None:
        return links.DEFAULT_LINK_FIELDS
    base = list(links.DEFAULT_LINK_FIELDS if contract.link_fields is None else contract.link_fields)
    rule = match_rule(contract, rel_path)
    if rule is not None:
        keys = {k for k, _ in base}
        base.extend(e for e in rule.link_fields if e[0] not in keys)
    return tuple(base)


def link_fields_fingerprint(contract: OkfContract | None) -> str:
    """Stable digest of every link-field declaration — a change re-extracts links."""
    import hashlib
    import json

    if contract is None:
        payload: Any = None
    else:
        payload = [
            contract.link_fields,
            [[r.match, r.link_fields] for r in contract.path_rules if r.link_fields],
        ]
        scopes = [
            sorted(contract.link_scopes.items()),
            [[r.match, sorted(r.link_scopes.items())] for r in contract.path_rules if r.link_scopes],
        ]
        if scopes != [[], []]:
            payload.append(scopes)  # unscoped contracts keep their old fingerprint
    raw = json.dumps(payload, sort_keys=True).encode("utf-8")
    return hashlib.blake2b(raw, digest_size=8).hexdigest()


ENFORCEMENTS = ("exempt", "reserved", "soft", "hard")
SPEC_TYPE_POLICIES = ("fill", "mirror", "off")
GENERATED_POLICIES = ("off", "forward")
# Top-level keys the engine loader actually reads. ``bundle_root`` is the
# template's documentation pointer; ``okf_contract_version`` is the generic
# contract version key; ``type_profiles`` is shape-checked only (its last
# engine reader, the scratchpad commit validator, was retired in 0.33.0).
# Anything else is silently ignored on load — ``check_contract`` makes that
# visible.
KNOWN_TOP_KEYS = frozenset(
    {
        "okf_version",
        "okf_contract_version",
        "bundle_root",
        "type_field",
        "legacy_type_field",
        "spec_type_field",
        "spec_type_policy",
        "spec_required",
        "generated_policy",
        "generated_by",
        "core_required",
        "core_soft",
        "default_enforcement",
        "default_okf_type",
        "reserved_filenames",
        "path_rules",
        "legacy_type_map",
        "type_profiles",
        "dated_lists",
        "link_fields",
        "containment_kinds",
        "edge_kinds",
    }
)
KNOWN_RULE_KEYS = frozenset(
    {"match", "enforcement", "okf_type", "required_fields", "notes", "link_fields", "class", "types"}
)


def _type_profile_findings(value: Any) -> list[dict[str, str]]:
    """History-sidecar keys of each profile; the other profile keys are not checked here."""
    from apo_engine import vault_contracts as vc

    if not isinstance(value, dict):
        return []
    out: list[dict[str, str]] = []
    for name, prof in value.items():
        where = f"type_profiles.{name}"
        if not isinstance(prof, dict):
            out.append(vc.finding("contract.invalid_shape", where, f"{where} must be a mapping"))
            continue
        f = vc.enum_finding(prof.get("class"), NOTE_CLASSES, f"{where}.class")
        if f:
            out.append(f)
        out.extend(vc.str_list_findings(prof.get("history_fields"), f"{where}.history_fields"))
        if prof.get("history_fields") is not None and str(prof.get("class") or "").lower() != "living":
            out.append(
                vc.finding(
                    "contract.invalid_value",
                    f"{where}.history_fields",
                    "history_fields only applies to class: living; ignored",
                )
            )
        every = prof.get("history_every")
        shape = vc.str_list_findings(every, f"{where}.history_every")
        out.extend(shape)
        if every is not None and str(prof.get("class") or "").lower() != "living":
            out.append(
                vc.finding(
                    "contract.invalid_value",
                    f"{where}.history_every",
                    "history_every only applies to class: living; ignored",
                )
            )
        tracked = prof.get("history_fields")
        if not shape and isinstance(every, list) and isinstance(tracked, list):
            extra = [f for f in every if f not in tracked]
            if extra:
                out.append(
                    vc.finding(
                        "contract.invalid_value",
                        f"{where}.history_every",
                        f"history_every lists {', '.join(map(str, extra))}, not in history_fields; "
                        "a change there never stamps",
                    )
                )
    return out


def _link_fields_findings(value: Any, where: str) -> list[dict[str, str]]:
    from apo_engine import vault_contracts as vc

    if value is None:
        return []
    if not isinstance(value, list):
        return [vc.finding("contract.invalid_shape", where, f"{where} must be a list of {{key, kind}}")]
    out: list[dict[str, str]] = []
    for i, item in enumerate(value):
        if isinstance(item, dict) and "under" in item and _scope_under(item.get("under")) is None:
            out.append(vc.finding(
                "contract.invalid_shape", f"{where}[{i}].under",
                "under must be a folder path relative to the vault root (no .., no globs); "
                "scope dropped on load",
            ))
        if isinstance(item, dict) and _scope_note(item.get("folder_note")) is False:
            out.append(vc.finding(
                "contract.invalid_shape", f"{where}[{i}].folder_note",
                "folder_note must be a file stem slug ([a-z][a-z0-9_-]*); scope dropped on load",
            ))
        if _link_field_entry(item) is None:
            out.append(
                vc.finding(
                    "contract.invalid_shape",
                    f"{where}[{i}]",
                    "link field needs a frontmatter key path (dots, [N], [id=x]; no []) "
                    "and a kind slug ([a-z][a-z0-9_-]*); dropped on load",
                )
            )
    return out


def _query_kind_findings(data: dict[str, Any]) -> list[dict[str, str]]:
    from apo_engine import vault_contracts as vc

    out = list(vc.str_list_findings(data.get("containment_kinds"), "containment_kinds"))
    for i, k in enumerate(data.get("containment_kinds") or [] if isinstance(data.get("containment_kinds"), list) else []):
        if isinstance(k, str) and _kind_slug(k) is None:
            out.append(vc.finding("contract.invalid_value", f"containment_kinds[{i}]",
                                  "not a kind slug ([a-z][a-z0-9_-]*); dropped on load"))
    raw = data.get("edge_kinds")
    if raw is None:
        return out
    if not isinstance(raw, list):
        return out + [vc.finding("contract.invalid_shape", "edge_kinds", "edge_kinds must be a list of {from, to}")]
    for i, item in enumerate(raw):
        if not isinstance(item, dict) or not (_kind_slug(item.get("from")) and _kind_slug(item.get("to"))):
            out.append(vc.finding("contract.invalid_shape", f"edge_kinds[{i}]",
                                  "edge kind pair needs from and to kind slugs; dropped on load"))
    return out


def check_contract(data: dict[str, Any]) -> list[dict[str, str]]:
    """Shape findings for a parsed OKF contract (advisory, never blocks).

    ``load_contract`` coerces silently — an unknown ``enforcement`` becomes
    ``soft``, a rule without ``match`` is dropped, an unknown top-level key is
    ignored. Each of those is reported here so ``vault(contracts)`` / ``vault(lint)``
    show what the engine will actually do with the file.
    """
    from apo_engine import vault_contracts as vc

    findings = vc.unknown_key_findings(data, KNOWN_TOP_KEYS)
    for key, allowed in (
        ("default_enforcement", ("soft", "hard")),
        ("spec_type_policy", SPEC_TYPE_POLICIES),
        ("generated_policy", GENERATED_POLICIES),
    ):
        f = vc.enum_finding(data.get(key), allowed, key)
        if f:
            findings.append(f)
    for key in ("core_required", "core_soft", "spec_required", "reserved_filenames"):
        findings.extend(vc.str_list_findings(data.get(key), key))
    f = vc.mapping_finding(data.get("legacy_type_map"), "legacy_type_map")
    if f:
        findings.append(f)
    f = vc.mapping_finding(data.get("type_profiles"), "type_profiles")
    if f:
        findings.append(f)
    findings.extend(_type_profile_findings(data.get("type_profiles")))
    findings.extend(_link_fields_findings(data.get("link_fields"), "link_fields"))
    findings.extend(_query_kind_findings(data))
    rules = data.get("path_rules")
    if rules is None:
        return findings
    if not isinstance(rules, list):
        findings.append(
            vc.finding("contract.invalid_shape", "path_rules", "path_rules must be a list of rules")
        )
        return findings
    for i, rule in enumerate(rules):
        where = f"path_rules[{i}]"
        if not isinstance(rule, dict):
            findings.append(vc.finding("contract.invalid_shape", where, "rule must be a mapping"))
            continue
        if not str(rule.get("match") or "").strip():
            findings.append(
                vc.finding(
                    "contract.invalid_shape", where, "rule has no match glob and is dropped on load"
                )
            )
        findings.extend(vc.unknown_key_findings(rule, KNOWN_RULE_KEYS, prefix=where))
        f = vc.enum_finding(rule.get("enforcement"), ENFORCEMENTS, f"{where}.enforcement")
        if f:
            findings.append(f)
        findings.extend(vc.str_list_findings(rule.get("required_fields"), f"{where}.required_fields"))
        findings.extend(_link_fields_findings(rule.get("link_fields"), f"{where}.link_fields"))
        f = vc.enum_finding(rule.get("class"), NOTE_CLASSES, f"{where}.class")
        if f:
            findings.append(f)
        findings.extend(vc.str_list_findings(rule.get("types"), f"{where}.types"))
        if rule.get("types") is not None and rule.get("class") is None:
            findings.append(
                vc.finding("contract.invalid_value", f"{where}.types", "types only applies with class; ignored")
            )
    return findings


def parse_contract(data: dict[str, Any], *, path: Path | None = None):
    """Normalize OKF runtime state and checker findings from one parsed mapping."""
    from apo_engine import vault_contracts as vc

    contract_path = path or Path("<contract>")
    return vc.ContractParse(
        _contract_from_data(contract_path, data),
        tuple(check_contract(data)),
    )


def get_contract(vault_root: Path) -> OkfContract | None:
    """Load and cache contract for vault_root. None = OKF off for this vault."""
    contract_path = resolve_contract_path(vault_root)
    if contract_path is None:
        return None
    key = str(vault_root.resolve())
    try:
        mtime = contract_path.stat().st_mtime
    except OSError:
        return None
    with _CONTRACT_LOCK:
        stamp = (str(contract_path), mtime)  # path too: an overlay can replace the file
        cached = _CONTRACT_CACHE.get(key)
        if cached and cached[0] == stamp:
            return cached[1]
        try:
            contract = load_contract(contract_path)
        except (OSError, ValueError, yaml.YAMLError):
            _CONTRACT_CACHE[key] = (stamp, None)
            return None
        _CONTRACT_CACHE[key] = (stamp, contract)
        return contract


def clear_contract_cache() -> None:
    with _CONTRACT_LOCK:
        _CONTRACT_CACHE.clear()
