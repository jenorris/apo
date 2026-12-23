"""1.0 write front door: ``edit_note`` and ``edit_table`` over universal syntaxes.

- Concurrency: one opaque ``etag`` per note (read_note returns it; every write returns
  the new one). Writes to an existing note need ``if_match=<etag>`` (HTTP If-Match).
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
  authorizer (nothing else is reachable); the result is written back with the
  existing guarded ``replace_table`` op.

Both translate to the shipped engine ops, so history, contracts, indexing and the
stale-write guard behave exactly as before.
"""
from __future__ import annotations

import re
import sqlite3
from typing import Any

from apo_engine import ops as apo_ops
from apo_engine.table_markdown import find_tables

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_SLIM_DROP = ("frontmatter_hash", "body_hash", "content_hash", "tip", "qualified_path", "enforcement",
              "stamped", "bytes", "start_line", "end_line", "results", "applied", "modified")


def etag(modified: Any) -> str | None:
    return None if modified is None else repr(float(modified))


def _parse_etag(value: str | None) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ValueError("if_match must be the etag from read_note or the last write") from None


def slim(d: dict[str, Any], *, keep_results: bool = False, keep_tip: bool = False) -> dict[str, Any]:
    """Engine reply → 1.0 wire: ``modified`` becomes ``etag``; hashes and write tips go.

    ``keep_tip`` is for reads: their tip says how to get what the reply does not show."""
    if not isinstance(d, dict):
        return d
    out = dict(d)
    if "modified" in out:
        out["etag"] = etag(out["modified"])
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


def _precondition(if_match: str | None) -> tuple[float | None, dict | None]:
    try:
        em = _parse_etag(if_match)
    except ValueError as e:
        return None, {"ok": False, "error": "bad_etag", "message": str(e)}
    if em is None:
        return None, {"ok": False, "error": "precondition_required",
                      "message": "pass if_match=<etag> from read_note (or the last write) to edit an existing note"}
    return em, None


def _merge_ops(patch: dict[str, Any], prefix: str = "") -> list[dict[str, Any]]:
    ops: list[dict[str, Any]] = []
    for k, v in patch.items():
        field = f"{prefix}{k}"
        if v is None:
            ops.append({"op": "delete_field", "field": field})
        elif isinstance(v, dict) and v:
            ops.extend(_merge_ops(v, prefix=field + "."))
        else:
            ops.append({"op": "set_field", "field": field, "value": v})
    return ops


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
    ops, bad = _build_ops(path, frontmatter_patch, edits, heading)
    if bad:
        return bad
    if edits:
        bad = _check_unique(path, vault, [e["old"] for e in edits if "old" in e and not e.get("all")], heading)
        if bad:
            return bad
    reply: dict[str, Any] = {"ok": True, "path": path}
    if ops:
        reply = apo_ops.patch_note(path, ops, expected_modified=em, vault=vault)
        if not reply.get("ok"):
            return slim(reply)
        em = reply.get("modified", em)
    if _is_list_append(append, heading):
        pos = {"start": "first", "end": "last"}.get(position or "", "auto")
        r = apo_ops.patch_note(path, [{"op": "add_item", "heading": heading, "item": append.strip("\n"),
                                       "position": pos}], expected_modified=em, vault=vault)
        if not r.get("ok"):
            r = slim(r)
            if ops:
                r["note"] = "frontmatter_patch/edits were applied; append was not"
                r["etag"] = etag(em)
            return r
        reply = r
    elif append:
        r = apo_ops.append_note(path, append, heading=heading, position=position or "end",
                                expected_modified=em, vault=vault)
        if not r.get("ok"):
            r = slim(r)
            if ops:
                r["note"] = "frontmatter_patch/edits were applied; append was not"
                r["etag"] = etag(em)
            return r
        reply = r
    return attach_title_warning(slim(reply), path, vault, old_title)


def _build_ops(
    path: str, frontmatter_patch: dict[str, Any] | None, edits: list[dict[str, Any]] | None, heading: str | None,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """edit_note's frontmatter_patch + edits as patch ops, or a bad_request reply."""
    ops = _merge_ops(frontmatter_patch or {})
    for i, e in enumerate(edits or []):
        if isinstance(e, dict) and isinstance(e.get("after"), str) and e.get("after") and "old" not in e:
            ops.append({"op": "insert_after", "after": e["after"], "text": str(e.get("new", ""))})
            continue
        if not isinstance(e, dict) or not isinstance(e.get("old"), str) or not e.get("old"):
            return [], {"ok": False, "path": path, "error": "bad_request",
                        "message": f"edits[{i}] needs non-empty old and new"}
        op = {"op": "replace_text", "find": e["old"], "replace": str(e.get("new", "")),
              "count": "all" if e.get("all") else 1}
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
    expected_modified: float | None = None,
    vault: str = "",
) -> dict[str, Any]:
    """MCP ``write_note``: the engine write, slimmed, with the title-change warning on an overwrite."""
    old_title = current_title(path, vault) if expected_modified is not None else None
    r = apo_ops.write_note(path, content, frontmatter=frontmatter, expected_modified=expected_modified, vault=vault)
    return attach_title_warning(slim(r), path, vault, old_title)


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


class _TableGuard:
    def __init__(self) -> None:
        self.denied: str | None = None

    def __call__(self, action, a1, a2, dbname, source):  # noqa: ANN001
        if action in (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE, sqlite3.SQLITE_READ):
            if a1 == "t" and dbname in ("main", None):
                return sqlite3.SQLITE_OK
            if action == sqlite3.SQLITE_READ and dbname is None:
                return sqlite3.SQLITE_OK
        if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE):
            if action == sqlite3.SQLITE_FUNCTION and (a2 or "").lower() in {"load_extension", "readfile", "writefile"}:
                self.denied = f"function {a2}"
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        self.denied = f"action {action} on {a1}"
        return sqlite3.SQLITE_DENY


def _qi(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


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
    db = sqlite3.connect(":memory:")
    try:
        db.execute(f"CREATE TABLE t ({', '.join(_qi(h) for h in hdrs)})")
        db.executemany(f"INSERT INTO t VALUES ({','.join('?' * len(hdrs))})",
                       [(list(row) + [""] * len(hdrs))[: len(hdrs)] for row in tbl.rows])
        guard = _TableGuard()
        db.set_authorizer(guard)
        try:
            cur = db.execute(stmt)
        except sqlite3.DatabaseError as e:
            return {"ok": False, "path": path, "error": "not_allowed" if guard.denied else "bad_sql",
                    "message": guard.denied or str(e), "columns": hdrs}
        changed = cur.rowcount
        db.set_authorizer(None)
        rows = db.execute(f"SELECT {', '.join(_qi(h) for h in hdrs)} FROM t ORDER BY rowid").fetchall()
    finally:
        db.close()
    if changed == 0:
        return {"ok": True, "path": path, "rows_changed": 0, "etag": if_match, "columns": hdrs}
    records = [{h: ("" if v is None else _cell(v)) for h, v in zip(hdrs, row)} for row in rows]
    op: dict[str, Any] = {"op": "replace_table", "rows": records, "merge": "replace"}
    if heading:
        op["heading"] = heading
    out = apo_ops.patch_note(path, [op], expected_modified=em, vault=vault)
    out = slim(out)
    if out.get("ok"):
        out["rows_changed"] = changed
    return out


def _cell(v: Any) -> str:
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)
