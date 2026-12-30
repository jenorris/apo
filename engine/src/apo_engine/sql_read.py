"""Read-only SQL over stable views of the index (bake-off prototype, ``feature/sql-bakeoff``).

``vault(action=query, sql=…)`` and ``vault(action=schema)``. Writes stay on the guarded
tools; nothing here can change a file or an index.

Safety, outermost first:

- Each vault's ``index-*.db`` is ATTACHed with ``mode=ro`` to a private in-memory
  connection under a random alias; ``sqlite_*master`` reads are denied, so a query
  cannot learn or name it.
- Stable TEMP views (``notes``, ``links``, ``chunks``, ``fts``, ``milestones``, ``types``, ``link_fields``, ``within``, ``edges``) are the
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

import json
import os
import re
import secrets
import sqlite3
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any

import yaml

from apo_engine import note_history

_ARROW = "\u2192"  # milestone summaries: ``field: old → new``
from apo_engine import refusal_hints
from apo_engine import vaults as vaults_mod

BASE_TABLES = frozenset({"files", "backlinks", "chunks"})
ROW_CAP = 200
MAX_ROW_CAP = 1000
TIME_CAP_MS = 2000
CELL_CAP = 2000  # chars per text cell; longer cells are cut and flagged
FM_CAP = 600  # the fm column is whole-frontmatter JSON: a tighter cap than other text cells

VIEWS: dict[str, dict[str, str]] = {
    "notes": {
        "path": "vault-relative path",
        "vault": "vault id",
        "okf_type": "frontmatter okf_type",
        "title": "frontmatter title, else file stem",
        "modified": "index mtime, ISO-8601 UTC",
        "bytes": "file size",
        "fm": "frontmatter as JSON text (cut at 600 chars): json_extract(fm, '$.status')",
        "<key>": "every frontmatter key is also a column (status, level, faction, …): [[wikilinks]] unwrapped, case-insensitive; lists stay JSON text",
    },
    "props": {
        "path": "note path",
        "vault": "vault id",
        "key": "frontmatter key",
        "value": "scalar value or one list item; [[wikilinks]] unwrapped; case-insensitive",
    },
    "links": {
        "source": "linking note path",
        "vault": "vault id of the source",
        "target": "resolved target path, else the raw link key",
        "target_name": "target note name (file stem, case-insensitive): WHERE target_name='Harrow'",
        "source_name": "source note name (file stem)",
        "kind": "wikilink | md | <link_fields kind> (e.g. located_at)",
        "status": "resolved | dangling | ambiguous | external | foreign",
        "target_vault": "vault id for cross-vault links",
        "heading": "#heading part of the link",
        "line": "source line",
        "text": "source line text",
    },
    "chunks": {
        "path": "note path",
        "title": "note name (file stem)",
        "vault": "vault id",
        "heading": "section heading",
        "chunk_hash": "anchor for read_note(chunk_hash=)",
        "ord": "chunk order in the note",
        "start_line": "first line",
        "text": "chunk text",
    },
    "fts": {
        "path": "note path",
        "title": "note name (file stem)",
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
        "title": "note name (file stem)",
        "field": "changed frontmatter field, one row per change (e.g. status)",
        "old_value": "value before ([[links]] unwrapped)",
        "new_value": "value after ([[links]] unwrapped); list fields: the item added",
        "change": "set | added | removed (list items: removed puts the item in old_value)",
        "cause": "record note path that caused the change (milestone cause), or NULL",
    },
    "types": {
        "vault": "vault id",
        "okf_type": "type name from the OKF contract or used by a note",
        "registered": "1 when the vault's OKF contract defines it, else 0",
        "class": "living | record | NULL (history is kept for living notes)",
        "history_fields": "JSON list of tracked fields, or NULL",
        "notes": "number of notes with this okf_type",
    },
    "link_fields": {
        "vault": "vault id",
        "key": "frontmatter key whose [[links]] are graph edges",
        "kind": "links.kind those edges carry (e.g. location -> located_at)",
    },
    "within": {
        "vault": "vault id",
        "path": "contained note path",
        "name": "contained note name (file stem)",
        "ancestor": "containing note path, at any depth",
        "ancestor_name": "containing note name: WHERE ancestor_name='Harrow' lists everything inside, nested",
        "depth": "1 = direct",
    },
    "edges": {
        "vault": "vault id",
        "path": "edge note path (a note with route_from and route_to links, e.g. a route; a contract's edge_kinds can name other pairs)",
        "name": "edge note name",
        "from_name": "start note name",
        "to_name": "end note name",
    },
    "fields_at": {
        "path": "note path",
        "vault": "vault id",
        "field": "frontmatter field (case-insensitive)",
        "value": "scalar value, or one list item, the field held on as_of ([[links]] unwrapped)",
        "as_of": "hidden: WHERE as_of = 'YYYY-MM-DD' (a literal; up to 4 dates). Rebuilt from milestones; see docs/mcp-1.0.md",
    },
}

CONTAINMENT_KINDS = ("part_of", "located_at", "located_in", "contained_in", "inside")

EXAMPLES = (
    "SELECT title FROM notes WHERE okf_type='character' AND status='dead'; "
    "SELECT n.title FROM notes n JOIN props p USING(vault,path) WHERE p.key='tags' AND p.value='spy'; "
    "SELECT source_name, kind FROM links WHERE target_name='Harrow'; "
    "WITH RECURSIVE inside(name) AS (SELECT 'Harrow' UNION SELECT l.source_name FROM links l JOIN inside i "
    "ON l.target_name=i.name AND l.kind='part_of') SELECT * FROM inside; "
    "SELECT title, old_value FROM milestones WHERE field='status' AND new_value='dead' (history: who changed, what it was before); "
    "SELECT path FROM fts WHERE q='debt' ORDER BY rank"
)

_TIP = (
    "Read-only SQLite over views notes, links, props, chunks, fts, milestones, types, link_fields, within, edges. "
    "Frontmatter keys are notes columns (status, level, …); list items are props rows. "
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


MAX_VAULTS = 10  # databases one SQLite connection can attach (SQLITE_MAX_ATTACHED's default)


def _has_index(b: vaults_mod.VaultBinding) -> bool:
    """True when the vault's index file exists and holds an index (not just an empty database)."""
    idx = Path(b.index)
    if not idx.is_file():
        return False
    try:
        db = sqlite3.connect(f"file:{idx}?mode=ro", uri=True)
        try:
            return db.execute("SELECT 1 FROM sqlite_master WHERE name='files'").fetchone() is not None
        finally:
            db.close()
    except sqlite3.DatabaseError:
        return False


def _split_indexed(
    bindings: dict[str, vaults_mod.VaultBinding],
) -> tuple[dict[str, vaults_mod.VaultBinding], list[str]]:
    """``(vaults that have an index, names of those that do not)``."""
    have = {n: b for n, b in bindings.items() if _has_index(b)}
    return have, [n for n in bindings if n not in have]


def index_batches(names: list[str] | None = None) -> list[list[str]]:
    """The indexed vaults among ``names`` (default all), in groups one query can attach."""
    have = list(_split_indexed(_pick(names)[0])[0])
    return [have[i:i + MAX_VAULTS] for i in range(0, len(have), MAX_VAULTS)]


def _names_every_vault(requested: list[str] | None) -> bool:
    """True when the caller did not choose vaults: none given, or every one this client may
    read (the scope middleware fills that list in for a scoped token)."""
    names = {v.strip() for v in (requested or []) if v and v.strip()}
    return not names or names >= set(refusal_hints._in_scope(list(vaults_mod.load_bindings()[1])))


_STEM = "replace(substr({c}, length(rtrim({c}, replace({c},'/','')))+1), '.md','')"
_UNWRAP = ("CASE WHEN {x} LIKE '[[%]]' THEN substr(replace(substr({x},3,length({x})-4),'|',char(0)),1,"
           "coalesce(nullif(instr(replace(substr({x},3,length({x})-4),'|',char(0)),char(0)),0)-1,length({x}))) ELSE {x} END")
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,40}$")
_FIXED = {"path", "vault", "okf_type", "title", "modified", "bytes", "fm"}


def _fm_keys(db: sqlite3.Connection, n: int, alias: str, cap: int = 60) -> list[str]:
    return _rank_keys(_fm_counts(db, n, alias), cap)


def _fm_counts(db: sqlite3.Connection, n: int, alias: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for i in range(n):
        for k, c in db.execute(
            f"SELECT j.key, count(*) FROM {alias}{i}.files f, json_each(f.frontmatter) j"
            " WHERE json_valid(f.frontmatter) AND json_type(f.frontmatter)='object' GROUP BY j.key"
        ):
            counts[k] = counts.get(k, 0) + c
    return counts


def _rank_keys(counts: dict[str, int], cap: int = 60) -> list[str]:
    keys = [k for k in sorted(counts, key=lambda k: -counts[k]) if _IDENT.match(k) and k.lower() not in _FIXED]
    return keys[:cap]


_DEFAULT_EDGE_PAIRS = (("route_from", "route_to"),)


def _contract_kinds(bindings: dict[str, vaults_mod.VaultBinding]) -> tuple[list[str], list[tuple[str, str]]]:
    """Containment kinds and edge kind pairs: the built-ins plus every vault contract's declarations."""
    from apo_engine import concepts as okf

    kinds, pairs = list(CONTAINMENT_KINDS), list(_DEFAULT_EDGE_PAIRS)
    declared: list[tuple[str, str]] = []
    for b in bindings.values():
        try:
            c = okf.get_contract(Path(b.root))
        except Exception:  # noqa: BLE001 - unreadable contract: built-ins only
            continue
        if c is None:
            continue
        kinds += [k for k in c.containment_kinds if k not in kinds]
        declared += [p for p in c.edge_kinds if p not in declared]
    return kinds, pairs + [p for p in declared if p not in pairs]


def _foreign_target(names: list[str], cols: dict[str, set[str]], alias: str) -> str:
    """SQL resolving a ``foreign`` link's ``target_key`` to a path in its target vault, when that
    vault is attached to this query: exact path, else a unique stem or title (as graph_neighbors).
    Returns ``"<expr>, "`` for coalesce, or ``""`` when no attached vault can be resolved against.
    """
    arms = []
    for i, n in enumerate(names):
        if not {"files.link_key", "files.link_stem", "files.link_title"} <= cols[n]:
            continue
        f = f"{alias}{i}.files"
        arms.append(
            f" WHEN {_q(n.lower())} THEN coalesce((SELECT min(path) FROM {f} WHERE link_key = target_key),"
            f" CASE WHEN instr(target_key, '/') = 0 THEN (SELECT CASE WHEN count(DISTINCT path) = 1"
            f" THEN min(path) END FROM {f} WHERE link_stem = target_key OR link_title = target_key) END)"
        )
    if not arms:
        return ""
    return "CASE WHEN status = 'foreign' THEN CASE lower(target_vault)" + "".join(arms) + " END END, "


def _view_sql(names: list[str], cols: dict[str, set[str]], alias: str, keys: list[str] = (),
              containment: tuple[str, ...] | list[str] = CONTAINMENT_KINDS,
              edge_pairs: tuple[tuple[str, str], ...] | list[tuple[str, str]] = _DEFAULT_EDGE_PAIRS) -> dict[str, str]:
    def arm(i: int, name: str, body: str) -> str:
        return body.format(s=f"{alias}{i}", v=_q(name))

    def union(body: str, need: str | None = None) -> str:
        arms = [arm(i, n, body) for i, n in enumerate(names) if need is None or need in cols[n]]
        return " UNION ALL ".join(arms) if arms else "SELECT " + ",".join(["NULL"] * body.count(" AS ")) + " WHERE 0"

    notes = union(
        "SELECT path, {v} AS vault,"
        " CASE WHEN json_valid(frontmatter) THEN json_extract(frontmatter,'$.okf_type') END COLLATE NOCASE AS okf_type,"
        " coalesce(CASE WHEN json_valid(frontmatter) THEN json_extract(frontmatter,'$.title') END,"
        "   replace(substr(path, length(rtrim(path, replace(path,'/','')))+1), '.md','')) COLLATE NOCASE AS title,"
        " strftime('%Y-%m-%dT%H:%M:%SZ', mtime, 'unixepoch') AS modified, bytes AS bytes,"
        " CASE WHEN json_valid(frontmatter) THEN frontmatter ELSE '{{}}' END AS fm"
        + "".join(
            ", (SELECT CASE WHEN t IN ('array','object') THEN replace(replace(fm2,'[[',''),']]','')"
            " ELSE " + _UNWRAP.format(x="fm2") + " END FROM (SELECT CASE WHEN json_valid(frontmatter) THEN"
            f" json_extract(frontmatter,'$.\"{k}\"') END AS fm2, CASE WHEN json_valid(frontmatter) THEN"
            f" json_type(frontmatter,'$.\"{k}\"') END AS t)) COLLATE NOCASE AS \"{k}\""
            for k in keys)
        + " FROM {s}.files"
    )
    props = union(
        "SELECT f.path AS path, {v} AS vault, j.key AS key,"
        " (" + _UNWRAP.format(x="coalesce(e.value, j.value)") + ") COLLATE NOCASE AS value"
        " FROM {s}.files f, json_each(CASE WHEN json_valid(f.frontmatter) THEN f.frontmatter ELSE '{{}}' END) j"
        " LEFT JOIN json_each(CASE WHEN j.type='array' THEN j.value ELSE '[]' END) e"
        " WHERE j.type NOT IN ('object') AND (j.type<>'array' OR e.key IS NOT NULL)"
    )
    target = "coalesce(target_path, " + _foreign_target(names, cols, alias) + "target_key)"
    links = union(
        "SELECT source AS source, {v} AS vault, " + target + " AS target,"
        " " + _STEM.format(c=target) + " COLLATE NOCASE AS target_name,"
        " " + _STEM.format(c="source") + " COLLATE NOCASE AS source_name, kind AS kind,"
        " status AS status, target_vault AS target_vault, heading AS heading, line AS line, text AS text"
        " FROM {s}.backlinks",
        need="status",
    )
    chunks = union(
        "SELECT path AS path, {v} AS vault, heading AS heading, chunk_hash AS chunk_hash, ord AS ord,"
        " start_line AS start_line, text AS text, " + _STEM.format(c="path") + " COLLATE NOCASE AS title"
        " FROM {s}.chunks"
    )
    kinds = ",".join(_q(k) for k in containment)
    within = (
        "WITH RECURSIVE w(vault, path, name, ancestor, ancestor_name, depth) AS ("
        f" SELECT vault, source, source_name, target, target_name, 1 FROM links WHERE kind IN ({kinds})"
        " AND status='resolved'"
        " UNION SELECT w.vault, w.path, w.name, l.target, l.target_name, w.depth + 1 FROM w JOIN links l"
        f" ON l.vault = w.vault AND l.source = w.ancestor AND l.kind IN ({kinds}) AND l.status='resolved'"
        " WHERE w.depth < 16) SELECT vault, path, name, ancestor, ancestor_name, depth FROM w"
    )
    edges = " UNION ALL ".join(
        "SELECT f.vault AS vault, f.source AS path, f.source_name AS name, f.target_name AS from_name,"
        " t.target_name AS to_name FROM links f JOIN links t ON t.vault = f.vault AND t.source = f.source"
        f" AND t.kind = {_q(b)} WHERE f.kind = {_q(a)}"
        for a, b in edge_pairs
    )
    return {"notes": notes, "props": props, "links": links, "chunks": chunks, "within": within, "edges": edges}


def _fill_fts(db: sqlite3.Connection, names: list[str], term: str, alias: str) -> None:
    for i, n in enumerate(names):
        db.execute(
            f"INSERT INTO temp.fts SELECT c.path, ?, c.heading, c.chunk_hash, c.text, ?, r.rank,"
            f" {_STEM.format(c='c.path')}"
            f" FROM (SELECT rowid AS rid, rank FROM {alias}{i}.chunks_fts WHERE chunks_fts MATCH ?"
            f" ORDER BY rank LIMIT 500) r JOIN {alias}{i}.chunks c ON c.id = r.rid",
            (n, term, term),
        )


_PART_SPLIT = re.compile(r";\s*(?=[A-Za-z_][\w.-]*:\s)")
_PART = re.compile(r"^([A-Za-z_][\w.-]*):\s*(.*)$", re.S)
_LIST_ITEM = re.compile("([+\u2212])(.*?)(?=\\s[+\u2212]|$)")
_MORE = re.compile(r" \(\+(\d+) more\)$")


def _changes(summary: str, more: str = "") -> list[tuple[str | None, str | None, str | None, str | None]]:
    """Summary → (field, old, new, change) rows: ``f: A → B`` is set; ``f: +x −y`` is added/removed.

    ``more`` is the milestone's ``summary_more``: the changes a capped summary left out."""
    out = []
    for part in _PART_SPLIT.split(_MORE.sub("", summary)) + (_PART_SPLIT.split(more) if more else []):
        m = _PART.match(part.strip())
        if not m:
            continue
        field, rest = m.group(1), m.group(2).strip()
        if _ARROW in rest:
            old, new = rest.split(_ARROW, 1)
            out.append((field, _unwrap(old), _unwrap(new), "set"))
            continue
        for sign, item in _LIST_ITEM.findall(rest):
            if sign == "+":
                out.append((field, None, _unwrap(item), "added"))
            else:
                out.append((field, _unwrap(item), None, "removed"))
    return out or [(None, None, None, None)]


def _unwrap(v: str | None) -> str | None:
    if v is None:
        return None
    v = v.strip().strip('"\'')
    m = re.fullmatch(r"\[\[([^\]|#]+)(?:[#|][^\]]*)?\]\]", v)
    return m.group(1) if m else v


_SIDECAR_CACHE: "OrderedDict[str, tuple[int, int, list]]" = OrderedDict()
_SIDECAR_CACHE_MAX = 8192
_SIDECAR_LOCK = threading.Lock()


def _sidecar_milestones(p: Path) -> list:
    """Parsed ``milestones:`` of one sidecar, cached by (path, mtime_ns, size); LRU-bounded."""
    st = p.stat()
    key, sig = str(p), (st.st_mtime_ns, st.st_size)
    with _SIDECAR_LOCK:
        hit = _SIDECAR_CACHE.get(key)
        if hit and hit[:2] == sig:
            _SIDECAR_CACHE.move_to_end(key)
            return hit[2]
    data = yaml.load(p.read_text(encoding="utf-8"), Loader=note_history.service()._Loader) or {}  # libyaml: ~8x
    ms = data.get("milestones") or [] if isinstance(data, dict) else []
    with _SIDECAR_LOCK:
        _SIDECAR_CACHE[key] = (*sig, ms)
        _SIDECAR_CACHE.move_to_end(key)
        while len(_SIDECAR_CACHE) > _SIDECAR_CACHE_MAX:
            _SIDECAR_CACHE.popitem(last=False)
    return ms


class _FillTimeout(Exception):
    """A query-time fill (milestones, fields_at) ran past the query's deadline."""


def _check_deadline(deadline: float | None) -> None:
    if deadline is not None and time.perf_counter() > deadline:
        raise _FillTimeout


def _fill_milestones(db: sqlite3.Connection, bindings: dict[str, vaults_mod.VaultBinding],
                     deadline: float | None = None, incomplete: set[str] | None = None) -> int:
    """``milestones`` rows from the history sidecars on disk.

    ``incomplete`` collects notes with a capped summary whose left-out changes were never
    stored (written before ``summary_more``).

    Walks with the index's own filters: ``.indexignore`` / ``APO_IGNORE`` patterns
    (a sidecar whose note is ignored is skipped too), no dot-path segments, and no
    symlinked sidecars (a link could point at any file the server can read).
    """
    from apo_engine.index_db import _compile_ignore, _is_ignored, _load_ignore, _prune_dir_names
    from apo_engine.note_format import HISTORY_SIDECAR_GLOB, has_blocked_dot_segment

    hs = note_history.service()
    if hs is None:  # no history extension: the milestones view is empty
        return 0
    rows = 0
    for name, b in bindings.items():
        root = Path(b.root).resolve()
        with vaults_mod.bind(b):
            ignore = _load_ignore()
        prune = _prune_dir_names(ignore)
        # The default ignore list hides sidecars from the index; here they are the input.
        ignore_res = _compile_ignore([pat for pat in ignore if pat != HISTORY_SIDECAR_GLOB])
        for dirpath, dirnames, filenames in os.walk(root):
            _check_deadline(deadline)
            dirnames[:] = [d for d in dirnames if d not in prune and not d.startswith(".")]
            for fn in filenames:
                if not fn.endswith(hs.SIDECAR_SUFFIX):
                    continue
                p = Path(dirpath) / fn
                rel = p.relative_to(root).as_posix()
                _check_deadline(deadline)
                if (has_blocked_dot_segment(rel) or p.is_symlink()
                        or _is_ignored(rel, ignore_res) or _is_ignored(hs.note_for(rel), ignore_res)):
                    continue
                try:
                    ms = _sidecar_milestones(p)
                except (OSError, yaml.YAMLError):
                    continue
                for m in ms:
                    if not isinstance(m, dict):
                        continue
                    note = hs.note_for(rel)
                    summary, more = str(m.get("summary") or ""), str(m.get("summary_more") or "")
                    if incomplete is not None and (cut := _MORE.search(summary)):
                        if int(cut.group(1)) > len(hs.split_parts(more)):
                            incomplete.add(note)
                    base = (note, name, str(m.get("id") or ""), m.get("version"), str(m.get("date") or ""),
                            str(m.get("author") or ""), str(m.get("source") or ""), summary,
                            Path(note).stem)
                    cause = str(m.get("cause") or "") or None
                    for f, old, new, change in _changes(summary, more):
                        db.execute("INSERT INTO temp.milestones VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                   (*base, f, old, new, change, cause))
                        rows += 1
    _check_deadline(deadline)
    return rows


_AS_OF = re.compile(r"\bas_of\s*=\s*'(\d{4}-\d{2}-\d{2})'", re.I)
_NONE = {"", "(none)", "None"}
MAX_AS_OF = 4


def _fill_fields_at(db: sqlite3.Connection, names: list[str], dates: list[str], alias: str,
                    deadline: float | None = None) -> int:
    """``fields_at`` rows: each note's frontmatter as of each date, rebuilt from ``temp.milestones``.

    Start from the current frontmatter in the index and undo every milestone dated after
    the day (newest first): ``set`` restores ``old_value``; ``added`` drops the item,
    ``removed`` puts it back. Needs ``milestones`` filled first. Limits: milestone values
    are cut at 40 chars; same-day edits coalesce, so only the end-of-day state is known
    (unless the contract sets ``history_every``); dates are the real write date.
    """
    import json

    rows = 0
    for i, name in enumerate(names):
        changes: dict[tuple[str, str], list[tuple[str, str | None, str | None, str]]] = {}
        touched: dict[str, set[str]] = {}
        for path, date, field, old, new, change in db.execute(
            "SELECT path, date, lower(field), old_value, new_value, change FROM temp.milestones"
            " WHERE vault=? AND field IS NOT NULL ORDER BY rowid", (name,)):
            changes.setdefault((path, field), []).append((str(date)[:10], old, new, change))
            touched.setdefault(path, set()).add(field)
        cur: dict[str, dict[str, Any]] = {}
        for path, fm in db.execute(
                f"SELECT path, frontmatter FROM {alias}{i}.files WHERE json_valid(frontmatter)"
                " AND json_type(frontmatter)='object'"):
            cur[path] = {k.lower(): v for k, v in json.loads(fm).items() if not isinstance(v, dict)}
        for path in sorted(set(touched) | set(cur)):
            _check_deadline(deadline)
            for field in sorted(set(cur.get(path, {})) | touched.get(path, set())):
                raw = cur.get(path, {}).get(field)
                items: list[str | None] = ([_unwrap(str(x)) for x in raw] if isinstance(raw, list)
                                           else [] if raw is None else [_unwrap(str(int(raw) if isinstance(raw, bool) else raw))])
                for as_of in dates:
                    state = list(items)
                    for date, old, new, change in reversed(changes.get((path, field), [])):
                        if date <= as_of:
                            continue
                        if change == "set":
                            state = [] if old in _NONE else [old]
                        elif change == "added":
                            state = [x for x in state if (x or "").casefold() != (new or "").casefold()]
                        elif change == "removed" and old is not None:
                            state.append(old)
                    for v in state:
                        db.execute("INSERT INTO temp.fields_at VALUES (?,?,?,?,?)", (path, name, field, v, as_of))
                        rows += 1
    return rows


def _fill_contract(db: sqlite3.Connection, bindings: dict[str, vaults_mod.VaultBinding], alias: str) -> None:
    """``types`` and ``link_fields`` rows from each vault's OKF contract plus the types notes use."""
    import json

    from apo_engine import links as links_mod
    from apo_engine import concepts as okf
    from apo_engine.concepts import registered_types

    for i, (name, b) in enumerate(bindings.items()):
        try:
            c = okf.get_contract(Path(b.root))
        except Exception:  # noqa: BLE001 - unreadable contract: no registry rows
            c = None
        used = dict(db.execute(
            f"SELECT json_extract(frontmatter,'$.okf_type') AS t, count(*) FROM {alias}{i}.files"
            " WHERE json_valid(frontmatter) AND t IS NOT NULL GROUP BY t"))
        reg = registered_types(c)
        profiles = (c.type_profiles or {}) if c else {}
        for t in sorted(reg | set(used)):
            prof = profiles.get(t) if isinstance(profiles.get(t), dict) else {}
            hf = prof.get("history_fields")
            db.execute("INSERT INTO temp.types VALUES (?,?,?,?,?,?)",
                       (name, t, int(t in reg), prof.get("class"), json.dumps(hf) if hf else None, used.get(t, 0)))
        lf = (links_mod.DEFAULT_LINK_FIELDS if c is None or c.link_fields is None else c.link_fields)
        for key, kind in lf:
            db.execute("INSERT INTO temp.link_fields VALUES (?,?,?)", (name, key, kind))


def index_lag(bindings: dict[str, vaults_mod.VaultBinding], db: sqlite3.Connection, alias: str,
              lagging: set[str] | None = None) -> dict[str, Any]:
    """Per vault: files whose disk mtime is newer than the index, unindexed, or gone.

    ``examples`` holds at most 5 paths; ``lagging`` collects all of them."""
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
        gone = [p for p in indexed if p not in seen and not note_history.is_sidecar(p)]
        lag = {"stale": len(stale), "unindexed": len(missing), "deleted": len(gone)}
        if stale or missing or gone:
            lag["examples"] = (stale + missing + gone)[:5]
            lag["oldest_pending_s"] = round(oldest, 1)
            if lagging is not None:
                lagging.update(stale, missing, gone)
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
        cols[name] |= {"files." + r[1] for r in db.execute(f"PRAGMA {alias}{i}.table_xinfo(files)")}
    return db, cols, alias


def _setup_views(db: sqlite3.Connection, names: list[str], cols: dict[str, set[str]], alias: str,
                 bindings: dict[str, vaults_mod.VaultBinding] | None = None) -> set[str]:
    kinds, pairs = _contract_kinds(bindings) if bindings else (list(CONTAINMENT_KINDS), list(_DEFAULT_EDGE_PAIRS))
    for v, body in _view_sql(names, cols, alias, _fm_keys(db, len(names), alias), kinds, pairs).items():
        db.execute(f"CREATE TEMP VIEW {v} AS {body}")
    db.execute("CREATE TEMP TABLE fts (path, vault, heading, chunk_hash, text, q, rank, title COLLATE NOCASE)")
    db.execute("CREATE TEMP TABLE milestones (path, vault, id, version, date, author, source, summary, title COLLATE NOCASE, field COLLATE NOCASE, old_value COLLATE NOCASE, new_value COLLATE NOCASE, change, cause)")
    db.execute("CREATE TEMP TABLE types (vault, okf_type COLLATE NOCASE, registered, class, history_fields, notes)")
    db.execute("CREATE TEMP TABLE link_fields (vault, key COLLATE NOCASE, kind COLLATE NOCASE)")
    db.execute("CREATE TEMP TABLE fields_at (path, vault, field COLLATE NOCASE, value COLLATE NOCASE, as_of)")
    return set(VIEWS)


VALUE_MAX = 4_000_000  # bytes: SQLITE_LIMIT_LENGTH for the caller's statement (notes are filled before it)

_CMP = re.compile(r"""(?:\b\w+\.)?"?([A-Za-z_]\w*)"?\s*(?:=|LIKE|IN)\s*\(?\s*'""", re.I)


_FROM = re.compile(r"\b(?:from|join)\s+\"?([A-Za-z_]\w*)", re.I)


def _zero_row_hint(db: sqlite3.Connection, sql: str, names: list[str], alias: str) -> str | None:
    """0 rows: show the values the compared columns really hold (at most 3 columns, 8 values).

    Values come from the view the query reads, labeled ``view.col`` when that is not ``notes``.
    A column the view lacks or leaves empty falls back to notes frontmatter, labeled ``notes.col``,
    so a ``milestones.cause`` miss points at ``notes.cause`` instead of claiming the value is in use."""
    views = [v for v in dict.fromkeys(m.group(1).lower() for m in _FROM.finditer(sql)) if v in VIEWS and v != "fts"]
    others = [v for v in views if v != "notes"]
    fm = {c.lower() for c in _fm_keys(db, len(names), alias)} | {"okf_type"}
    cols: list[str] = []
    for m in _CMP.finditer(sql):
        if m.group(1).lower() not in (x.lower() for x in cols):
            cols.append(m.group(1))
    parts = []
    for c in cols:
        if len(parts) == 3:
            break
        srcs = [v for v in others if c.lower() in VIEWS[v]] + (["notes"] if c.lower() in fm else [])
        for src in srcs:  # the queried view first; notes frontmatter when that view holds nothing
            try:
                vals = [str(v)[:40] for (v,) in db.execute(
                    f'SELECT "{c}" FROM {src} WHERE "{c}" IS NOT NULL GROUP BY 1 ORDER BY count(*) DESC LIMIT 8')]
            except sqlite3.DatabaseError:
                continue
            if vals:
                parts.append(f"{src + '.' if others else ''}{c}: " + ", ".join(vals))
                break
    return ("0 rows. Values in use: " + "; ".join(parts)) if parts else None


def _containment_hint(sql: str, bindings: dict[str, vaults_mod.VaultBinding]) -> str | None:
    """A query that compares a containment link field (location, part_of) by hand sees one hop only."""
    if re.search(r"\bwithin\b", sql, re.I):
        return None
    from apo_engine import links as links_mod
    from apo_engine import concepts as okf

    kinds = set(_contract_kinds(bindings)[0])
    keys: set[str] = set()
    for b in bindings.values():
        try:
            c = okf.get_contract(Path(b.root))
        except Exception:  # noqa: BLE001
            c = None
        lf = links_mod.DEFAULT_LINK_FIELDS if c is None or c.link_fields is None else c.link_fields
        keys |= {k.lower() for k, kind in lf if kind in kinds}
    used = [m.group(1) for m in _CMP.finditer(sql) if m.group(1).lower() in keys]
    if not used:
        return None
    return (f"{', '.join(dict.fromkeys(used))} is one hop only; for containment at any depth use"
            " within: SELECT name FROM within WHERE ancestor_name='<place>'")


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
    indexed, no_index = _split_indexed(bindings)
    if no_index and (not indexed or not _names_every_vault(vaults)):
        n = no_index[0]
        return {"ok": False, "error": "no_index",
                "message": f"vault {n}: no index at {bindings[n].index}; run the watcher first"}
    bindings = indexed
    if len(bindings) > MAX_VAULTS:
        return {"ok": False, "error": "too_many_vaults",
                "message": f"one query reads at most {MAX_VAULTS} vaults and {len(bindings)} are indexed: "
                           f"pass vaults=[…] with up to {MAX_VAULTS} of {', '.join(bindings)}"}
    try:
        db, cols, alias = _open(bindings)
    except FileNotFoundError as e:
        return {"ok": False, "error": "no_index", "message": str(e)}
    try:
        names = list(bindings)
        temp = _setup_views(db, names, cols, alias, bindings)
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
        wants_fields_at = bool(re.search(r"\bfields_at\b", low))
        if wants_fields_at:
            dates = list(dict.fromkeys(_AS_OF.findall(text)))
            if not dates or len(dates) > MAX_AS_OF:
                return {"ok": False, "error": "bad_request",
                        "message": f"fields_at needs WHERE as_of = 'YYYY-MM-DD' (a string literal; at most {MAX_AS_OF} dates)",
                        "tip": _TIP}
        # The time cap covers the query-time fills too, not just the statement.
        deadline = t0 + (int(timeout_ms or TIME_CAP_MS) / 1000.0)
        incomplete: set[str] = set()
        try:
            if wants_fields_at or re.search(r"\bmilestones\b", low):
                notes_extra["milestones_source"] = "history sidecars read from disk at query time"
                _fill_milestones(db, bindings, deadline, incomplete)
            if wants_fields_at:
                _fill_fields_at(db, names, dates, alias, deadline)
        except _FillTimeout:
            return {"ok": False, "error": "timeout", "message": f"query exceeded {timeout_ms} ms"}
        if wants_fields_at:
            notes_extra["fields_at_note"] = ("rebuilt from milestones: end-of-day state; same-day edits coalesce; "
                                             "values cut at 40 chars; fields without history show today's value")
        if re.search(r"\b(types|link_fields)\b", low):
            _fill_contract(db, bindings, alias)
        lagging: set[str] = set()
        lag = index_lag(bindings, db, alias, lagging)
        changed = _changed_fields(bindings, db, alias, lagging) if 0 < len(lagging) <= 5 else {}

        guard = _Guard(temp, {f"{alias}{i}" for i in range(len(names))})
        db.set_authorizer(guard)
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, VALUE_MAX)  # randomblob(1e9) / huge printf: refuse, don't allocate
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
            err: dict[str, Any] = {"ok": False, "error": "sql_error", "message": msg, "tip": _TIP}
            if "no such column" in msg or "syntax error" in msg:
                err["frontmatter_columns"] = _fm_keys(db, len(names), alias)
                err["hint"] = refusal_hints.sql_error(msg, VIEWS, err["frontmatter_columns"])
            return err
        columns = [d[0] for d in cur.description or []]
        truncated = len(rows) > cap
        rows = rows[:cap]
        cut = False
        out_rows = []
        caps = [FM_CAP if c.lower() == "fm" else CELL_CAP for c in columns]
        for r in rows:
            row = []
            for v, cap_c in zip(r, caps):
                if isinstance(v, (bytes, memoryview)):
                    v = f"<blob {len(v)} bytes>"  # not JSON-serializable; no view holds blobs
                elif isinstance(v, str) and len(v) > cap_c:
                    v, cut = v[:cap_c] + "…", True
                row.append(v)
            out_rows.append(row)
        reply: dict[str, Any] = {
            "ok": True,
            "columns": columns,
            "rows": out_rows,
            "row_count": len(out_rows),
            "vaults": names,
            "index_lag": {k: v for k, v in lag.items() if v.get("stale") or v.get("unindexed") or v.get("deleted")},
            "ms": round((time.perf_counter() - t0) * 1000, 1),
        }
        if truncated:
            reply["truncated"] = f"row cap {cap}; add LIMIT/OFFSET or narrow WHERE"
        if cut:
            reply["cells_cut"] = (f"text cells over {CELL_CAP} chars (fm over {FM_CAP}) were cut; "
                                  "read_note for full text, json_extract(fm, '$.key') for one field")
        if not out_rows and (hint := _zero_row_hint(db, text, names, alias)):
            reply["hint"] = hint
        if ch := _containment_hint(text, bindings):
            reply["hint"] = (reply["hint"] + ". " + ch) if reply.get("hint") else ch
        warnings = [w for w in (_lag_warning(text, out_rows, lagging, changed), _cut_history_warning(out_rows, incomplete)) if w]
        if no_index:
            warnings.append(f"not searched (no index yet): {', '.join(no_index)}")
        if warnings:
            reply["warning"] = " | ".join(warnings)
        reply.update(notes_extra)
        return reply
    finally:
        db.close()


def _some(paths: list[str], n: int) -> str:
    """The first ``n`` paths, and how many more there are."""
    return ", ".join(paths[:n]) + (f" and {len(paths) - n} more" if len(paths) > n else "")


def _returned(rows: list[list[Any]], paths: set[str]) -> tuple[list[str], bool]:
    """``(paths the rows name, True when the rows carry any note path)``."""
    cells = {c for r in rows for c in r if isinstance(c, str)}
    return sorted(cells & paths), any(c.endswith(".md") for c in cells)


def _changed_fields(bindings: dict[str, vaults_mod.VaultBinding], db: sqlite3.Connection, alias: str,
                    lagging: set[str]) -> dict[str, set[str] | None]:
    """For each lagging path: the frontmatter keys (lower case) whose disk value differs from the index,
    ``{"body"}`` when only the body changed, or ``None`` when unknown (unindexed, deleted, unreadable)."""
    from apo_engine.content import note_catalog_json

    out: dict[str, set[str] | None] = {}
    for i, b in enumerate(bindings.values()):
        root = Path(b.root)
        for rel in lagging:
            row = db.execute(f"SELECT frontmatter FROM {alias}{i}.files WHERE path=?", (rel,)).fetchone()
            if row is None:
                if (root / rel).exists():
                    out[rel] = None  # unindexed here
                continue
            try:
                disk = json.loads(note_catalog_json((root / rel).read_text(encoding="utf-8"), rel) or "{}")
                old = json.loads(row[0] or "{}")
            except (OSError, ValueError):
                out[rel] = None  # deleted or unreadable
                continue
            if not isinstance(disk, dict) or not isinstance(old, dict):
                out[rel] = None
                continue
            keys = {k.lower() for k in set(disk) | set(old) if disk.get(k) != old.get(k)}
            prev = out.get(rel, set())
            out[rel] = None if prev is None else prev | (keys or {"body"})
    return out


def _may_filter_out(sql: str, fields: set[str] | None) -> bool:
    """Can this query's FROM/WHERE/GROUP part depend on these changed fields? ``None`` (unknown): yes."""
    if fields is None:
        return True
    low = sql.lower()
    m = re.search(r"\bfrom\b", low)
    tail = low[m.start():] if m else low
    if "body" in fields and re.search(r"\b(fts|chunks)\b", tail):
        return True
    return any(re.search(rf"\b{re.escape(f)}\b", tail) for f in fields if f != "body")


def _lag_warning(sql: str, rows: list[list[Any]], lagging: set[str],
                 changed: dict[str, set[str] | None] | None = None) -> str | None:
    """Warn when index lag can matter: a returned row may hold old values, or a lagging note the rows
    leave out changed a field the query filters on (so it may now match). With more than 5 notes
    behind, changes are not compared and every query warns. ``index_lag`` is in every reply either way."""
    if not lagging:
        return None
    hit, has_paths = _returned(rows, lagging)
    if hit:
        rest = sorted(lagging - set(hit))
        return (f"the index is behind the disk for {_some(hit, 20)}: their values in these rows may be wrong; "
                "read_note them before answering. "
                + (f"Also behind, not in these rows (a filter may have missed them): {_some(rest, 5)}. " if rest else "")
                + "All other notes are current.")
    if changed is None or len(lagging) > 5:
        relevant = sorted(lagging)
    else:
        # A lagging note named in the rows or the SQL (names-only rows) counts as returned.
        stems = {p: Path(p).stem.lower() for p in lagging}
        cells = {c.lower() for r in rows for c in r if isinstance(c, str)}
        low = sql.lower()
        relevant = sorted(p for p in lagging
                          if stems[p] in cells or stems[p] in low or _may_filter_out(sql, changed.get(p)))
    if not relevant:
        return None
    if has_paths or not rows:
        return ("the index is behind the disk for " + _some(relevant, 5) + ", not in these rows; a field this "
                "query filters on may have changed there, so it may now match: read_note them. "
                "All other notes are current.")
    return ("rows carry no paths; the index is behind the disk for " + _some(relevant, 5) + ", which this "
            "query may involve: read_note them before answering. All other notes are current.")


def _cut_history_warning(rows: list[list[Any]], incomplete: set[str]) -> str | None:
    """Milestones written before ``summary_more`` lost the changes their summary had no room for."""
    if not incomplete:
        return None
    hit, has_paths = _returned(rows, incomplete)
    if not hit and has_paths:
        return None
    return (f"history is incomplete for {_some(hit or sorted(incomplete), 5)}: a summary ending (+N more) lost N "
            "changes, so a value or change may be missing")


def schema(*, vaults: list[str] | None = None) -> dict[str, Any]:
    bindings, unknown = _pick(vaults)
    if unknown:
        return {"ok": False, "error": "unknown_vault", "message": f"unknown vault(s): {', '.join(unknown)}"}
    counts: dict[str, int] = {}
    for batch in index_batches(list(bindings)):
        db, _cols, alias = _open({n: bindings[n] for n in batch})
        try:
            for k, c in _fm_counts(db, len(batch), alias).items():
                counts[k] = counts.get(k, 0) + c
        finally:
            db.close()
    keys = _rank_keys(counts)
    return {
        "ok": True,
        "views": VIEWS,
        "frontmatter_columns": keys,
        "examples": EXAMPLES,
        "vaults": list(bindings),
        "tip": _TIP,
        "limits": {"row_cap": ROW_CAP, "max_row_cap": MAX_ROW_CAP, "time_cap_ms": TIME_CAP_MS, "cell_cap": CELL_CAP},
        "not_in_sql": ["ref= git tips", "vector/rerank search (search_notes)", "note bodies beyond chunks (read_note)"],
    }


_SCHEMA_ONLY = {"link_fields", "fields_at"}  # queryable and in schema(); left out of the tool description for size
# Views an extension fills (D24): left out of the description when it is not loaded.
_VIEW_OWNER = {"milestones": "history", "fields_at": "history", "types": "okf",
               "link_fields": "okf", "within": "okf", "edges": "okf"}
_SQL_WORDS = {"FROM", "TO", "ORDER", "GROUP", "WHERE", "SELECT", "INDEX", "KEY", "TABLE", "LIMIT", "DEFAULT"}


DESC_MAX = 1572  # chars (+52 for the A3 evidence budget, so it does not displace frontmatter columns); with the name and params the query tool must stay under test_mcp_schema_size's 1,980


def _link_keys(vaults: list[str] | None) -> set[str]:
    """Frontmatter keys the vaults' OKF contracts declare as link fields (lowercased)."""
    from apo_engine import concepts as okf

    out: set[str] = set()
    try:
        bindings, _ = _pick(vaults)
    except Exception:  # noqa: BLE001 - no registry yet
        return out
    for b in bindings.values():
        try:
            c = okf.get_contract(Path(b.root))
        except Exception:  # noqa: BLE001 - unreadable contract: no link keys
            continue
        for key, _kind in (c.link_fields or []) if c else []:
            out.add(str(key).split(".")[0].lower())
    return out


def tool_description(vaults: list[str] | None = None, *, max_chars: int = DESC_MAX, with_keys: bool = True) -> str:
    """``query`` tool description: DDL column list + the rules the 2026-12 bake-off kept (no examples).

    Frontmatter columns are listed most-used first and cut to fit ``max_chars``; the rest are
    still columns (``schema()`` and every sql_error reply list them). ``with_keys=False`` gives
    the keyless form (no frontmatter column names from any vault).
    """
    keys: list[str] = []
    if with_keys:
        try:
            keys = schema(vaults=vaults).get("frontmatter_columns") or []
        except Exception:  # noqa: BLE001 — no index yet at startup
            keys = []
    if keys:  # link-field columns first, so compaction keeps the graph keys (part_of, location, from, to)
        lk = _link_keys(vaults)
        keys = [k for k in keys if k.lower() in lk] + [k for k in keys if k.lower() not in lk]
    quoted = [f'"{k}"' if k.upper() in _SQL_WORDS else k for k in keys]

    def ddl(shown: list[str], cut: bool) -> str:
        out = []
        for v, cols in VIEWS.items():
            if v in _SCHEMA_ONLY or _VIEW_OWNER.get(v, "") not in loaded:
                continue
            names = [c for c in cols if c not in ("<key>",)]
            if v == "notes":
                names += shown + (["…"] if cut else [])
            out.append(f"{v}({', '.join(names)});")
        return " ".join(out)

    from apo_engine import extensions as apo_extensions

    loaded = {"", *apo_extensions.registry().names()}
    okf_rules = (" within = containment at any depth: SELECT name FROM within WHERE ancestor_name='<place>'."
                 " edges = route notes: SELECT from_name, to_name FROM edges WHERE from_name='<place>';"
                 " JOIN notes USING(vault,path) for their fields; WITH RECURSIVE for paths."
                 " types.registered=0: not in the OKF contract.") if "okf" in loaded else ""
    budget = "the note, its milestones and one fts query suffice." if "history" in loaded else "the note and one fts query suffice."
    # Wording from the 2026-12-16 A/B ("both": view examples + no re-read): h8_deep 1/4 -> 4/4, calls ~halved.
    rules = (" -- [[links]] unwrapped; text compares ignore case; list items are props rows; fts needs WHERE q='term'."
             + okf_rules +
             " Rows are current unless a warning names a path: read_note only those; do not re-read notes to confirm a query."
             # Stop rule, 2026-12-16 A/B (n=2-4): Inkling hard 15/20 -> 19/20; Qwen4 median calls 15 -> 8.
             # Evidence budget ("…suffice"): A/B A3, 2026-12-22.
             " Answer once each claim is backed by a returned row;"
             " if two different lookups return nothing, or rows find the subject but none states the fact,"
             " say it is not recorded; " + budget)

    def build(shown: list[str], cut: bool) -> str:
        more = " Every frontmatter key is a notes column." if (cut or not keys) else ""
        return "Read-only SQLite over all vaults. Views: " + ddl(shown, cut) + more + rules

    shown = list(quoted)
    while shown and len(build(shown, len(shown) < len(quoted))) > max_chars:
        shown.pop()
    return build(shown, len(shown) < len(quoted))
