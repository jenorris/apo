"""Plan the link edits a move needs so no in-vault link breaks or changes target (D14).

The planner works from disk, not from index line numbers:

* **World.** Every note's link keys (full path key, stem, frontmatter title),
  from the index where its row is current and from the file where it is not.
* **Candidates.** Notes the index says link to ``src`` or to a name the move
  touches, every note whose index row is stale or missing, and ``src`` itself
  (its own relative links move with it).
* **Edits.** Each candidate is re-parsed from its current bytes. A link that
  resolves to note *T* before the move must resolve to *T* after it (to
  ``dst`` when *T* is ``src``). A link that already does is left as written.
  Every rewritten note is parsed again and checked before the plan is used.

Resolution mirrors ``link_index.resolve_links``: an exact path key wins; a bare
name (no ``/``) resolves when exactly one note has that stem or title.

Callers run :func:`plan_move` twice: once to learn which notes to lock, then
under the locks to get the edits they commit.
"""

from __future__ import annotations

import json
import posixpath
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote

from apo_engine import links
from apo_engine.links import Link, LinkSpan


# ---------------------------------------------------------------------------
# World model
# ---------------------------------------------------------------------------


def _title_key(fm: dict | None) -> str | None:
    if not isinstance(fm, dict):
        return None
    t = fm.get("title")
    if isinstance(t, str) and t.strip():
        return t.strip().lower()
    return None


@dataclass
class World:
    """Note paths and the keys that reach them. ``titles``: path → lowercased title or None."""

    titles: dict[str, str | None]
    by_key: dict[str, set[str]] = field(default_factory=dict)
    by_name: dict[str, set[str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for path, title in self.titles.items():
            self._add_keys(path, title)

    def _add_keys(self, path: str, title: str | None) -> None:
        key = links.link_key(path)
        self.by_key.setdefault(key, set()).add(path)
        self.by_name.setdefault(key.rsplit("/", 1)[-1], set()).add(path)
        if title:
            self.by_name.setdefault(title, set()).add(path)

    def after_move(self, src: str, dst: str) -> World:
        titles = dict(self.titles)
        title = titles.pop(src, None)
        titles.pop(dst, None)  # overwrite=true: the old dst note is gone
        titles[dst] = title
        return World(titles)

    def resolve(self, link: Link) -> tuple[str, str | None]:
        """``(status, path)``: resolved | ambiguous | dangling | final (external/foreign)."""
        if link.status in ("external", "foreign"):
            return "final", None
        exact = self.by_key.get(link.target_key)
        if exact:
            return "resolved", min(exact)
        if link.mode == "name" and "/" not in link.target_key:
            names = self.by_name.get(link.target_key) or set()
            if len(names) == 1:
                return "resolved", next(iter(names))
            if len(names) > 1:
                return "ambiguous", None
        return "dangling", None


# ---------------------------------------------------------------------------
# Parsing one note
# ---------------------------------------------------------------------------


def _parse(rel: str, text: str) -> tuple[dict | None, bool]:
    """``(frontmatter, has_body)`` the way the indexer reads a note."""
    from apo_engine.content import note_catalog_json
    from apo_engine.note_format import is_mmd_note, is_yaml_note

    fm: dict | None = None
    try:
        raw = note_catalog_json(text, rel)
        parsed = json.loads(raw) if raw else None
        fm = parsed if isinstance(parsed, dict) else None
    except (ValueError, TypeError):
        fm = None
    return fm, not (is_yaml_note(rel) or is_mmd_note(rel))


def _spans(rel: str, text: str) -> list[tuple[Link, LinkSpan]]:
    from apo_engine.link_index import _link_fields_for

    fm, body = _parse(rel, text)
    if not body and not fm:
        return []
    return links.extract_link_spans(rel, text, fm, link_fields=_link_fields_for(rel), body=body)


def _span_key(s: LinkSpan) -> tuple:
    if s.form == "field":
        return ("field", s.field, s.raw)
    return (s.form, s.line_index, s.start)


# ---------------------------------------------------------------------------
# New link text
# ---------------------------------------------------------------------------


def _strip_md(path: str) -> str:
    return path[:-3] if path.lower().endswith(".md") else path


def _name_target(orig: str, desired: str, after: World) -> str:
    """New target for a wikilink or a name-style link field."""
    had_md = orig.strip().lower().endswith(".md")
    stem = links.link_key(desired).rsplit("/", 1)[-1]
    bare = "/" not in orig.strip()
    if bare and after.by_name.get(stem) == {desired}:
        new = posixpath.basename(_strip_md(desired))
    else:
        new = _strip_md(desired)
    if had_md and desired.lower().endswith(".md"):
        new += ".md"
    return new


def _href_target(orig_path: str, desired: str, post_rel: str) -> str:
    """New path part for a markdown link or a path-style link field."""
    if orig_path.startswith("/"):
        new = "/" + desired
    else:
        new = posixpath.relpath(desired, posixpath.dirname(post_rel) or ".")
        if orig_path.startswith("./") and not new.startswith("../"):
            new = "./" + new
    if not orig_path.lower().endswith(links.NOTE_SUFFIXES):
        new = _strip_md(new)  # the author omitted the suffix; keep it that way
    if "%" in orig_path:
        new = quote(new, safe="/._-~")
    return new


def _rewrite_wikilink_inner(inner: str, new_target: str) -> str:
    target_heading, sep, alias = links.split_wikilink(inner)
    target, hsh, heading = target_heading.partition("#")
    lead = target[: len(target) - len(target.lstrip())]
    trail = target[len(target.rstrip()) :]
    return f"{lead}{new_target}{trail}{hsh}{heading}{sep}{alias}"


def _split_href(href: str) -> tuple[str, str]:
    """``(path, suffix)`` where suffix is ``?query#frag`` as written."""
    path, hsh, frag = href.partition("#")
    path, q, query = path.partition("?")
    return path, f"{q}{query}{hsh}{frag}"


def _rewrite_href(raw: str, desired: str, post_rel: str, *, body: bool) -> str:
    bracket = raw.startswith("<") and raw.endswith(">")
    href = raw[1:-1] if bracket else raw
    path, suffix = _split_href(href)
    new = _href_target(path, desired, post_rel) + suffix
    if body and not bracket and " " in new:
        bracket = True
    return f"<{new}>" if bracket else new


def _new_field_value(raw: str, desired: str, post_rel: str, after: World) -> str:
    if raw.startswith("[[") and raw.endswith("]]"):
        inner = raw[2:-2]
        target = links.split_wikilink(inner)[0].partition("#")[0]
        return "[[" + _rewrite_wikilink_inner(inner, _name_target(target, desired, after)) + "]]"
    if (
        raw.startswith(("./", "../", "/"))
        or raw.lower().endswith(links.NOTE_SUFFIXES)
    ):
        return _rewrite_href(raw, desired, post_rel, body=False)
    target = links.split_wikilink(raw)[0].partition("#")[0]
    return _rewrite_wikilink_inner(raw, _name_target(target, desired, after))


# ---------------------------------------------------------------------------
# Applying edits to one note's text
# ---------------------------------------------------------------------------


_TOP_KEY = re.compile(r"^[^\s#\-][^:]*:")


def _field_block(lines: list[str], field_name: str, yaml_note: bool) -> tuple[int, int] | None:
    """``[start, end)`` line indexes of a top-level field's block in frontmatter or a YAML note."""
    top = field_name.split(".", 1)[0].split("[", 1)[0]
    pat = re.compile(rf"^{re.escape(top)}\s*:")
    begin, stop = (0, len(lines)) if yaml_note else (1, len(lines))
    start = None
    for i in range(begin, stop):
        line = lines[i].rstrip("\r\n")
        if not yaml_note and line == "---":
            if start is not None:
                return start, i
            return None
        if start is None:
            if pat.match(line):
                start = i
        elif _TOP_KEY.match(line):
            return start, i
    return (start, stop) if start is not None else None


def _apply_edits(
    text: str, rel: str, edits: list[tuple[LinkSpan, str]]
) -> tuple[str, list[str]]:
    """Return ``(new_text, problems)``. Body edits replace exact columns; field
    edits replace the raw value inside the field's YAML block."""
    from apo_engine.note_format import is_yaml_note

    lines = text.splitlines(keepends=True)
    problems: list[str] = []
    by_line: dict[int, list[tuple[LinkSpan, str]]] = {}
    fields: dict[tuple[str, str], str] = {}
    for span, new in edits:
        if span.form == "field":
            fields[(span.field, span.raw)] = new
        else:
            by_line.setdefault(span.line_index, []).append((span, new))
    for idx, items in by_line.items():
        line = lines[idx]
        for span, new in sorted(items, key=lambda it: it[0].start, reverse=True):
            line = line[: span.start] + new + line[span.end :]
        lines[idx] = line
    yaml_note = is_yaml_note(rel)
    for (fname, raw), new in fields.items():
        block = _field_block(lines, fname, yaml_note)
        token = re.compile(rf"(?<![\w./\[-]){re.escape(raw)}(?![\w./\]-])")
        hits = 0
        if block is not None:
            for i in range(*block):
                lines[i], n = token.subn(lambda _m, new=new: new, lines[i])
                hits += n
        if hits == 0:
            problems.append(f"{rel}: could not find link field {fname!r} value {raw!r} to rewrite")
    return "".join(lines), problems


# ---------------------------------------------------------------------------
# The plan
# ---------------------------------------------------------------------------


@dataclass
class NoteEdit:
    path: str  # where the note lives before the move
    before: str
    after: str
    links: int


@dataclass
class MovePlan:
    edits: dict[str, NoteEdit] = field(default_factory=dict)  # keyed by pre-move path
    candidates: set[str] = field(default_factory=set)
    retargeted: list[dict[str, Any]] = field(default_factory=list)  # overwrite: links to the replaced note
    problems: list[str] = field(default_factory=list)
    foreign: list[dict[str, Any]] = field(default_factory=list)  # other vaults linking here
    scanned: str = "index"  # index | full

    @property
    def lock_paths(self) -> set[str]:
        return set(self.candidates)


def _keys_for(path: str, title: str | None) -> set[str]:
    k = links.link_key(path)
    out = {k, k.rsplit("/", 1)[-1]}
    if title:
        out.add(title)
    return out


def load_world(root: Path, *, reader: sqlite3.Connection | None) -> tuple[World, set[str], str]:
    """``(world, stale_paths, scan_mode)`` for the bound vault.

    Index rows whose mtime matches disk are trusted for titles; every other note
    is read. With no usable index every note is read (``full``).
    """
    from apo_engine.index_db import _iter_notes, _load_ignore

    indexed: dict[str, tuple[float, str | None]] = {}
    mode = "index"
    if reader is not None:
        try:
            for path, mtime, fm_json in reader.execute("SELECT path, mtime, frontmatter FROM files"):
                try:
                    fm = json.loads(fm_json) if fm_json else None
                except (ValueError, TypeError):
                    fm = None
                indexed[path] = (float(mtime or 0.0), _title_key(fm if isinstance(fm, dict) else None))
        except sqlite3.Error:
            indexed, mode = {}, "full"
    else:
        mode = "full"
    titles: dict[str, str | None] = {}
    stale: set[str] = set()
    root = root.resolve()
    for p in _iter_notes(root, _load_ignore()):
        rel = p.relative_to(root).as_posix()
        try:
            mtime = p.stat().st_mtime
        except OSError:
            continue
        row = indexed.get(rel)
        if row is not None and abs(row[0] - mtime) < 1e-6:
            titles[rel] = row[1]
            continue
        stale.add(rel)
        try:
            fm, _ = _parse(rel, p.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            fm = None
        titles[rel] = _title_key(fm)
    return World(titles), stale, mode


def index_referrers(reader: sqlite3.Connection | None, target: str, keys: set[str]) -> set[str] | None:
    """Notes the index says link to ``target`` or use one of ``keys``. None: no usable index."""
    if reader is None:
        return None
    ks = sorted(k for k in keys if k)
    kq = ",".join("?" * len(ks))
    try:
        cols = {row[1] for row in reader.execute("PRAGMA table_info(backlinks)")}
        if "target_path" in cols:
            sql = f"SELECT DISTINCT source FROM backlinks WHERE target_path = ? OR target_key IN ({kq}) OR target_stem IN ({kq})"
            params: list[Any] = [target, *ks, *ks]
        else:
            sql = f"SELECT DISTINCT source FROM backlinks WHERE target_key IN ({kq}) OR target_stem IN ({kq})"
            params = [*ks, *ks]
        return {r[0] for r in reader.execute(sql, params)}
    except sqlite3.Error:
        return None


def plan_move(
    root: Path,
    src: str,
    dst: str,
    *,
    reader: sqlite3.Connection | None,
    read_text: Any = None,
) -> MovePlan:
    """Plan the edits for moving ``src`` to ``dst`` (vault-relative paths)."""
    root = root.resolve()
    read_text = read_text or (lambda rel: (root / rel).read_text(encoding="utf-8"))
    world, stale, mode = load_world(root, reader=reader)
    if src not in world.titles:  # the note exists (move_note checked) but is unindexable/ignored
        world = World({**world.titles, src: None})
    after = world.after_move(src, dst)
    plan = MovePlan(scanned=mode)

    keys = _keys_for(src, world.titles.get(src)) | _keys_for(dst, world.titles.get(src))
    if dst in world.titles:
        keys |= _keys_for(dst, world.titles.get(dst))
    referrers = index_referrers(reader, src, keys)
    if referrers is None:
        plan.scanned = "full"
        candidates = set(world.titles)
    else:
        candidates = (referrers & set(world.titles)) | stale
        if dst in world.titles:  # links to a note overwrite=true replaces
            candidates |= index_referrers(reader, dst, set()) or set()
    candidates.add(src)
    plan.candidates = candidates

    for rel in sorted(candidates):
        if rel not in world.titles or (rel == dst and rel != src):
            continue  # the note overwrite=true replaces is discarded, not edited
        try:
            text = read_text(rel)
        except (OSError, UnicodeDecodeError):
            continue
        post_rel = dst if rel == src else rel
        pre = _spans(rel, text)
        if not pre:
            continue
        post = {_span_key(s): (lk, s) for lk, s in _spans(post_rel, text)}
        edits: list[tuple[LinkSpan, str]] = []
        expected: list[tuple[LinkSpan, str]] = []
        for link, span in pre:
            status, target = world.resolve(link)
            if status != "resolved" or target is None:
                continue
            desired = dst if target == src else target
            if target == dst and dst != src:  # overwrite=true replaced the note it named
                plan.retargeted.append({"path": post_rel, "line": link.line, "text": link.text, "was": target})
                continue
            got = post.get(_span_key(span))
            if got is None:
                continue  # not a link at the new location (folder link-field contract differs)
            new_link, new_span = got
            expected.append((new_span, desired))
            if after.resolve(new_link) == ("resolved", desired):
                continue
            if new_span.form == "field":
                new_text = _new_field_value(new_span.raw, desired, post_rel, after)
            elif new_span.form == "wikilink":
                line = text.splitlines()[new_span.line_index]
                inner = line[new_span.start : new_span.end]
                target_text = links.split_wikilink(inner)[0].partition("#")[0]
                new_text = _rewrite_wikilink_inner(inner, _name_target(target_text, desired, after))
            else:
                line = text.splitlines()[new_span.line_index]
                new_text = _rewrite_href(line[new_span.start : new_span.end], desired, post_rel, body=True)
            edits.append((new_span, new_text))
        if not edits:
            continue
        new_text, problems = _apply_edits(text, post_rel, edits)
        plan.problems.extend(problems)
        # Check the result: every link that resolved before resolves to its target now.
        check = _spans(post_rel, new_text)
        resolved_after = [after.resolve(lk) for lk, _ in check]
        want = sorted(d for _, d in expected)
        have = sorted(p for st, p in resolved_after if st == "resolved" and p in set(want))
        missing = [d for d in set(want) if want.count(d) > have.count(d)]
        if missing:
            plan.problems.append(
                f"{post_rel}: after rewriting, links to {', '.join(sorted(missing))} still do not resolve"
            )
            continue
        plan.edits[rel] = NoteEdit(path=rel, before=text, after=new_text, links=len(edits))
    return plan


def title_dangling(
    root: Path,
    rel: str,
    old_title: str,
    *,
    reader: sqlite3.Connection | None,
    read_text: Any = None,
) -> int:
    """In-vault links that reached ``rel`` by ``old_title`` and no longer resolve to it.

    Call after the retitle is on disk: the world is read as it is now, and the
    "before" world is the same with ``rel``'s old title. A bare name equal to the
    note's stem still resolves by stem, so it never counts.
    """
    root = root.resolve()
    read_text = read_text or (lambda r: (root / r).read_text(encoding="utf-8"))
    old_key = (old_title or "").strip().lower()
    if not old_key or old_key == links.link_key(rel).rsplit("/", 1)[-1]:
        return 0
    now, stale, _mode = load_world(root, reader=reader)
    if rel not in now.titles or now.titles.get(rel) == old_key:
        return 0
    before = World({**now.titles, rel: old_key})
    refs = index_referrers(reader, rel, {old_key})
    candidates = set(now.titles) if refs is None else (refs & set(now.titles)) | stale
    n = 0
    for c in sorted(candidates):
        try:
            text = read_text(c)
        except (OSError, UnicodeDecodeError):
            continue
        for link, _span in _spans(c, text):
            if before.resolve(link) == ("resolved", rel) and now.resolve(link) != ("resolved", rel):
                n += 1
    return n


def foreign_referrers(vault_name: str, src: str, title: str | None, *, limit: int = 20) -> list[dict[str, Any]]:
    """Links from other registered vaults to ``vault_name:src`` (reported, never rewritten)."""
    from apo_engine import vaults
    from apo_engine.index_db import reader_connect

    out: list[dict[str, Any]] = []
    keys = sorted(_keys_for(src, title))
    try:
        _default, bindings = vaults.load_bindings()
    except Exception:  # registry problems must not block a local move
        return out
    for name, b in bindings.items():
        if name == vault_name or not Path(b.index).exists():
            continue
        try:
            with vaults.bind(b):
                db = reader_connect()
                cols = {row[1] for row in db.execute("PRAGMA table_info(backlinks)")}
                if "target_vault" not in cols:
                    continue
                kq = ",".join("?" * len(keys))
                for source, line, text in db.execute(
                    f"SELECT source, line, text FROM backlinks WHERE target_vault = ? "
                    f"AND (target_key IN ({kq}) OR target_stem IN ({kq})) LIMIT ?",
                    [vault_name.lower(), *keys, *keys, limit],
                ):
                    out.append({"vault": name, "path": source, "line": line, "text": text})
        except (sqlite3.Error, OSError):
            continue
    return out[:limit]


__all__ = ["MovePlan", "NoteEdit", "World", "plan_move", "foreign_referrers", "load_world", "title_dangling"]

