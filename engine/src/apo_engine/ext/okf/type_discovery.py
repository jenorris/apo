"""Type discovery: spot types forming in a vault's notes and recommend aligning them.

Read-only. It never writes a note or the contract: it reports flaws (with a
``suggested_op`` where the fix is clear) and a draft contract, simulated with
``okf_dry_run``. Naming and folder layout are flagged for a person to decide:
proposed types get placeholder names, spelling variants are counted without
picking a winner, and scattered notes get a question rather than a move.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from itertools import combinations
from pathlib import Path
from typing import Any

import yaml

from apo_engine import list_items as LI
from apo_engine.flaws import Flaw, suggest_fields
from apo_engine.frontmatter_repair import _fm_block, apply_invalid_yaml_fix
from apo_engine.ext.okf.contract import get_contract, match_rule, path_glob_match

# Thresholds, tuned against the Grid and comfyui vaults (2026-12-06).
MIN_GROUP = 3            # notes needed before a shape, type or pattern counts
MIN_FEATURES = 2         # distinguishing features a shape needs to be a candidate type
COMMON_KEY_SHARE = 0.8   # a key on this share of all notes distinguishes nothing
UNTYPED_SHARE = 0.5      # a shape is a candidate when this share of it is untyped
MIXED_TOP_SHARE = 0.8    # ... or when its most common type covers less than this
REQUIRED_SHARE = 0.9     # a key on this share of a type is a required field
COMPUTED_SHARE = 0.95    # a field matching one template this often is computed
DATED_MIN_LISTS = 3      # dated lists needed before proposing a direction
DATED_AGREE = 2 / 3      # share of them that must run the same way

#: Fields written by hand: a pattern in them is reported, never drafted as computed.
HAND_WRITTEN = {"title", "description"}
#: Fields that are never templates or required-field evidence.
VOLATILE = {"timestamp", "okf_type", "type", "generated", "updated", "modified", "okf_version"}
_CONTRACT_DIR = "system/contracts/"
_MAX_PATHS = 10


@dataclass
class _Note:
    rel: str
    lines: list[str]
    fm: dict[str, Any]
    has_fm: bool
    invalid: bool = False
    fixable: bool = False
    headings: tuple[str, ...] = ()
    fname: str = "other"
    ntype: str | None = None
    legacy: str | None = None
    rule_type: str | None = None
    features: frozenset = field(default_factory=frozenset)


def _s(v: Any) -> str:
    if isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, date):
        return v.isoformat()
    return str(v)


def _scalar(v: Any) -> bool:
    return v is not None and not isinstance(v, (list, dict))


def _fname_class(stem: str) -> str:
    if re.match(r"^\d{4}-\d{2}-\d{2}", stem):
        return "dated"
    if re.fullmatch(r"[A-Z0-9_]+", stem):
        return "upper"
    if re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", stem):
        return "kebab"
    if re.fullmatch(r"[a-z0-9]+(_[a-z0-9]+)+", stem):
        return "snake"
    return "other"


def _parse(rel: str, text: str) -> _Note:
    lines = text.split("\n")
    span = _fm_block(text)
    fm: dict[str, Any] = {}
    invalid = fixable = False
    body_from = 0
    if span:
        body_from = span[1] + 1
        try:
            data = yaml.safe_load("\n".join(lines[span[0]:span[1]]))
        except yaml.YAMLError:
            invalid = True
            fixed = apply_invalid_yaml_fix(text)
            fixable = fixed != text
            data = None
            if fixable:
                fs = _fm_block(fixed)
                fl = fixed.split("\n")
                data = yaml.safe_load("\n".join(fl[fs[0]:fs[1]]))
        fm = data if isinstance(data, dict) else {}
    heads, fence = [], False
    for ln in lines[body_from:]:
        if ln.lstrip().startswith(("```", "~~~")):
            fence = not fence
        elif not fence and ln.startswith("## "):
            heads.append(ln[3:].strip().lower())
    stem = rel.rsplit("/", 1)[-1][:-3]
    return _Note(rel, lines, fm, bool(span), invalid, fixable, tuple(heads), _fname_class(stem))


def _scan(root: Path) -> list[_Note]:
    out = []
    for p in sorted(root.rglob("*.md")):
        rel = p.relative_to(root).as_posix()
        if any(part.startswith(".") for part in rel.split("/")) or rel.startswith(("system/contracts/", "system/config/")):
            continue
        try:
            out.append(_parse(rel, p.read_text(encoding="utf-8")))
        except (OSError, UnicodeDecodeError):
            continue
    return out


def _value_kind(v: Any) -> str:
    if isinstance(v, datetime):
        return "datetime"
    if isinstance(v, date):
        return "date"
    if isinstance(v, list):
        return "list"
    s = _s(v)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return "date"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}[T ][\d:.]+(Z|[+-][\d:]+)?", s):
        return "datetime"
    return "text"


def _common_dir(rels: list[str]) -> str:
    parts = [r.split("/")[:-1] for r in rels]
    pre = []
    for seg in zip(*parts):
        if len(set(seg)) != 1:
            break
        pre.append(seg[0])
    return "/".join(pre)


def _glob_for(rels: list[str]) -> str | None:
    d = _common_dir(rels)
    if not d:
        return None
    one_dir = len({r.rsplit("/", 1)[0] for r in rels}) == 1
    return f"{d}/*.md" if one_dir else f"{d}/**/*.md"


# ---------------------------------------------------------------- profiles


def _context(n: _Note, root_dir: str) -> dict[str, Any]:
    ctx = {k: _s(v) for k, v in n.fm.items() if _scalar(v)}
    b = LI.path_builtins(n.rel)
    ctx.update(b)
    return ctx


def _atoms(n: _Note, root_dir: str, skip: str) -> list[tuple[str, str, bool]]:
    """(placeholder, value, is_builtin) a field's value may be built from."""
    out = [(k, _s(v), False) for k, v in n.fm.items()
           if k != skip and k not in VOLATILE and _scalar(v) and len(_s(v)) >= 3]
    b = LI.path_builtins(n.rel)
    out += [("_path", b["_path"], True), ("_stem", b["_stem"], True)]
    if root_dir and b["_path"].startswith(root_dir + "/"):
        out.append((f"_path|strip:{root_dir}/", b["_path"][len(root_dir) + 1:], True))
    if n.fname == "dated":
        d = LI.item_date(b["_stem"])
        if d:
            out.append(("_stem|date", LI._fmt_date(d), True))
    return [a for a in out if len(a[1]) >= 3]


def _template_of(value: str, atoms: list[tuple[str, str, bool]]) -> str | None:
    segs: list[tuple[str, str]] = [("lit", value)]
    for name, val, _b in sorted(atoms, key=lambda a: (-len(a[1]), a[2])):
        nxt: list[tuple[str, str]] = []
        for kind, s in segs:
            if kind != "lit" or val not in s:
                nxt.append((kind, s))
                continue
            pieces = s.split(val)
            for i, piece in enumerate(pieces):
                if piece:
                    nxt.append(("lit", piece))
                if i < len(pieces) - 1:
                    nxt.append(("var", name))
        segs = nxt
    if not any(k == "var" for k, _ in segs):
        return None
    if any(k == "lit" and re.search(r"[{}\[\]]", s) for k, s in segs):
        return None
    return "".join(s if k == "lit" else "{" + s + "}" for k, s in segs)


def _allowed_misses(n: int) -> int:
    """Exceptions a computed pattern may have: 5%, but one is tolerated from 6 notes up."""
    return max(int((1 - COMPUTED_SHARE) * n), 1 if n >= 6 else 0)


def _infer_computed(notes: list[_Note], declared: set[str]) -> list[dict[str, Any]]:
    # Strip only the type's top folder, so `lora` reads {_path|strip:loras/}, not Krea2/{...}.
    root_dir = _common_dir([n.rel for n in notes]).split("/", 1)[0]
    fields = Counter(k for n in notes for k, v in n.fm.items() if _scalar(v))
    out = []
    for f, have in fields.items():
        if f in VOLATILE or f in declared or have < MIN_GROUP:
            continue
        holders = [n for n in notes if _scalar(n.fm.get(f))]
        tpls = Counter()
        for n in holders:
            t = _template_of(_s(n.fm[f]), _atoms(n, root_dir, f))
            if t:
                tpls[t] += 1
        for tpl, _c in tpls.most_common(3):
            if f in LI.template_fields(tpl):
                continue
            misses = [n.rel for n in holders
                      if LI.render_template(tpl, _context(n, root_dir)) != _s(n.fm[f])]
            hits = len(holders) - len(misses)
            if hits >= MIN_GROUP and len(misses) <= _allowed_misses(len(holders)):
                out.append({"field": f, "template": tpl, "matches": hits, "of": len(holders),
                            "notes_with_field": len(holders), "notes": len(notes),
                            "exceptions": misses[:_MAX_PATHS], "hand_written": f in HAND_WRITTEN})
                break
    return out


def _infer_dated(notes: list[_Note]) -> dict[str, Any] | None:
    runs = Counter()
    for n in notes:
        for d in LI.dated_lists(n.lines):
            runs[d["order"]] += 1
    total = sum(runs.values())
    if total < DATED_MIN_LISTS:
        return None
    order, c = runs.most_common(1)[0]
    if c < DATED_AGREE * total:
        return {"order": None, "lists": dict(runs)}
    return {"order": order, "lists": dict(runs)}


def _profile(notes: list[_Note], core: set[str], declared: dict[str, Any]) -> dict[str, Any]:
    keys = Counter(k for n in notes for k in n.fm)
    required = sorted(k for k, c in keys.items()
                      if c >= REQUIRED_SHARE * len(notes) and k not in core and k not in VOLATILE)
    return {
        "required_fields": required,
        "dated_lists": _infer_dated(notes),
        "computed": _infer_computed(notes, set((declared or {}).get("computed") or {})),
    }


# ---------------------------------------------------------------- links


_WIKI_RE = re.compile(r"\[\[([^\]|#]+)(?:[#|][^\]]*)?\]\]")
_MDLINK_RE = re.compile(r"\]\(([^)\s#]+\.md)(?:#[^)]*)?\)")


def _inbound(notes: list[_Note], rel: str) -> dict[str, int]:
    """Links to rel that spell its path (break on a move) vs bare [[stem]] (survive)."""
    no_ext = rel[:-3]
    stem = no_ext.rsplit("/", 1)[-1]
    spelled = bare = 0
    for n in notes:
        if n.rel == rel:
            continue
        text = "\n".join(n.lines)
        for m in _WIKI_RE.finditer(text):
            t = m.group(1).strip()
            t = t[:-3] if t.endswith(".md") else t
            if "/" in t and t.split(":", 1)[-1] == no_ext:
                spelled += 1
            elif t == stem:
                bare += 1
        for m in _MDLINK_RE.finditer(text):
            t = m.group(1).lstrip("./")
            if t == rel or t.endswith("/" + rel):
                spelled += 1
    return {"break": spelled, "survive": bare}


# ---------------------------------------------------------------- report


def discover_types(vault_root: Path, vault_name: str = "", *, dry_run: bool = True) -> dict[str, Any]:
    """Shapes forming into types, type drift, inferred profiles and a draft contract."""
    from apo_engine.ext.okf.dry_run import okf_dry_run

    contract = get_contract(vault_root)
    tf = contract.type_field if contract else "okf_type"
    ltf = contract.legacy_type_field if contract else "type"
    default_t = (contract.default_okf_type if contract else "Note") or "Note"
    core = set(contract.core_required if contract else []) | {"title"}
    profiles = dict(contract.type_profiles or {}) if contract else {}
    generic = {"", "note", default_t.casefold()}

    notes = _scan(vault_root)
    total = len(notes) or 1
    key_share = Counter(k for n in notes for k in n.fm)
    for n in notes:
        n.ntype = _s(n.fm[tf]).strip() if _scalar(n.fm.get(tf)) else None
        n.legacy = _s(n.fm[ltf]).strip() if ltf != tf and _scalar(n.fm.get(ltf)) else None
        rule = match_rule(contract, n.rel) if contract else None
        n.rule_type = rule.okf_type if rule else None
        feats = {f"key:{k}" for k in n.fm if key_share[k] < COMMON_KEY_SHARE * total and k not in VOLATILE}
        if n.headings:
            feats.add("headings:" + " / ".join(n.headings))
        if n.fname == "dated":
            feats.add("filename:dated")
        n.features = frozenset(feats)

    def typed(n: _Note) -> str | None:
        t = n.ntype or n.rule_type
        return None if (t or "").casefold() in generic else t

    flaws: list[Flaw] = []

    # Frontmatter YAML first: everything else reads it.
    for n in notes:
        if n.invalid:
            flaws.append(Flaw(code="frontmatter.invalid_yaml", severity="info" if n.fixable else "warn",
                              path=n.rel, vault=vault_name or None,
                              remediation="auto" if n.fixable else "human",
                              message="frontmatter is not valid YAML" + (
                                  "; quoting a value that holds ': ' fixes it, applied on the next write"
                                  if n.fixable else "; fix it by hand")))

    # Candidate types: untyped notes collected by top folder, then by shape.
    candidates: list[dict[str, Any]] = []
    claimed: set[str] = set()
    by_top: dict[str, list[_Note]] = defaultdict(list)
    for n in notes:
        if "/" in n.rel and typed(n) is None:
            by_top[n.rel.split("/", 1)[0]].append(n)
    for top, grp in sorted(by_top.items()):
        if len(grp) < MIN_GROUP:
            continue
        shapes = Counter(frozenset(f for f in n.features if f.startswith("key:")) for n in grp)
        candidates.append({"basis": "folder", "folder": top, "notes": [n.rel for n in grp],
                           "sub_shapes": [{"keys": sorted(k[4:] for k in s), "notes": c}
                                          for s, c in shapes.most_common() if c >= 2]})
        claimed.update(n.rel for n in grp)
    by_shape: dict[frozenset, list[_Note]] = defaultdict(list)
    for n in notes:
        if len(n.features) >= MIN_FEATURES:
            by_shape[n.features].append(n)
    for feats, grp in by_shape.items():
        if len(grp) < MIN_GROUP or all(n.rel in claimed for n in grp):
            continue
        types = Counter((typed(n) or "").casefold() for n in grp)
        untyped = types.get("", 0) / len(grp)
        top_share = max(c for t, c in types.items() if t) / len(grp) if any(types) else 0
        if untyped >= UNTYPED_SHARE:
            why = "mostly untyped"
        elif top_share < MIXED_TOP_SHARE:
            why = "one shape, several types"
        else:
            continue
        candidates.append({"basis": "shape", "why": why, "features": sorted(feats),
                           "types": {t or "(none)": c for t, c in types.items()},
                           "notes": [n.rel for n in grp]})
    for i, cand in enumerate(candidates, 1):
        grp = [n for n in notes if n.rel in set(cand["notes"])]
        cand["placeholder_name"] = f"Proposed{i}"
        cand["glob"] = _glob_for(cand["notes"])
        cand["profile"] = _profile(grp, core, {})
        cand["count"] = len(cand["notes"])
        cand["notes"] = cand["notes"][:_MAX_PATHS]
        where = f"under {cand['glob']}" if cand["glob"] else "scattered across folders: where should they live?"
        what = (f"{cand['count']} untyped notes in {cand['folder']}/" if cand["basis"] == "folder"
                else f"{cand['count']} notes share a shape ({cand['why']})")
        flaws.append(Flaw(code="type.candidate", severity="info", path=grp[0].rel, vault=vault_name or None,
                          remediation="human", evidence={k: v for k, v in cand.items() if k != "profile"},
                          message=f"{what}, {where}: a type forming; name it ({cand['placeholder_name']} is a placeholder)"))

    # Drift: a type is a proper noun, so it starts with a capital; and one type written several ways.
    for fld in dict.fromkeys((tf, ltf)):
        # One flaw per lowercase value, not per note: renaming a type is one decision
        # (it changes filters and scripts keyed on the value), so a person makes it.
        # Only the type field: legacy `type` values are keys of legacy_type_map, often lowercase.
        lower: dict[str, list[str]] = defaultdict(list)
        for n in (notes if fld == tf else []):
            v = _s(n.fm[fld]).strip() if _scalar(n.fm.get(fld)) else ""
            if v and v[0].isalpha() and v[0].islower():
                lower[v].append(n.rel)
        for v, paths in sorted(lower.items(), key=lambda kv: -len(kv[1])):
            proper = v[0].upper() + v[1:]
            flaws.append(Flaw(code="type.case", severity="info", path=paths[0], vault=vault_name or None,
                              remediation="human",
                              evidence={"field": fld, "value": v, "proper": proper, "notes": len(paths),
                                        "paths": paths[:_MAX_PATHS]},
                              message=f"`{fld}` {v} ({len(paths)} notes) is a type, a proper noun: {proper} "
                                      "reads better. Renaming changes filters and scripts that match the "
                                      "value, so decide it once (contract legacy_type_map), not note by note"))
        vals = Counter(_s(n.fm[fld]).strip() for n in notes if _scalar(n.fm.get(fld)))
        if fld != tf and vals == Counter(_s(n.fm[tf]).strip() for n in notes if _scalar(n.fm.get(tf))):
            continue  # the spec `type` mirrors okf_type: report its drift once, on okf_type
        groups: dict[str, Counter] = defaultdict(Counter)
        for v, c in vals.items():
            groups[v.casefold()][v] = c
        for variants in groups.values():
            if len(variants) > 1:
                rare = min(variants, key=variants.get)
                paths = [n.rel for n in notes if _scalar(n.fm.get(fld)) and _s(n.fm[fld]).strip() == rare]
                caps = [v for v in variants if v[0].isupper()]
                advice = (f"; use {caps[0]} (a type is a proper noun)" if len(caps) == 1
                          else "; choose one")
                flaws.append(Flaw(code="type.spelling", severity="info", path=paths[0], vault=vault_name or None,
                                  remediation="human",
                                  evidence={"field": fld, "variants": dict(variants.most_common()),
                                            "rarest_paths": paths[:_MAX_PATHS],
                                            **({"recommended": caps[0]} if len(caps) == 1 else {})},
                                  message=f"`{fld}` is written {len(variants)} ways: "
                                          + ", ".join(f"{v} ({c})" for v, c in variants.most_common())
                                          + advice))

    # Drift: the legacy type field disagreeing with the type field.
    if ltf != tf:
        legacy_map = {k.casefold(): v for k, v in ((contract.legacy_type_map or {}) if contract else {}).items()}
        pairs: dict[tuple[str, str], list[str]] = defaultdict(list)
        for n in notes:
            if n.ntype and n.legacy and n.legacy != n.ntype and legacy_map.get(n.legacy.casefold()) != n.ntype:
                pairs[(n.ntype, n.legacy)].append(n.rel)
        for (t, lg), paths in sorted(pairs.items(), key=lambda kv: -len(kv[1])):
            flaws.append(Flaw(code="type.legacy_mismatch", severity="info", path=paths[0], vault=vault_name or None,
                              remediation="human",
                              evidence={tf: t, ltf: lg, "count": len(paths), "paths": paths[:_MAX_PATHS]},
                              message=f"{len(paths)} note{'s' if len(paths) != 1 else ''} with {tf} {t} but {ltf} {lg}; "
                                      f"decide whether {ltf} should mirror {tf}"))

    # Drift: a type that doesn't match its folder's rule. The note's shape decides the suggestion.
    by_rule_type: dict[str, list[_Note]] = defaultdict(list)
    for n in notes:
        if n.rule_type and n.ntype == n.rule_type:
            by_rule_type[n.rule_type].append(n)
    shape_of = {t: Counter(m.fname for m in grp).most_common(1)[0][0] for t, grp in by_rule_type.items()}
    keysets_of = {t: {frozenset(m.fm) for m in grp} for t, grp in by_rule_type.items()}
    moves = []
    for n in notes:
        if not (n.rule_type and n.ntype) or n.ntype == n.rule_type:
            continue
        here = n.rule_type
        fits_here = (n.fname == shape_of.get(here) and n.fname != "kebab") or frozenset(n.fm) in keysets_of.get(here, ())
        ev: dict[str, Any] = {tf: n.ntype, "folder_rule_type": here}
        if fits_here:
            op = suggest_fields(n.rel, values={tf: here})
            msg = f"{tf} is {n.ntype} but the note fits its folder's {here} notes; retype it"
        else:
            target = next((r for r in (contract.path_rules if contract else [])
                           if r.okf_type == n.ntype and "*" in r.match), None)
            dst_dir = target.match.split("*", 1)[0].rstrip("/") if target else ""
            fits_there = target and (n.fname == shape_of.get(n.ntype) or frozenset(n.fm) in keysets_of.get(n.ntype, ()))
            if fits_there and dst_dir:
                dst = f"{dst_dir}/{n.rel.rsplit('/', 1)[-1]}"
                links = _inbound(notes, n.rel)
                ev.update(dst=dst, links=links)
                moves.append({"src": n.rel, "dst": dst, **links})
                op = {"tool": "move_note", "src": n.rel, "dst": dst}
                msg = (f"{tf} is {n.ntype} and the note fits the {n.ntype} notes in {dst_dir}/; "
                       f"moving it breaks {links['break']} link(s)")
            else:
                op = None
                msg = f"{tf} is {n.ntype} but its folder's rule says {here}; retype or move it?"
        flaws.append(Flaw(code="type.off_rule", severity="info", path=n.rel, vault=vault_name or None,
                          remediation="llm" if op else "human", evidence=ev, suggested_op=op, message=msg))

    # Drift: one concept under several keys within a type (date-like or list keys only).
    vault_pairs = Counter()
    for n in notes:
        vault_pairs.update(combinations(sorted(n.fm), 2))
    by_type: dict[str, list[_Note]] = defaultdict(list)
    for n in notes:
        if typed(n):
            by_type[typed(n)].append(n)
    for t, grp in sorted(by_type.items()):
        kinds: dict[str, Counter] = defaultdict(Counter)
        for n in grp:
            for k, v in n.fm.items():
                if k not in VOLATILE:
                    kinds[k][_value_kind(v)] += 1
        keys = [k for k, c in kinds.items() if sum(c.values()) >= 2 and c.most_common(1)[0][0] in ("date", "datetime", "list")]
        for a, b in combinations(sorted(keys), 2):
            ka, kb = kinds[a].most_common(1)[0][0], kinds[b].most_common(1)[0][0]
            if ka == kb and vault_pairs[(a, b)] == 0:
                flaws.append(Flaw(code="field.synonym", severity="info", path=grp[0].rel, vault=vault_name or None,
                                  remediation="human",
                                  evidence={"type": t, "keys": {a: sum(kinds[a].values()), b: sum(kinds[b].values())},
                                            "kind": ka},
                                  message=f"{t} notes keep a {ka} under `{a}` or `{b}`, never both; one key?"))

    # Profiles for existing types.
    type_profiles = {}
    for t, grp in sorted(by_type.items()):
        if len(grp) >= MIN_GROUP:
            prof = _profile(grp, core, profiles.get(t) or {})
            prof["count"] = len(grp)
            type_profiles[t] = prof
    for t, prof in type_profiles.items():
        for c in prof["computed"]:
            flaws.append(Flaw(code="type.computed_field", severity="info", path=by_type[t][0].rel,
                              vault=vault_name or None, remediation="human", evidence={"type": t, **c},
                              message=f"{t}: `{c['field']}` = `{c['template']}` in {c['matches']} of {c['of']} notes"
                                      + (f" ({c['of']} of {c['notes']} {t} notes have the field; not drafted, "
                                         "adopting it would add the field to all of them)"
                                         if c["notes_with_field"] < REQUIRED_SHARE * c["notes"] else "")
                                      + (" (a hand-written field: flagged, not drafted)" if c["hand_written"] else "")))
        d = prof["dated_lists"]
        current = (profiles.get(t) or {}).get("dated_lists") or (contract.dated_lists if contract else None) or "oldest_first"
        if d and d["order"] and d["order"] != current:
            flaws.append(Flaw(code="type.dated_lists", severity="info", path=by_type[t][0].rel,
                              vault=vault_name or None, remediation="human", evidence={"type": t, **d, "current": current},
                              message=f"{t} lists run {LI.ORDERS[d['order']]} ({d['lists']}) but the default is "
                                      f"{LI.ORDERS.get(current, current)}"))

    draft, overlaps = _draft_contract(contract, candidates, type_profiles, profiles)
    sim = okf_dry_run(vault_root, vault_name, draft) if dry_run else None
    sim_summary = None
    if sim and sim.get("ok"):
        moves_by = Counter((r["old_okf_type"], r["new_okf_type"]) for r in sim["reclassified"])
        sim_summary = {"notes_scanned": sim["notes_scanned"], "retyped": len(sim["reclassified"]),
                       "retyped_by": [{"from": a, "to": b, "notes": c} for (a, b), c in moves_by.most_common()],
                       "newly_flawed": len(sim["newly_flawed"]), "shadowed_rules": sim["shadowed_rules"]}
    elif sim:
        sim_summary = sim

    counts = Counter(f.code for f in flaws)
    return {
        "ok": True, "action": "types", "vault": vault_name, "notes_scanned": len(notes),
        "candidates": candidates, "type_profiles": type_profiles,
        "flaws": [f.as_dict() for f in flaws], "counts_by_code": dict(counts),
        "moves": moves, "rule_overlaps": overlaps,
        "draft_contract": draft, "dry_run": sim_summary,
        "thresholds": {"min_group": MIN_GROUP, "min_features": MIN_FEATURES, "required_share": REQUIRED_SHARE,
                       "computed_share": COMPUTED_SHARE, "dated_min_lists": DATED_MIN_LISTS,
                       "dated_agree": round(DATED_AGREE, 3)},
    }


def _draft_contract(contract, candidates, type_profiles, profiles) -> tuple[str, list[dict[str, Any]]]:
    """The live contract plus proposed rules and profiles, as YAML text (comments are not kept)."""
    base: dict[str, Any] = {}
    if contract is not None and contract.path and Path(contract.path).is_file():
        try:
            base = yaml.safe_load(Path(contract.path).read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            base = {}
    base.setdefault("okf_version", "0.1")
    rules = list(base.get("path_rules") or [])
    overlaps = []
    for cand in candidates:
        if not cand["glob"]:
            continue
        rule = {"match": cand["glob"], "okf_type": cand["placeholder_name"], "enforcement": "soft",
                "notes": "proposed by apo types; the type name is a placeholder"}
        if cand["profile"]["required_fields"]:
            rule["required_fields"] = cand["profile"]["required_fields"]
        hit = [i for i, r in enumerate(rules) if isinstance(r, dict)
               and any(path_glob_match(p, str(r.get("match", ""))) for p in cand["notes"])]
        overlaps += [{"proposed": cand["glob"], "existing": rules[i].get("match"),
                      "existing_type": rules[i].get("okf_type")} for i in hit]
        rules.insert(hit[0] if hit else len(rules), rule)
    if rules:
        base["path_rules"] = rules
    tp = dict(base.get("type_profiles") or {})
    named = [(c["placeholder_name"], c["profile"]) for c in candidates if c["glob"]]
    for t, prof in list(type_profiles.items()) + named:
        entry = dict(tp.get(t) or {})
        comp = dict(entry.get("computed") or {})
        for c in prof["computed"]:
            # A computed field is added to every note of the type on its next write, so only
            # one most notes already carry is drafted; the rest stay findings.
            if not c["hand_written"] and c["notes_with_field"] >= REQUIRED_SHARE * c["notes"]:
                comp.setdefault(c["field"], {"template": c["template"]})
        if comp:
            entry["computed"] = comp
        d = prof["dated_lists"]
        default = (base.get("dated_lists") or "oldest_first")
        if d and d["order"] and "dated_lists" not in entry and d["order"] != default:
            entry["dated_lists"] = d["order"]
        if entry:
            tp[t] = entry
    if tp:
        base["type_profiles"] = tp
    return yaml.safe_dump(base, sort_keys=False, allow_unicode=True), overlaps


def page_types_report(out: dict[str, Any], *, limit: int | None, offset: int, full: bool) -> dict[str, Any]:
    """Keep an MCP ``types`` reply small: page the flaws, and leave the draft contract
    and inferred profiles out unless ``full``. ``counts_by_code`` always covers every flaw."""
    if not out.get("ok"):
        return out
    flaws = out.get("flaws") or []
    start = max(0, int(offset or 0))
    end = len(flaws) if limit is None else start + max(0, int(limit))
    out["flaws"] = flaws[start:end]
    out["flaws_total"] = len(flaws)
    if start < end < len(flaws):
        out["next_offset"] = end
    if not full:
        for key in ("draft_contract", "type_profiles"):
            if out.get(key):
                out[key] = None
                out.setdefault("omitted", []).append(key)
        if out.get("omitted"):
            out["tip"] = "pass full=true for the draft contract and inferred type profiles"
    # Every report: this is how a finding becomes a registry change.
    route = ("to register or rename a type: apo_admin invoke okf_types (op=add_type | rename_type | "
             "add_rule, dry_run=true first; the host confirms)")
    out["tip"] = f"{out['tip']} | {route}" if out.get("tip") else route
    return out
