"""Recovery hints for refusals: say what to do next, not only what went wrong.

Each helper returns keys to merge into an ``{ok: false, …}`` reply. Hints are
best-effort: a lookup that fails returns the plain tip, never an error.
"""

from __future__ import annotations

import difflib
import re
from pathlib import PurePosixPath
from typing import Any

from apo_engine import vaults

MAX_SUGGESTIONS = 5


def _in_scope(names: list[str]) -> list[str]:
    """Vaults this client may see: all of them unless a scoped token limits it."""
    try:
        from apo_engine.vault_scope import _scope

        scope = _scope()
    except Exception:  # no MCP request context (CLI, tests) or fastmcp missing
        scope = None
    return [n for n in names if scope is None or n in scope.vaults]


def _q(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def missing_note(rel: str, vault: str) -> dict[str, Any]:
    """``suggestions`` (paths that exist) and a ``tip`` for a note path that does not.

    Looks for the same path in another vault the client can see, then for notes whose
    title or file stem equals the requested stem. Another vault's note is given as
    ``vault:path``.
    """
    stem = PurePosixPath(rel).stem
    tip = ("find the path with query: SELECT vault, path FROM notes WHERE title LIKE "
           f"{_q('%' + stem + '%')}; another vault's note is read as vault:path")
    try:
        _, bindings = vaults.load_bindings()
        names = _in_scope(sorted(bindings))
        found: list[str] = []
        for name in names:
            if name == vault:
                continue
            try:
                if (bindings[name].resolved().root / rel).is_file():
                    found.append(f"{name}:{rel}")
            except Exception:
                continue
        if not found and stem and names:
            from apo_engine import sql_read

            low = stem.lower()
            for batch in sql_read.index_batches(sorted(names, key=lambda n: n != vault)):  # this vault first
                out = sql_read.query(
                    "SELECT vault, path FROM notes WHERE lower(title) = " + _q(low)
                    + " OR substr(lower(path), -" + str(len(low) + 4) + ") = " + _q("/" + low + ".md")
                    + " OR lower(path) = " + _q(low + ".md") + " ORDER BY vault = " + _q(vault) + " DESC, path",
                    vaults=batch, limit=MAX_SUGGESTIONS)
                for v, p in (out.get("rows") or []) if out.get("ok") else []:
                    found.append(p if v == vault else f"{v}:{p}")
                if len(found) >= MAX_SUGGESTIONS:
                    break
    except Exception:
        found = []
    if found:
        # Each suggestion becomes a path.did_you_mean hint (D25); the tip only explains vault:path.
        out: dict[str, Any] = {"suggestions": found[:MAX_SUGGESTIONS]}
        if any(":" in s for s in out["suggestions"]):
            out["tip"] = "another vault's note is read as vault:path"
        return out
    return {"tip": tip}


# Columns models reach for that the views spell differently.
_COLUMN_ALIASES = {
    "name": "notes.title is the note name (links: source_name, target_name)",
    "content": "note text is chunks.text, or full text: SELECT path FROM fts WHERE q='term' ORDER BY rank",
    "text": "note text is chunks.text, or full text: SELECT path FROM fts WHERE q='term' ORDER BY rank",
    "body": "note text is chunks.text, or full text: SELECT path FROM fts WHERE q='term' ORDER BY rank",
    "rowid": "views have no rowid; ORDER BY path, modified or date",
}
_NO_COLUMN = re.compile(r"no such column: (?:[\w]+\.)?(\w+)", re.I)
_NEAR = re.compile(r'near "(\w+)": syntax error', re.I)
_RESERVED = {"from", "to", "order", "group", "where", "select", "index", "key", "table", "limit", "default"}


def sql_error(msg: str, views: dict[str, dict[str, str]], fm_keys: list[str]) -> str | None:
    """A one-line hint for a sqlite error from ``query``, or None."""
    if m := _NO_COLUMN.search(msg):
        col = m.group(1).lower()
        has = sorted(v for v, cols in views.items() if col in cols)
        parts = []
        if has:
            parts.append(f"{col} is a column of {', '.join(has)}")
        if col in _COLUMN_ALIASES:
            parts.append(_COLUMN_ALIASES[col])
        if col == "title":
            parts.append("props rows have path, vault, key, value: JOIN notes USING (path) for title")
        if not parts:
            pool = sorted({c for cols in views.values() for c in cols if not c.startswith("<")} | set(fm_keys))
            close = difflib.get_close_matches(col, pool, n=3, cutoff=0.6)
            if close:
                parts.append(f"did you mean {', '.join(close)}?")
        parts.append('quote reserved-word columns: "from", "to"')
        return "; ".join(parts)
    if m := _NEAR.search(msg):
        word = m.group(1).lower()
        if word in _RESERVED:
            return f'{word} is an SQL keyword: as a column write "{word}" (double quotes)'
        return 'quote reserved-word columns: "from", "to"; or use props(key, value)'
    if "syntax error" in msg:
        return 'quote reserved-word columns: "from", "to"; or use props(key, value)'
    return None


def no_ref(rel: str) -> dict[str, Any]:
    """Tip for ``read_note(ref=)`` that found no such git ref (or no git)."""
    return {"tip": "past values of a note's fields are in query: SELECT date, field, old_value, new_value "
                   f"FROM milestones WHERE path={_q(rel)} ORDER BY date"}
