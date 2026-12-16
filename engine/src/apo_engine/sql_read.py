"""Read-only SQL over stable views of the index (bake-off prototype, ``feature/sql-bakeoff``).

``vault(action=query, sql=…)`` and ``vault(action=schema)``. Writes stay on the guarded
tools; nothing here can change a file or an index.

Safety, outermost first:

- Each vault's ``index-*.db`` is ATTACHed with ``mode=ro`` to a private in-memory
  connection under a random alias; ``sqlite_*master`` reads are denied, so a query
  cannot learn or name it.
- Stable TEMP views (``notes``, ``links``, ``chunks``, ``fts``, ``milestones``) are the
  only names a query may read. A SQLite authorizer allows ``SELECT``, reads of those
  views (and the base tables only when a view is the reader), and functions; it denies
  everything else (PRAGMA, ATTACH, writes, ``load_extension``, attached base tables by name).
- A row cap (``limit``) and a time cap (progress handler) bound every reply.
- Vault scope: callers pass ``vaults=[…]``; the vault-scope middleware already limits a
  scoped token's ``vaults`` for multi-vault actions, and only named vaults are attached.

The index can lag the disk: every reply carries ``index_lag`` per vault (files on disk
newer than, missing from, or deleted from the index). ``ref=`` git tips are not
attached. ``milestones`` is built from history sidecars on disk per query (not indexed).
"""
from __future__ import annotations

import os
import re
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Any

import yaml

from apo_engine import history_sidecar as hs
from apo_engine import vaults as vaults_mod

BASE_TABLES = frozenset({"files", "backlinks", "chunks"})
ROW_CAP = 200
MAX_ROW_CAP = 1000
TIME_CAP_MS = 2000
CELL_CAP = 2000  # chars per text cell; longer cells are cut and flagged

VIEWS: dict[str, dict[str, str]] = {
    "notes": {
        "path": "vault-relative path",
        "vault": "vault id",
        "okf_type": "frontmatter okf_type",
        "title": "frontmatter title, else file stem",
        "modified": "index mtime, ISO-8601 UTC",
        "bytes": "file size",
        "fm": "frontmatter as JSON text: json_extract(fm, '$.status')",
    },
    "links": {
        "source": "linking note path",
        "vault": "vault id of the source",
        "target": "resolved target path, else the raw link key",
        "kind": "wikilink | md | <link_fields kind> (e.g. located_at)",
        "status": "resolved | dangling | ambiguous | external | foreign",
        "target_vault": "vault id for cross-vault links",
        "heading": "#heading part of the link",
        "line": "source line",
        "text": "source line text",
    },
    "chunks": {
        "path": "note path",
        "vault": "vault id",
        "heading": "section heading",
        "chunk_hash": "anchor for read_note(chunk_hash=)",
        "ord": "chunk order in the note",
        "start_line": "first line",
        "text": "chunk text",
    },
    "fts": {
        "path": "note path",
        "vault": "vault id",
        "heading": "section heading",
        "chunk_hash": "anchor",
        "text": "chunk text",
        "q": "hidden: WHERE q = 'fts5 query' (e.g. 'harrow AND red')",
        "rank": "bm25 rank (lower = better)",
    },
    "milestones": {
        "path": "note path",
        "vault": "vault id",
        "id": "milestone id",
        "version": "per-note version",
        "date": "YYYY-MM-DD",
        "author": "writer surface or import",
        "source": "apo | git | confluence | catalog",
        "summary": "what changed",
    },
}

_TIP = (
    "Read-only SQLite over views notes, links, chunks, fts, milestones. "
    "Frontmatter: json_extract(fm,'$.field'); lists: json_each(fm,'$.tags'). "
    "Full text: SELECT … FROM fts WHERE q='term' ORDER BY rank. "
    "Semantic search stays search_notes; note bodies stay read_note."
)


def _q(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def _pick(requested: list[str] | None) -> tuple[dict[str, vaults_mod.VaultBinding], list[str]]:
    _, all_b = vaults_mod.load_bindings()
    if not all_b:
        b = vaults_mod.active() or vaults_mod.binding_from_legacy_env()
        all_b = {b.name: b}
    names = [v.strip() for v in (requested or []) if v and v.strip()]
    if not names:
        names = list(all_b)
    unknown = [n for n in names if n not in all_b]
    return {n: all_b[n].resolved() for n in names if n in all_b}, unknown


def _view_sql(names: list[str], cols: dict[str, set[str]], alias: str) -> dict[str, str]:
    def arm(i: int, name: str, body: str) -> str:
        return body.format(s=f"{alias}{i}", v=_q(name))

    def union(body: str, need: str | None = None) -> str:
        arms = [arm(i, n, body) for i, n in enumerate(names) if need is None or need in cols[n]]
        return " UNION ALL ".join(arms) if arms else "SELECT " + ",".join(["NULL"] * body.count(" AS ")) + " WHERE 0"

    notes = union(
        "SELECT path, {v} AS vault,"
        " CASE WHEN json_valid(frontmatter) THEN json_extract(frontmatter,'$.okf_type') END AS okf_type,"
        " coalesce(CASE WHEN json_valid(frontmatter) THEN json_extract(frontmatter,'$.title') END,"
        "   replace(substr(path, length(rtrim(path, replace(path,'/','')))+1), '.md','')) AS title,"
        " strftime('%Y-%m-%dT%H:%M:%SZ', mtime, 'unixepoch') AS modified, bytes AS bytes,"
        " CASE WHEN json_valid(frontmatter) THEN frontmatter ELSE '{{}}' END AS fm"
        " FROM {s}.files"
    )
    links = union(
        "SELECT source AS source, {v} AS vault, coalesce(target_path, target_key) AS target, kind AS kind,"
        " status AS status, target_vault AS target_vault, heading AS heading, line AS line, text AS text"
        " FROM {s}.backlinks",
        need="status",
    )
    chunks = union(
        "SELECT path AS path, {v} AS vault, heading AS heading, chunk_hash AS chunk_hash, ord AS ord,"
        " start_line AS start_line, text AS text FROM {s}.chunks"
    )
    return {"notes": notes, "links": links, "chunks": chunks}


def _fill_fts(db: sqlite3.Connection, names: list[str], term: str, alias: str) -> None:
    for i, n in enumerate(names):
        db.execute(
            f"INSERT INTO temp.fts SELECT c.path, ?, c.heading, c.chunk_hash, c.text, ?, r.rank"
            f" FROM (SELECT rowid AS rid, rank FROM {alias}{i}.chunks_fts WHERE chunks_fts MATCH ?"
            f" ORDER BY rank LIMIT 500) r JOIN {alias}{i}.chunks c ON c.id = r.rid",
            (n, term, term),
        )


def _fill_milestones(db: sqlite3.Connection, bindings: dict[str, vaults_mod.VaultBinding]) -> int:
    from apo_engine.index_db import _prune_dir_names, _load_ignore

    rows = 0
    for name, b in bindings.items():
        root = Path(b.root)
        with vaults_mod.bind(b):
            prune = _prune_dir_names(_load_ignore())
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in prune]
            for fn in filenames:
                if not fn.endswith(hs.SIDECAR_SUFFIX):
                    continue
                p = Path(dirpath) / fn
                rel = p.relative_to(root).as_posix()
                try:
                    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
                except (OSError, yaml.YAMLError):
                    continue
                for m in data.get("milestones") or []:
                    if not isinstance(m, dict):
                        continue
                    db.execute(
                        "INSERT INTO temp.milestones VALUES (?,?,?,?,?,?,?,?)",
                        (hs.note_for(rel), name, str(m.get("id") or ""), m.get("version"),
                         str(m.get("date") or ""), str(m.get("author") or ""),
                         str(m.get("source") or ""), str(m.get("summary") or "")),
                    )
                    rows += 1
    return rows


def index_lag(bindings: dict[str, vaults_mod.VaultBinding], db: sqlite3.Connection, alias: str) -> dict[str, Any]:
    """Per vault: files whose disk mtime is newer than the index, unindexed, or gone."""
    from apo_engine.index_db import _iter_notes, _load_ignore

    out: dict[str, Any] = {}
    for i, (name, b) in enumerate(bindings.items()):
        root = Path(b.root)
        with vaults_mod.bind(b):  # .indexignore is per vault root
            ignore = _load_ignore()
        indexed = {p: m for p, m in db.execute(f"SELECT path, mtime FROM {alias}{i}.files")}
        stale, missing, oldest = [], [], 0.0
        seen = set()
        now = time.time()
        for p in _iter_notes(root, ignore):
            rel = p.relative_to(root.resolve()).as_posix()
            seen.add(rel)
            try:
                mt = p.stat().st_mtime
            except OSError:
                continue
            im = indexed.get(rel)
            if im is None:
                missing.append(rel)
            elif mt > (im or 0) + 0.5:
                stale.append(rel)
            else:
                continue
            oldest = max(oldest, now - mt)
        gone = [p for p in indexed if p not in seen and not hs.is_sidecar(p)]
        lag = {"stale": len(stale), "unindexed": len(missing), "deleted": len(gone)}
        if stale or missing or gone:
            lag["examples"] = (stale + missing + gone)[:5]
            lag["oldest_pending_s"] = round(oldest, 1)
        out[name] = lag
    return out


class _Guard:
    """SQLite authorizer: SELECT over the public views only."""

    def __init__(self, temp_names: set[str], aliases: set[str]):
        self.temp = temp_names
        self.aliases = aliases
        self.denied: str | None = None

    def __call__(self, action, a1, a2, dbname, source):  # noqa: ANN001
        if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_RECURSIVE):
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_FUNCTION:
            if (a2 or "").lower() in {"load_extension", "readfile", "writefile", "fts3_tokenizer"}:
                self.denied = f"function {a2}"
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ:
            if dbname is None:  # CTE or subquery alias, never a stored table
                return sqlite3.SQLITE_OK
            if a1 in self.temp and dbname == "temp":
                return sqlite3.SQLITE_OK
            if source in self.temp:  # base table read on behalf of a public view
                return sqlite3.SQLITE_OK
            # SQLite does not always name the view when it flattens a one-arm view, so
            # base tables are allowed by (secret schema alias, allowlisted table). The
            # alias is random per connection and sqlite_*master reads are denied, so a
            # query cannot name it.
            if dbname in self.aliases and a1 in BASE_TABLES:
                return sqlite3.SQLITE_OK
            if a1 in ("json_each", "json_tree"):
                return sqlite3.SQLITE_OK
            self.denied = f"read {dbname}.{a1}"
            return sqlite3.SQLITE_DENY
        self.denied = {
            sqlite3.SQLITE_PRAGMA: "PRAGMA",
            sqlite3.SQLITE_ATTACH: "ATTACH",
            sqlite3.SQLITE_DETACH: "DETACH",
        }.get(action, f"action {action}")
        return sqlite3.SQLITE_DENY


def _open(bindings: dict[str, vaults_mod.VaultBinding]) -> tuple[sqlite3.Connection, dict[str, set[str]], str]:
    db = sqlite3.connect(":memory:", uri=True, check_same_thread=False)
    alias = "a" + secrets.token_hex(8) + "_"
    cols: dict[str, set[str]] = {}
    for i, (name, b) in enumerate(bindings.items()):
        idx = Path(b.index)
        if not idx.is_file():
            raise FileNotFoundError(f"vault {name}: no index at {idx}; run the watcher first")
        db.execute(f"ATTACH DATABASE ? AS {alias}{i}", (f"file:{idx}?mode=ro",))
        cols[name] = {r[1] for r in db.execute(f"PRAGMA {alias}{i}.table_info(backlinks)")}
    return db, cols, alias


def _setup_views(db: sqlite3.Connection, names: list[str], cols: dict[str, set[str]], alias: str) -> set[str]:
    for v, body in _view_sql(names, cols, alias).items():
        db.execute(f"CREATE TEMP VIEW {v} AS {body}")
    db.execute("CREATE TEMP TABLE fts (path, vault, heading, chunk_hash, text, q, rank)")
    db.execute("CREATE TEMP TABLE milestones (path, vault, id, version, date, author, source, summary)")
    return {"notes", "links", "chunks", "fts", "milestones"}


_FTS_Q = re.compile(r"\bq\s*=\s*'((?:[^']|'')*)'", re.I)


def query(
    sql: str,
    *,
    vaults: list[str] | None = None,
    limit: int | None = ROW_CAP,
    timeout_ms: int | None = TIME_CAP_MS,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    text = (sql or "").strip().rstrip(";").strip()
    if not text:
        return {"ok": False, "error": "bad_request", "message": "sql is required", "tip": _TIP}
    if ";" in text:
        return {"ok": False, "error": "bad_request", "message": "one statement only"}
    if not re.match(r"(?is)^\s*(select|with)\b", text):
        return {"ok": False, "error": "read_only", "message": "only SELECT / WITH … SELECT; writes use the note tools"}
    cap = max(1, min(int(limit or ROW_CAP), MAX_ROW_CAP))
    bindings, unknown = _pick(vaults)
    if unknown:
        return {"ok": False, "error": "unknown_vault", "message": f"unknown vault(s): {', '.join(unknown)}"}
    try:
        db, cols, alias = _open(bindings)
    except FileNotFoundError as e:
        return {"ok": False, "error": "no_index", "message": str(e)}
    try:
        names = list(bindings)
        temp = _setup_views(db, names, cols, alias)
        low = text.lower()
        notes_extra: dict[str, Any] = {}
        if re.search(r"\bfts\b", low):
            terms = [t.replace("''", "'") for t in _FTS_Q.findall(text)]
            if not terms:
                return {"ok": False, "error": "bad_request",
                        "message": "fts needs WHERE q = '<fts5 query>' (a string literal)", "tip": _TIP}
            for term in terms:
                try:
                    _fill_fts(db, names, term, alias)
                except sqlite3.OperationalError as e:
                    return {"ok": False, "error": "bad_fts", "message": str(e)}
        if re.search(r"\bmilestones\b", low):
            notes_extra["milestones_source"] = "history sidecars read from disk at query time"
            _fill_milestones(db, bindings)
        lag = index_lag(bindings, db, alias)

        guard = _Guard(temp, {f"{alias}{i}" for i in range(len(names))})
        db.set_authorizer(guard)
        deadline = time.perf_counter() + (int(timeout_ms or TIME_CAP_MS) / 1000.0)
        db.set_progress_handler(lambda: 1 if time.perf_counter() > deadline else 0, 2000)
        try:
            cur = db.execute(text)
            rows = cur.fetchmany(cap + 1)
        except sqlite3.DatabaseError as e:
            msg = str(e)
            if "interrupted" in msg:
                return {"ok": False, "error": "timeout", "message": f"query exceeded {timeout_ms} ms"}
            if guard.denied or "not authorized" in msg:
                return {"ok": False, "error": "not_allowed",
                        "message": f"{guard.denied or msg}: only SELECT over {', '.join(sorted(temp))}"}
            return {"ok": False, "error": "sql_error", "message": msg, "tip": _TIP}
        columns = [d[0] for d in cur.description or []]
        truncated = len(rows) > cap
        rows = rows[:cap]
        cut = False
        out_rows = []
        for r in rows:
            row = []
            for v in r:
                if isinstance(v, str) and len(v) > CELL_CAP:
                    v, cut = v[:CELL_CAP] + "…", True
                row.append(v)
            out_rows.append(row)
        reply: dict[str, Any] = {
            "ok": True,
            "columns": columns,
            "rows": out_rows,
            "row_count": len(out_rows),
            "vaults": names,
            "index_lag": lag,
            "ms": round((time.perf_counter() - t0) * 1000, 1),
        }
        if truncated:
            reply["truncated"] = f"row cap {cap}; add LIMIT/OFFSET or narrow WHERE"
        if cut:
            reply["cells_cut"] = f"text cells over {CELL_CAP} chars were cut; read_note for full text"
        if any(v.get("stale") or v.get("unindexed") or v.get("deleted") for v in lag.values()):
            reply["warning"] = "index lags the disk for some files; read_note reads the disk"
        reply.update(notes_extra)
        return reply
    finally:
        db.close()


def schema(*, vaults: list[str] | None = None) -> dict[str, Any]:
    bindings, unknown = _pick(vaults)
    if unknown:
        return {"ok": False, "error": "unknown_vault", "message": f"unknown vault(s): {', '.join(unknown)}"}
    return {
        "ok": True,
        "views": VIEWS,
        "vaults": list(bindings),
        "tip": _TIP,
        "limits": {"row_cap": ROW_CAP, "max_row_cap": MAX_ROW_CAP, "time_cap_ms": TIME_CAP_MS, "cell_cap": CELL_CAP},
        "not_in_sql": ["ref= git tips", "vector/rerank search (search_notes)", "note bodies beyond chunks (read_note)"],
    }
