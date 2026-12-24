"""History sidecars: ``<stem>.history.yaml`` beside a living note.

Contract: docs/contracts/history-sidecar.md. This module holds the path rules,
the shape check (S0c) and the pure stamp logic (S1a): load, dump, milestone
ids, same-author same-day coalescing, and the op-derived summary builders.
Nothing here touches disk; the write path calls it (S1b).
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

import yaml

SIDECAR_SUFFIX = ".history.yaml"
HISTORY_VERSION = "0.2"
# Readers accept every format a 1.x engine wrote. "0.2" (D8/S4c) only adds the
# optional milestone keys ``cause`` and ``as_of``; the first stamp rewrites the header.
READ_VERSIONS = ("0.1", "0.2")
# ``apo`` = engine stamp; the rest are imported history (same enum as the format reference).
SOURCES = frozenset({"apo", "git", "confluence", "catalog"})


def is_sidecar(rel: str) -> bool:
    # Case-insensitive: on a case-insensitive filesystem (macOS APFS default)
    # ``a.HISTORY.yaml`` *is* ``a.history.yaml``, and the gate must not depend on
    # the caller's spelling.
    return (rel or "").replace("\\", "/").casefold().endswith(SIDECAR_SUFFIX)


def has_sidecar(note_rel: str) -> bool:
    """Only Markdown notes have sidecars (``x.yaml`` and ``x.md`` would map to the same file)."""
    return note_rel.lower().endswith(".md") and not is_sidecar(note_rel)


def sidecar_for(note_rel: str) -> str:
    """``a/b.md`` -> ``a/b.history.yaml``."""
    rel = note_rel.replace("\\", "/")
    stem = rel.rsplit(".", 1)[0] if "." in rel.rsplit("/", 1)[-1] else rel
    return stem + SIDECAR_SUFFIX


def note_for(sidecar_rel: str) -> str:
    """``a/b.history.yaml`` -> ``a/b.md`` (sidecars sit beside Markdown notes)."""
    rel = sidecar_rel.replace("\\", "/")
    return rel[: -len(SIDECAR_SUFFIX)] + ".md"


def check_sidecar(text: str, *, rel: str, vault_root: Path | None) -> list[tuple[str, str]]:
    """Shape errors as (code, message). Empty list = valid.

    Codes: ``history.sidecar_invalid`` (parse, shape, ids, source, version, document)
    and ``history.sidecar_orphan`` (no sibling note).
    """
    errs: list[tuple[str, str]] = []
    bad = "history.sidecar_invalid"
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        return [(bad, f"sidecar does not parse as YAML: {str(e).splitlines()[0]}")]
    if not isinstance(data, dict):
        return [(bad, "sidecar must be a mapping with history_version, document and milestones")]

    if str(data.get("history_version") or "") not in READ_VERSIONS:
        want = " or ".join(repr(v) for v in READ_VERSIONS)
        errs.append((bad, f"history_version must be {want}, got {data.get('history_version')!r}"))
    want_doc = note_for(rel)
    doc = str(data.get("document") or "").replace("\\", "/").lstrip("/")
    if doc != want_doc:
        errs.append((bad, f"document {doc or '(missing)'!r} does not match the sibling note {want_doc!r}"))
    if vault_root is not None and not (vault_root / want_doc).is_file():
        errs.append(("history.sidecar_orphan", f"no sibling note {want_doc!r}; move or delete the sidecar with its note"))

    ms = data.get("milestones")
    if not isinstance(ms, list):
        errs.append((bad, "milestones must be a list (oldest first)"))
        return errs
    seen: set[str] = set()
    last_version = 0
    for i, m in enumerate(ms):
        where = f"milestones[{i}]"
        if not isinstance(m, dict):
            errs.append((bad, f"{where} must be a mapping"))
            continue
        mid = str(m.get("id") or "").strip()
        if not mid:
            errs.append((bad, f"{where} has no id"))
        elif mid in seen:
            errs.append((bad, f"{where} id {mid!r} is a duplicate"))
        seen.add(mid)
        src = m.get("source")
        if src not in SOURCES:
            errs.append((bad, f"{where} source {src!r} not in {'|'.join(sorted(SOURCES))}"))
        v = m.get("version")
        if not isinstance(v, int) or isinstance(v, bool) or v <= last_version:
            errs.append((bad, f"{where} version {v!r} must be an integer above {last_version}"))
        else:
            last_version = v
        for key in ("cause", "as_of", "summary_more"):
            if key in m and m[key] is not None and not (isinstance(m[key], str) and m[key].strip()):
                errs.append((bad, f"{where} {key} must be a non-empty string when set"))
    return errs


# --- stamp logic (S1a) --------------------------------------------------------- #

SUMMARY_MAX = 200
VALUE_MAX = 40
ARROW = "\u2192"
_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_CHAIN_RE = re.compile(r"^(?P<field>[^:;]+): (?P<old>.*?) " + ARROW + r" (?P<new>.*)$")
_MORE_RE = re.compile(r" \(\+(\d+) more\)$")


class SidecarError(ValueError):
    """A sidecar that cannot be stamped (does not parse, or is not the contract shape)."""


def new_ulid(now_ms: int | None = None, rand: bytes | None = None) -> str:
    """26-char Crockford ULID: 48-bit ms time + 80 random bits (sorts by time)."""
    ms = int(time.time() * 1000) if now_ms is None else now_ms
    r = os.urandom(10) if rand is None else rand
    n = (ms << 80) | int.from_bytes(r, "big")
    return "".join(_CROCKFORD[(n >> (5 * i)) & 31] for i in range(25, -1, -1))


def new_id() -> str:
    return f"apo-{new_ulid()}"


def empty(document: str) -> dict[str, Any]:
    return {"history_version": HISTORY_VERSION, "document": document, "milestones": []}


_Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)  # libyaml when built with it: ~10x faster


_FAST_KEY_RE = re.compile(r"^(  - |    )?([a-z_]+): (.*)$")
_YAML_UNSAFE_RE = re.compile("[\x7f-\x9f\u2028\u2029\ufffe\uffff\ud800-\udfff]")
_INT_RE = re.compile(r"-?(?:0|[1-9][0-9]*)")
# Plain words YAML 1.1 reads as booleans or null when they are mapping keys.
_YAML_WORD_KEYS = frozenset({"y", "n", "yes", "no", "on", "off", "true", "false", "null"})


def _fast_value(raw: str) -> Any:
    if raw.startswith('"'):
        if _YAML_UNSAFE_RE.search(raw):
            raise ValueError(raw)  # YAML reads these differently: let it decide
        return json.loads(raw)  # dump() writes every string as a JSON string
    if raw == "null":
        return None
    if raw in ("true", "false"):
        return raw == "true"
    if _INT_RE.fullmatch(raw):
        return int(raw)
    raise ValueError(raw)


def _fast_load(text: str) -> dict[str, Any] | None:
    """Parse the exact form ``dump`` writes; None for anything else (then YAML parses it).

    YAML node construction is pure Python and took ~5 ms per stamp on a 100-milestone
    sidecar (B3a). This reads ``dump``'s line-per-key form ~10x faster.
    """
    data: dict[str, Any] = {}
    ms: list[dict[str, Any]] | None = None
    try:
        for line in text.split("\n"):
            if not line:
                continue
            if line == "milestones:" and ms is None and "milestones" not in data:
                ms = []
                data["milestones"] = ms
                continue
            m = _FAST_KEY_RE.match(line)
            if not m:
                return None
            lead, key, raw = m.groups()
            if key in _YAML_WORD_KEYS:
                return None
            if raw == "[]" and lead is None and key == "milestones":
                data["milestones"] = []
                continue
            val = _fast_value(raw)
            if lead is None:
                if ms is not None:
                    return None
                data[key] = val
            elif ms is None:
                return None
            elif lead == "  - ":
                ms.append({key: val})
            elif not ms or key in ms[-1]:
                return None
            else:
                ms[-1][key] = val
    except ValueError:
        return None
    if not data or (ms is not None and not ms):
        return None  # empty text or a bare "milestones:" is YAML null, not empty history
    return data


def load(text: str, *, document: str) -> dict[str, Any]:
    """Parse a sidecar for stamping. Raises SidecarError rather than guessing."""
    data = _fast_load(text)
    if data is None:
        try:
            data = yaml.load(text, Loader=_Loader)  # noqa: S506 - a SafeLoader variant
        except yaml.YAMLError as e:
            raise SidecarError(f"sidecar does not parse: {str(e).splitlines()[0]}") from e
    if not isinstance(data, dict) or not isinstance(data.get("milestones", []), list):
        raise SidecarError("sidecar is not a mapping with a milestones list")
    ms = [m for m in data.get("milestones") or []]
    if not all(isinstance(m, dict) for m in ms):
        raise SidecarError("a milestone is not a mapping")
    return {
        "history_version": str(data.get("history_version") or HISTORY_VERSION),
        "document": document,
        "milestones": ms,
    }


_KEY_ORDER = ("id", "source", "version", "date", "author", "reviewer", "summary", "summary_more", "git_anchor",
              "cause", "as_of")


def _scalar(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, datetime):
        v = v.isoformat()
    # A JSON string is a YAML double-quoted scalar, except for characters YAML folds or
    # rejects raw (NEL, line/paragraph separators, DEL, C1 controls, non-characters,
    # surrogates): escape those so YAML and _fast_load read the same value.
    return _YAML_UNSAFE_RE.sub(lambda m: f"\\u{ord(m.group()):04x}", json.dumps(str(v), ensure_ascii=False))


def dump(doc: dict[str, Any]) -> str:
    """Stable text form: fixed key order, every string double-quoted, one milestone per block."""
    lines = [
        f"history_version: {_scalar(doc.get('history_version') or HISTORY_VERSION)}",
        f"document: {_scalar(doc['document'])}",
    ]
    ms = doc.get("milestones") or []
    if not ms:
        lines.append("milestones: []")
        return "\n".join(lines) + "\n"
    lines.append("milestones:")
    for m in ms:
        keys = [k for k in _KEY_ORDER if k in m] + [k for k in m if k not in _KEY_ORDER]
        for i, k in enumerate(keys):
            lines.append(f"{'  - ' if i == 0 else '    '}{k}: {_scalar(m[k])}")
    return "\n".join(lines) + "\n"


def _parse_date(raw: Any) -> datetime | None:
    if isinstance(raw, datetime):
        return raw
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None


def split_parts(text: str) -> list[str]:
    return [p for p in (text or "").split("; ") if p]


def _split_summary(summary: str) -> tuple[list[str], int]:
    more = 0
    m = _MORE_RE.search(summary or "")
    if m:
        more = int(m.group(1))
        summary = summary[: m.start()]
    return split_parts(summary), more


def merge_summary(existing: str, parts: Iterable[str]) -> str:
    """The ``summary`` of :func:`merge_parts` when ``existing`` has no ``summary_more``."""
    return merge_parts(existing, "", parts)[0]


def merge_parts(existing: str, existing_more: str, parts: Iterable[str]) -> tuple[str, str]:
    """``(summary, summary_more)`` after adding ``parts`` to a milestone.

    Join with ``; ``, drop duplicates, fold field chains (``f: A → B`` + ``f: B → C`` = ``f: A → C``;
    a chain back to its start is dropped), cap the summary at SUMMARY_MAX with ``(+N more)``.
    ``summary_more`` holds the parts the cap left out, so no change is lost and a later
    same-day merge folds on all of them. N counts those plus any an older engine dropped.
    """
    out, more = _split_summary(existing)
    kept = split_parts(existing_more)
    out, more = out + kept, max(0, more - len(kept))
    for part in parts:
        part = part.strip()
        if not part or part in out:
            continue
        new = _CHAIN_RE.match(part)
        if new:
            hit = next((i for i, p in enumerate(out)
                        if (m := _CHAIN_RE.match(p)) and m.group("field") == new.group("field")), None)
            if hit is not None:
                old = _CHAIN_RE.match(out[hit]).group("old")
                if old == new.group("new"):
                    out.pop(hit)
                else:
                    out[hit] = f"{new.group('field')}: {old} {ARROW} {new.group('new')}"
                continue
        out.append(part)
    text, cut = "", []
    for i, p in enumerate(out):
        cand = p if not text else f"{text}; {p}"
        rest = len(out) - i - 1 + more
        if len(cand) + (len(f" (+{rest} more)") if rest else 0) > SUMMARY_MAX and text:
            cut = out[i:]
            more += len(cut)
            break
        text = cand
    return (f"{text} (+{more} more)" if more else text), "; ".join(cut)


def _set_summary(m: dict[str, Any], parts: list[str]) -> None:
    m["summary"], more = merge_parts(str(m.get("summary") or ""), str(m.get("summary_more") or ""), parts)
    m.pop("summary_more", None)
    if more:
        m["summary_more"] = more


def stamp(
    doc: dict[str, Any],
    *,
    author: str,
    parts: list[str],
    now: datetime | None = None,
    new_id_fn=new_id,
    cause: str | None = None,
    every: bool = False,
) -> tuple[dict[str, Any], str]:
    """Add the change to ``doc``. Returns (doc, "coalesced" | "appended" | "noop").

    Coalesce into the newest milestone when it is ``source: apo``, has the same
    author and the same ``cause`` (both absent counts as the same) and falls on
    the same local date as ``now``: merge the summary, move ``date`` to now, keep
    ``id`` and ``version``. Otherwise, or when ``every`` (the change touches a
    ``history_every`` field), append a milestone with ``version`` one above the
    highest so far. A merge that folds every part away (a value set back to where
    the day started) leaves the summary empty; the milestone stays, since the note
    still changed that day. A stamp moves the header to ``HISTORY_VERSION``.
    """
    parts = [p for p in (x.strip() for x in parts) if p]
    if not parts:
        return doc, "noop"
    cause = (cause or "").strip() or None
    doc["history_version"] = HISTORY_VERSION
    now = (now or datetime.now().astimezone()).replace(microsecond=0)
    ms: list[dict[str, Any]] = doc.setdefault("milestones", [])
    last = ms[-1] if ms else None
    if (not every and last is not None and last.get("source") == "apo"
            and str(last.get("author") or "") == author and ((last.get("cause") or None) == cause)):
        d = _parse_date(last.get("date"))
        if d is not None and d.astimezone(now.tzinfo).date() == now.date():
            _set_summary(last, parts)
            last["date"] = now.isoformat()
            return doc, "coalesced"
    top = max((m.get("version") for m in ms if isinstance(m.get("version"), int)), default=0)
    m: dict[str, Any] = {
        "id": new_id_fn(),
        "source": "apo",
        "version": top + 1,
        "date": now.isoformat(),
        "author": author,
        "reviewer": "",
        "summary": "",
        "git_anchor": None,
    }
    _set_summary(m, parts)
    if cause:
        m["cause"] = cause
    ms.append(m)
    return doc, "appended"


def merge_into(
    dst_doc: dict[str, Any],
    src_doc: dict[str, Any] | None,
    *,
    document: str,
    src: str,
    author: str,
    now: datetime | None = None,
    new_id_fn=new_id,
) -> dict[str, Any]:
    """History for ``document`` after ``move_note(src, document, overwrite=true)``.

    The destination's milestones come first, unchanged; the source's follow,
    renumbered to continue above the destination's highest ``version`` (an id
    already present gets a fresh one). A last ``source: apo`` milestone records
    the merge. ``src_doc`` None: the source had no history; the merge is still recorded.
    """
    now = (now or datetime.now().astimezone()).replace(microsecond=0)
    ms = [dict(m) for m in dst_doc.get("milestones") or []]
    seen = {str(m.get("id") or "") for m in ms}
    top = max((m.get("version") for m in ms
               if isinstance(m.get("version"), int) and not isinstance(m.get("version"), bool)), default=0)
    first = top + 1
    for m in (src_doc or {}).get("milestones") or []:
        m = dict(m)
        top += 1
        m["version"] = top
        if not str(m.get("id") or "").strip() or str(m["id"]) in seen:
            m["id"] = new_id_fn()
        seen.add(str(m["id"]))
        ms.append(m)
    carried = f"versions {first}-{top} came from {src}" if top >= first else f"{src} had no history"
    ms.append({
        "id": new_id_fn(),
        "source": "apo",
        "version": top + 1,
        "date": now.isoformat(),
        "author": author,
        "reviewer": "",
        "summary": merge_summary("", [f"replaced by {src} via move_note overwrite ({carried})"]),
        "git_anchor": None,
    })
    return {"history_version": str(dst_doc.get("history_version") or HISTORY_VERSION),
            "document": document, "milestones": ms}


# --- summary builders ------------------------------------------------------------- #

def _short(v: Any) -> str:
    if v is None or v == "":
        return "(none)"
    text = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)
    text = " ".join(str(text).split())
    return text if len(text) <= VALUE_MAX else text[: VALUE_MAX - 1] + "\u2026"


def field_change(name: str, old: Any, new: Any) -> str:
    """``owner: A → B``; lists as ``tags: +x −y``."""
    if isinstance(old, list) or isinstance(new, list):
        o = [json.dumps(x, sort_keys=True, default=str) for x in (old if isinstance(old, list) else [])]
        n = [json.dumps(x, sort_keys=True, default=str) for x in (new if isinstance(new, list) else [])]
        added = [json.loads(x) for x in n if x not in o]
        removed = [json.loads(x) for x in o if x not in n]
        bits = [f"+{_short(x)}" for x in added] + [f"\u2212{_short(x)}" for x in removed]
        return f"{name}: {' '.join(bits) if bits else 'reordered'}"
    return f"{name}: {_short(old)} {ARROW} {_short(new)}"


def diff_frontmatter(
    before: dict[str, Any],
    after: dict[str, Any],
    *,
    fields: list[str] | None = None,
    ignore: Iterable[str] = (),
) -> list[str]:
    """Summary parts for claim-bearing frontmatter changes.

    ``fields`` = the profile's ``history_fields`` (None = every key); ``ignore`` =
    engine-managed keys (``timestamp``, computed fields, ``source`` provenance).
    """
    skip = set(ignore)
    keys = list(fields) if fields is not None else list(dict.fromkeys([*before, *after]))
    return [field_change(k, before.get(k), after.get(k))
            for k in keys if k not in skip and before.get(k) != after.get(k)]


def section_rewritten(heading: str) -> str:
    return f'section "{heading}" rewritten'


def text_changed(heading: str) -> str:
    return f'text changed in "{heading}"' if heading else "text changed"


def added_to(heading: str) -> str:
    return f'added to "{heading}"' if heading else "added at the end"


def added_after(anchor: str, heading: str) -> str:
    where = f' in "{heading}"' if heading else ""
    return f'added after "{_short(anchor)}"{where}'


def table_change(table: str, row: str | None, kind: str) -> str:
    """kind: updated | added | removed | replaced."""
    if kind == "replaced" or not row:
        return f'table "{table}" {kind}'
    return f'table "{table}": row "{_short(row)}" {kind}'


def rewritten(sections: list[str]) -> str:
    return f"rewritten; sections changed: {', '.join(sections)}" if sections else "rewritten"
