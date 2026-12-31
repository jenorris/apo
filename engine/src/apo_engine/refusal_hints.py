"""Recovery hints for refusals: say what to do next, not only what went wrong.

Each helper returns keys to merge into an ``{ok: false, …}`` reply. Hints are
best-effort: a lookup that fails returns the plain tip, never an error.
"""

from __future__ import annotations

import difflib
import re
import sqlite3
from pathlib import Path, PurePosixPath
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
    """:func:`missing_notes` for one path."""
    return missing_notes([rel], vault)[rel]


def missing_notes(rels: list[str], vault: str) -> dict[str, dict[str, Any]]:
    """Per path: ``suggestions`` (indexed or existing paths) and a ``tip`` for notes that do not exist.

    Looks for the same path in another vault the client can see, then for notes whose
    title or file stem equals the requested stem. Another vault's note is given as
    ``vault:path``. Each index is read at most once however many paths are asked for, and
    the disk is not walked. Never call this under a note lock.
    """
    found: dict[str, list[str]] = {rel: [] for rel in rels}
    try:
        _, bindings = vaults.load_bindings()
        names = sorted(_in_scope(list(bindings)), key=lambda n: (n != vault, n))  # this vault first
        for name in names:
            if name == vault:
                continue
            try:
                root = bindings[name].resolved().root
                for rel in found:
                    if (root / rel).is_file():
                        found[rel].append(f"{name}:{rel}")
            except Exception:
                continue
        wanted: dict[str, list[str]] = {}  # stem -> the paths still without a suggestion
        for rel, hits in found.items():
            if not hits and (stem := PurePosixPath(rel).stem.lower()):
                wanted.setdefault(stem, []).append(rel)
        for name in names:
            if not wanted:
                break
            try:
                matches = _index_matches(bindings[name].resolved().index, set(wanted))
            except Exception:
                continue  # no index yet, or not readable now
            for stem, paths in matches.items():
                for rel in wanted[stem]:
                    # The index can still list the note that is gone: never suggest it back.
                    found[rel].extend(p if name == vault else f"{name}:{p}" for p in paths
                                      if (name, p) != (vault, rel))
            wanted = {s: r for s, r in wanted.items() if len(found[r[0]]) < MAX_SUGGESTIONS}
    except Exception:
        pass
    return {rel: _missing_reply(rel, hits[:MAX_SUGGESTIONS]) for rel, hits in found.items()}


def _index_matches(index: Any, stems: set[str]) -> dict[str, list[str]]:
    """Paths in one index whose title or file stem is (case-insensitively) one of ``stems``."""
    out: dict[str, list[str]] = {}
    db = sqlite3.connect(f"{Path(index).resolve().as_uri()}?mode=ro", uri=True, timeout=1.0)
    try:
        for path, title in db.execute(
                "SELECT path, CASE WHEN json_valid(frontmatter) THEN json_extract(frontmatter, '$.title') END"
                " FROM files ORDER BY path"):
            keys = {str(title or "").lower()}
            if path.lower().endswith(".md"):
                keys.add(PurePosixPath(path).stem.lower())
            for key in keys & stems:
                out.setdefault(key, []).append(path)
    finally:
        db.close()
    return out


def _missing_reply(rel: str, found: list[str]) -> dict[str, Any]:
    if not found:
        return {"tip": "find the path with query: SELECT vault, path FROM notes WHERE title LIKE "
                       f"{_q('%' + PurePosixPath(rel).stem + '%')}; another vault's note is read as vault:path"}
    # Each suggestion becomes a path.did_you_mean hint (D25); the tip only explains vault:path.
    out: dict[str, Any] = {"suggestions": found}
    if any(":" in s for s in found):
        out["tip"] = "another vault's note is read as vault:path"
    return out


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
