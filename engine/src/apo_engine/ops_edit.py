"""1.0 write front door: ``edit_note`` and ``edit_table`` over universal syntaxes.

- Concurrency: one opaque ``etag`` per note (read_note returns it; every write returns
  the new one). Writes to an existing note need ``if_match=<etag>`` (HTTP If-Match).
  An etag from a read that showed only part of the note is marked (``-partial``). Edits,
  moves and deletes take it and return a marked one; ``write_note`` refuses to replace a
  note with it, since that would drop text the caller never saw.
- Frontmatter: JSON Merge Patch (RFC 7386) — keys set values, ``null`` deletes, nested
  objects merge, lists are replaced whole. JSON types are kept (6 stays an integer).
- Body: str_replace pairs ``[{old, new, all?}]``; ``old`` must match exactly once (``all``:
  every occurrence). With ``heading``, edits are scoped to that section. ``{after, new}``
  inserts ``new`` after the one line containing ``after`` (after a list item: the next item).
- ``append``: text added at the end (``position="start"``: the start) of the note, or of the
  section named by ``heading``. A single list item or table row appended under a heading
  joins that section's list or table in its order (dated lists stay sorted).
- Tables: one SQL ``UPDATE`` / ``INSERT`` / ``DELETE`` on the note's GFM table, named ``t``,
  columns = header cells. It runs on an in-memory copy of that one table under an
  authorizer and time/size caps (``table_sql``; nothing else is reachable); the result
  is written back with the existing guarded ``replace_table`` op.

Both translate to the shipped engine ops, so history, contracts, indexing and the
stale-write guard behave exactly as before.
"""
from __future__ import annotations

import re
from typing import Any

from apo_engine import ops as apo_ops
from apo_engine import reply_keys as rk
from apo_engine import table_sql
from apo_engine.table_markdown import find_tables

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_SLIM_DROP = ("frontmatter_hash", "body_hash", "content_hash", "tip", "qualified_path", "enforcement",
              "stamped", "bytes", "start_line", "end_line", "results", "applied", "modified")


_PARTIAL = "-partial"


def etag(modified: Any, partial: bool = False) -> str | None:
    """The wire etag; ``partial`` marks one whose holder has not seen the whole note."""
    return None if modified is None else repr(float(modified)) + (_PARTIAL if partial else "")


def is_partial(if_match: Any) -> bool:
    return isinstance(if_match, str) and if_match.strip().endswith(_PARTIAL)


def _parse_etag(value: str | None) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value.strip().removesuffix(_PARTIAL) if isinstance(value, str) else value)
    except (TypeError, ValueError):
        raise ValueError("if_match must be the etag from read_note or the last write") from None


def slim(
    d: dict[str, Any], *, keep_results: bool = False, keep_tip: bool = False, partial: bool = False,
) -> dict[str, Any]:
    """Engine reply → 1.0 wire: ``modified`` becomes ``etag``; hashes and write tips go.

    ``keep_tip`` is for reads: their tip says how to get what the reply does not show.
    ``partial``: the caller has not shown it saw the whole note, so mark the etag."""
    if not isinstance(d, dict):
        return d
    out = dict(d)
    partial = bool(out.pop(rk.PARTIAL_READ, False)) or partial
    if "modified" in out:
        out["etag"] = etag(out["modified"], partial)
    res = out.get("results")
    if isinstance(res, list) and out.get("ok", True) and not out.get("detail"):
        details = [str(r.get("detail")) for r in res if isinstance(r, dict) and r.get("detail")]
        if details:
            out["detail"] = "; ".join(details)
    for k in _SLIM_DROP:
        if k == "results" and (keep_results or not out.get("ok", True)):
            continue
        if k == "tip" and keep_tip:
            continue
        out.pop(k, None)
    return out


def slim_edit(d: dict[str, Any], partial: bool) -> dict[str, Any]:
    """:func:`slim` for a tool that changes, moves or deletes a note without replacing its text.

    A ``stale_write`` names the file's current version; the caller has not read that one,
    so it comes back as a marked etag: good for a retry, not for a whole-note write."""
    out = slim(d, partial=partial)
    if isinstance(out, dict) and out.get("error") == "stale_write" and out.get("actual_modified") is not None:
        out["actual_modified"] = etag(out["actual_modified"], True)
    return out


def _precondition(if_match: str | None) -> tuple[float | None, dict | None]:
    try:
        em = _parse_etag(if_match)
    except ValueError as e:
        return None, {"ok": False, "error": "bad_etag", "message": str(e)}
    if em is None:
        return None, {"ok": False, "error": "precondition_required",
                      "message": "pass if_match=<etag> from read_note (or the last write) to edit an existing note"}
    return em, None


def _merge_ops(patch: dict[str, Any], current: dict[str, Any] | None, prefix: str = "") -> list[dict[str, Any]]:
    """JSON Merge Patch (RFC 7386) as patch ops against the note's ``current`` frontmatter.

    ``null`` for a key the note lacks does nothing; an object merges into an existing
    mapping (``{}`` leaves it alone) and otherwise becomes the value. ``current`` None:
    the frontmatter could not be read, so every key gets its op and the patch reports why.
    Names inside an object are always plain keys; a top-level name may be a field path.
    """
    from apo_engine import fm_path

    ops: list[dict[str, Any]] = []
    for k, v in patch.items():
        field = f"{prefix}{fm_path.quote_key(k)}" if prefix else _field_for(k, current)
        found, old = (True, None) if current is None else fm_path.lookup(current, field)
        if v is None:
            if found:
                ops.append({"op": "delete_field", "field": field})
        elif isinstance(v, dict) and (isinstance(old, dict) or (current is None and v)):
            ops.extend(_merge_ops(v, current, prefix=field + "."))
        else:
            ops.append({"op": "set_field", "field": field, "value": _without_nulls(v)})
    return ops


def _field_for(name: str, current: dict[str, Any] | None) -> str:
    """The field path for a top-level ``frontmatter_patch`` name.

    A key the note has wins, whatever it is called (``b.c``, ``due-date``, ``2024``). Any
    other name may be a path (``meta.owner``, ``todos[id=x].status``), else it is a new key.
    """
    from apo_engine import fm_path

    if current and fm_path.actual_key(current, name) in current:
        return fm_path.quote_key(name)
    try:
        is_path = isinstance(fm_path.split_path(name)[0], fm_path.MapKey)
    except fm_path.FmPathError:
        is_path = not name.strip() or any(c in name for c in '."[')  # a broken path: let its op report it
    return name if is_path else fm_path.quote_key(name)


def _without_nulls(v: Any) -> Any:
    """A merge patch object as a new value: its ``null`` members name nothing to delete."""
    return {k: _without_nulls(x) for k, x in v.items() if x is not None} if isinstance(v, dict) else v


def _frontmatter_of(rel: str, text: str) -> dict[str, Any] | None:
    """The mapping field ops will act on ({} when the note has none), or None when it does not parse."""
    from apo_engine.frontmatter_repair import apply_invalid_yaml_fix
    from apo_engine.markdown_patch import PatchError, _load_frontmatter_mapping, normalize_lines
    from apo_engine.note_format import is_json_catalog, is_yaml_note, parse_json_object, parse_yaml_document

    if is_yaml_note(rel):
        return parse_yaml_document(text)
    if is_json_catalog(rel):
        return parse_json_object(text)
    try:
        loaded = _load_frontmatter_mapping(normalize_lines(apply_invalid_yaml_fix(text)))
    except PatchError:
        return None
    return loaded[0] if loaded is not None else {}


def _read_frontmatter(path: str, vault: str) -> dict[str, Any] | None:
    """:func:`_frontmatter_of` the note on disk now; None when it cannot be read."""
    from apo_engine.ops_common import OpsError, _resolve_binding_and_rel, _safe_resolve

    try:
        b, rel = _resolve_binding_and_rel(path, vault)
        return _frontmatter_of(rel, _safe_resolve(b.resolved().root, rel).read_text(encoding="utf-8"))
    except (OpsError, ValueError, OSError):
        return None


def _nothing_to_change(path: str, vault: str, em: float | None) -> dict[str, Any]:
    """The reply when the note already matches the patch: checked like a write, nothing written."""
    from apo_engine import ops_guard
    from apo_engine.ops_common import OpsError, _resolve_binding_and_rel, _safe_resolve

    try:
        b, rel = _resolve_binding_and_rel(path, vault, write=True)
        full = _safe_resolve(b.resolved().root, rel)
        stale = ops_guard._check_mtime(full, em, rel)
        return stale or {"ok": True, "path": rel, "noop": True, "modified": full.stat().st_mtime, "vault": b.name,
                         "detail": "no change: the note already matches frontmatter_patch"}
    except OpsError as e:
        return {"ok": False, "path": path, "error": e.code, "message": e.message}
    except (ValueError, OSError) as e:
        return {"ok": False, "path": path, "error": "io_error", "message": str(e)}


def edit_note(
    path: str,
    *,
    if_match: str | None = None,
    frontmatter_patch: dict[str, Any] | None = None,
    edits: list[dict[str, Any]] | None = None,
    append: str | None = None,
    heading: str | None = None,
    position: str | None = None,
    vault: str = "",
) -> dict[str, Any]:
    em, bad = _precondition(if_match)
    partial = is_partial(if_match)
    if position not in (None, "start", "end"):
        return {"ok": False, "path": path, "error": "bad_request", "message": "position must be start or end"}
    if bad:
        return {"path": path, **bad}
    if not (frontmatter_patch or edits or append):
        return {"ok": False, "path": path, "error": "bad_request",
                "message": "nothing to do: pass frontmatter_patch, edits or append"}
    if frontmatter_patch is not None and not isinstance(frontmatter_patch, dict):
        return {"ok": False, "path": path, "error": "bad_request", "message": "frontmatter_patch must be an object"}
    old_title = current_title(path, vault) if "title" in (frontmatter_patch or {}) else None
    edit_ops, bad = _edit_ops(path, edits, heading)
    if bad:
        return bad
    ops = _merge_ops(frontmatter_patch, _read_frontmatter(path, vault)) if frontmatter_patch else []
    ops += edit_ops
    if not ops and not append:
        return slim_edit(_nothing_to_change(path, vault, em), partial)
    if edits:
        bad = _check_unique(path, vault, [e["old"] for e in edits if "old" in e and not e.get("all")], heading)
        if bad:
            return bad
    reply: dict[str, Any] = {"ok": True, "path": path}
    if ops:
        reply = apo_ops.patch_note(path, ops, expected_modified=em, vault=vault)
        if not reply.get("ok"):
            return slim_edit(reply, partial)
        em = reply.get("modified", em)
    if _is_list_append(append, heading):
        pos = {"start": "first", "end": "last"}.get(position or "", "auto")
        r = apo_ops.patch_note(path, [{"op": "add_item", "heading": heading, "item": append.strip("\n"),
                                       "position": pos}], expected_modified=em, vault=vault)
        if not r.get("ok"):
            r = slim_edit(r, partial)
            if ops:
                r["note"] = "frontmatter_patch/edits were applied; append was not"
                r["etag"] = etag(em, partial)
            return r
        reply = r
    elif append:
        r = apo_ops.append_note(path, append, heading=heading, position=position or "end",
                                expected_modified=em, vault=vault)
        if not r.get("ok"):
            r = slim_edit(r, partial)
            if ops:
                r["note"] = "frontmatter_patch/edits were applied; append was not"
                r["etag"] = etag(em, partial)
            return r
        reply = r
    return attach_title_warning(slim_edit(reply, partial), path, vault, old_title)


def _edit_problem(e: Any) -> str | None:
    """What is wrong with one ``edits`` entry, or None. A guess here would delete or garble text."""
    if not isinstance(e, dict):
        return "must be an object: {old, new, all?} or {after, new}"
    anchor = "after" if "after" in e and "old" not in e else "old"
    if not isinstance(e.get(anchor), str) or not e[anchor]:
        return "needs non-empty old and new"
    extra = sorted(str(k) for k in set(e) - {anchor, "new", *(("all",) if anchor == "old" else ())})
    if extra:
        return f"has unknown key(s) {', '.join(extra)}: use {{old, new, all?}} or {{after, new}}"
    if not isinstance(e.get("new"), str):
        return 'needs new as a string ("" deletes the old text)' if anchor == "old" else "needs new as a string"
    if not isinstance(e.get("all", False), bool):
        return "all must be true or false"
    return None


def _edit_ops(
    path: str, edits: list[dict[str, Any]] | None, heading: str | None,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """edit_note's edits as patch ops scoped to ``heading``, or a bad_request reply."""
    if edits is not None and not isinstance(edits, list):
        return [], {"ok": False, "path": path, "error": "bad_request", "message": "edits must be a list"}
    ops: list[dict[str, Any]] = []
    for i, e in enumerate(edits or []):
        if problem := _edit_problem(e):
            return [], {"ok": False, "path": path, "error": "bad_request", "message": f"edits[{i}] {problem}"}
        if "after" in e:
            op = {"op": "insert_after", "after": e["after"], "text": e["new"]}
            if heading:
                op["heading"] = heading
        else:
            op = {"op": "replace_text", "find": e["old"], "replace": e["new"], "count": "all" if e.get("all") else 1}
            if heading:
                op["scope"] = {"heading": heading}
        ops.append(op)
    return ops, None


def _is_list_append(append: str | None, heading: str | None) -> bool:
    """A single list item or table row under a heading joins that list (add_item), not a raw append."""
    return bool(append and heading and _LIST_ITEM_RE.match(append.strip("\n")) and "\n" not in append.strip("\n"))


_LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]\s|\d+[.)]\s|\|)")


def _check_unique(path: str, vault: str, olds: list[str], heading: str | None = None) -> dict[str, Any] | None:
    if not olds:
        return None
    if heading:
        r = apo_ops.read_note(path, vault=vault, heading=heading, force=True)
    else:
        r = apo_ops.read_note(path, vault=vault, force=True)  # body only, like replace_text
    if not r.get("ok"):
        return slim(r)
    text = r.get("content") or ""
    if heading and _HEADING_RE.match(text.split("\n", 1)[0]):
        text = text.partition("\n")[2]  # edits change the section's body, never its heading line
    for i, old in enumerate(olds):
        n = text.count(old)
        if n != 1:
            return {"ok": False, "path": path, "error": "edit_not_unique" if n else "edit_not_found",
                    "message": f"edits[{i}].old matches {n} times{' in ' + repr(heading) if heading else ''}; "
                               "it must match exactly once (add surrounding text, or all=true)"}
    return None


# ---------------------------------------------------------------- title change (P2.3)

def write_note(
    path: str,
    content: str | None,
    *,
    frontmatter: dict | None = None,
    if_match: str | None = None,
    vault: str = "",
) -> dict[str, Any]:
    """MCP ``write_note``: the engine write, slimmed, with the title-change warning on an overwrite."""
    try:
        expected_modified = _parse_etag(if_match)
    except ValueError as e:
        return {"ok": False, "path": path, "error": "bad_etag", "message": str(e)}
    if is_partial(if_match) and _note_exists(path, vault):
        return {"ok": False, "path": path, "error": "partial_read",
                "message": "if_match is from a read that showed only part of this note, so replacing it whole "
                           "could drop text you have not seen: to change part of it, use edit_note; to replace "
                           "it, call read_note(path, force=true) with no other options and pass that etag"}
    old_title = current_title(path, vault) if expected_modified is not None else None
    r = apo_ops.write_note(path, content, frontmatter=frontmatter, expected_modified=expected_modified, vault=vault)
    return attach_title_warning(slim(r), path, vault, old_title)


def _note_exists(path: str, vault: str) -> bool:
    from apo_engine.ops_common import OpsError, _resolve_binding_and_rel, _safe_resolve

    try:
        b, rel = _resolve_binding_and_rel(path, vault)
        return _safe_resolve(b.resolved().root, rel).exists()
    except (OpsError, ValueError, OSError):
        return False  # the engine write reports what is wrong with the path


def current_title(path: str, vault: str = "") -> str | None:
    """The note's frontmatter ``title`` as on disk now, or None (no note, no title)."""
    from apo_engine import link_rewrite
    from apo_engine.ops_common import OpsError, _resolve_binding_and_rel, _safe_resolve

    try:
        b, rel = _resolve_binding_and_rel(path, vault)
        text = _safe_resolve(b.resolved().root, rel).read_text(encoding="utf-8")
    except (OpsError, ValueError, OSError, UnicodeDecodeError):
        return None
    fm, _ = link_rewrite._parse(rel, text)
    t = fm.get("title") if isinstance(fm, dict) else None
    return t.strip() if isinstance(t, str) and t.strip() else None


def attach_title_warning(out: dict[str, Any], path: str, vault: str, old_title: str | None) -> dict[str, Any]:
    """After a successful write that changed ``title``: warn about links that reached the
    note by the old title and now dangle (same resolution as the link index). Best effort."""
    if not old_title or not isinstance(out, dict) or not out.get("ok"):
        return out
    new_title = current_title(path, vault)
    if (new_title or "").lower() == old_title.lower():
        return out
    try:
        from apo_engine import title_links, vaults
        from apo_engine.ops_common import _resolve_binding_and_rel
        from apo_engine.ops_move import _index_reader

        b, rel = _resolve_binding_and_rel(path, vault)
        with vaults.bind(b):
            n = title_links.title_dangling(b.resolved().root, rel, old_title, reader=_index_reader(b))
    except Exception:  # noqa: BLE001 - a warning never fails the write
        return out
    if not n:
        return out
    msg = (f"title changed from {old_title!r}: {n} link(s) in this vault reached this note by the old "
           "title and no longer resolve")
    out = dict(out)
    out["warning"] = f"{out['warning']} | {msg}" if out.get("warning") else msg
    out["tip"] = (f"to keep them: set the title back, move_note the file to its new name (links follow), "
                  f"then retitle; or rewrite the [[{old_title}]] links to the new title or the note's path")
    return out


# ---------------------------------------------------------------- tables

def _table_heading(lines: list[str], start: int) -> str | None:
    for i in range(start - 1, -1, -1):
        m = _HEADING_RE.match(lines[i])
        if m:
            return m.group(2)
    return None


def edit_table(
    path: str,
    sql: str,
    *,
    if_match: str | None = None,
    heading: str | None = None,
    vault: str = "",
) -> dict[str, Any]:
    em, bad = _precondition(if_match)
    if bad:
        return {"path": path, **bad}
    stmt = (sql or "").strip().rstrip(";").strip()
    if not re.match(r"(?is)^(update|insert|delete|replace)\b", stmt) or ";" in stmt:
        return {"ok": False, "path": path, "error": "bad_sql",
                "message": "one UPDATE / INSERT / DELETE statement on table t"}
    r = apo_ops.read_note(path, vault=vault, raw=True, force=True)
    if not r.get("ok"):
        return slim(r)
    lines = (r.get("content") or "").splitlines()
    tables = find_tables(lines)
    if heading:
        tables = [t for t in tables if (_table_heading(lines, t.start_line) or "").strip().lower() == heading.strip().lower()]
    if not tables:
        return {"ok": False, "path": path, "error": "no_table",
                "message": "no GFM table" + (f" under heading {heading!r}" if heading else "")}
    if len(tables) > 1:
        heads = [_table_heading(lines, t.start_line) for t in tables]
        return {"ok": False, "path": path, "error": "ambiguous_table",
                "message": "note has several tables; pass heading=", "headings": heads}
    tbl = tables[0]
    hdrs = [h.strip() for h in tbl.headers]
    try:
        changed, rows = table_sql.run(stmt, hdrs, tbl.rows)
    except table_sql.TableSqlError as e:
        return {"ok": False, "path": path, "error": e.code, "message": e.message, "columns": hdrs}
    if changed == 0:
        return {"ok": True, "path": path, "rows_changed": 0, "etag": if_match, "columns": hdrs}
    records = [{h: ("" if v is None else _cell(v)) for h, v in zip(hdrs, row)} for row in rows]
    op: dict[str, Any] = {"op": "replace_table", "rows": records, "merge": "replace"}
    if heading:
        op["heading"] = heading
    out = apo_ops.patch_note(path, [op], expected_modified=em, vault=vault)
    out = slim_edit(out, is_partial(if_match))
    if out.get("ok"):
        out["rows_changed"] = changed
    return out


def _cell(v: Any) -> str:
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)
