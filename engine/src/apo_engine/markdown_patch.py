"""Markdown patch engine — heading anchors, frontmatter ops, batch mutations."""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import Any

import yaml

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)$")


class PatchError(Exception):
    def __init__(self, code: str, message: str, suggestions: list[dict] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.suggestions = suggestions or []


@dataclass
class Section:
    level: int
    title: str
    heading_line: int
    body_start: int
    body_end: int
    # False when the heading was found only by its words ("log" -> "Render log"),
    # not by an exact title match. Destructive callers refuse such a match.
    exact: bool = True


@dataclass
class PatchResult:
    ok: bool
    content: str
    applied: int
    results: list[dict[str, Any]]
    error: dict[str, Any] | None = None
    suggestions: list[dict[str, Any]] = field(default_factory=list)
    lines_added: int = 0


def normalize_lines(content: str) -> list[str]:
    text = content.replace("\r\n", "\n").replace("\r", "\n")
    return text.split("\n")


def join_lines(lines: list[str], had_trailing_newline: bool) -> str:
    out = "\n".join(lines)
    if had_trailing_newline and (out == "" or not out.endswith("\n")):
        out += "\n"
    return out


def parse_sections(lines: list[str]) -> list[Section]:
    """Heading sections with hierarchical bodies (a ``##`` owns its nested ``###``).

    Delegates boundary detection to :mod:`apo_engine.markdown_sections` so patch
    spans match index/read spans. The preamble (level 0) is not returned here —
    section ops address named headings only.
    """
    from .markdown_sections import split_sections

    return [
        Section(
            level=span.level,
            title=span.title,
            heading_line=span.heading_line,
            body_start=span.body_start,
            body_end=span.body_end,
        )
        for span in split_sections(lines)
        if span.heading_line >= 0
    ]


def _normalize_heading(title: str) -> str:
    t = title.strip()
    if t.startswith("#"):
        t = _HEADING_RE.match(t)
        if t:
            return t.group(2).strip().lower()
        t = title.lstrip("#").strip()
    return t.lower()


def _heading_list(sections: list[Section], limit: int = 12) -> str:
    out = ", ".join(repr(s.title) for s in sections[:limit])
    if len(sections) > limit:
        out += f" … (+{len(sections) - limit} more; read_note mode=toc lists all)"
    return out


def has_subsections(lines: list[str], section: Section) -> bool:
    """True when a real heading (not a ``#`` line in fenced code) sits inside the section."""
    return any(section.heading_line < s.heading_line < section.body_end for s in parse_sections(lines))


def find_section(
    lines: list[str],
    heading: str | None,
    *,
    occurrence: int | None = None,
    level: int | None = None,
    exact_only: bool = False,
) -> Section:
    """Find the section for ``heading``.

    An exact title match wins. Failing that, one heading holding every word asked
    for is returned with ``exact=False`` — unless ``exact_only`` (destructive
    callers: replace_section, replace_text scope, table ops, computed mirrors),
    which refuse it with ``anchor_inexact`` and name the heading to re-send.
    """
    if not heading or heading.lower() in ("eof", "preamble"):
        raise PatchError(
            "anchor_not_found",
            f"heading anchor required (got {heading!r}); "
            "pass heading=\"Section title\", or leave heading out to add at the end of the note",
        )

    if level is None:
        # A caller writing "### Notes" is specifying depth 3 explicitly — that's the whole
        # point of the #-count. _normalize_heading strips it for text comparison, so without
        # this it's silently discarded: "### Notes" and "## Notes" become the same target and
        # match whichever occurs first in the document, regardless of which level was asked for.
        m = _HEADING_RE.match(heading.strip())
        if m:
            level = len(m.group(1))

    sections = parse_sections(lines)
    asked = heading  # the caller's string, for messages
    from .markdown_sections import BREADCRUMB_SEP

    if BREADCRUMB_SEP.strip() in heading:
        # A search hit's or history's heading ("Thread › Status"): the leaf section
        # whose enclosing sections carry the earlier titles. This is the server's own
        # output handed back, so a unique match is exact.
        parts = [_normalize_heading(p) for p in heading.split(BREADCRUMB_SEP.strip()) if p.strip()]
        leaf, trail = parts[-1], parts[:-1]

        def _ancestors(sec: Section) -> list[str]:
            return [_normalize_heading(a.title) for a in sections
                    if a.heading_line < sec.heading_line < a.body_end]

        def _has_trail(anc: list[str]) -> bool:
            it = iter(anc)
            return all(any(t == a for a in it) for t in trail)

        hits = [s for s in sections if _normalize_heading(s.title) == leaf and _has_trail(_ancestors(s))]
        full_chain = [s for s in hits if _ancestors(s) == trail]
        if len(full_chain) == 1:
            return full_chain[0]
        if len(hits) == 1:
            return hits[0]
        heading = parts[-1]  # resolve (and suggest) on the leaf alone
        level = None
    target = _normalize_heading(heading)
    matches = [s for s in sections if _normalize_heading(s.title) == target and (level is None or s.level == level)]
    if not matches:
        # One heading holding every word asked for: "log" finds "Render log", "logs" too.
        stem = lambda w: w[:-1] if len(w) > 3 and w.endswith("s") else w  # noqa: E731
        want = {stem(w) for w in target.split()}
        by_words = [s for s in sections if want and want <= {stem(w) for w in _normalize_heading(s.title).split()}
                    and (level is None or s.level == level)]
        if len(by_words) == 1:
            hit = by_words[0]
            if exact_only:
                exact_hint = f"{'#' * hit.level} {hit.title}"
                raise PatchError(
                    "anchor_inexact",
                    f"heading {heading!r} not found; did you mean {exact_hint!r}? "
                    "Re-send with that heading (this op replaces text, so it needs the exact heading). "
                    "The note's headings: " + _heading_list(sections),
                    [{"heading": exact_hint, "line": hit.heading_line + 1}],
                )
            matches = [
                Section(hit.level, hit.title, hit.heading_line, hit.body_start, hit.body_end, exact=False)
            ]
    if not matches:
        # get_close_matches returns best-first, so suggestions[0] is the actual best guess
        # (not just document order) — and de-duped, unlike running two overlapping matchers.
        close = difflib.get_close_matches(
            target, [_normalize_heading(s.title) for s in sections], n=3, cutoff=0.6
        )
        suggestions = []
        seen: set[str] = set()
        for c in close:
            if c in seen:
                continue
            for s in sections:
                if _normalize_heading(s.title) == c:
                    seen.add(c)
                    suggestions.append({"heading": f"{'#' * s.level} {s.title}", "line": s.heading_line + 1})
                    break
        msg = f"heading {heading!r} not found"
        if suggestions:
            msg += f" (did you mean {suggestions[0]['heading']}?)"
        if sections:
            msg += ". The note's headings: " + _heading_list(sections)
        raise PatchError("anchor_not_found", msg, suggestions)

    if occurrence is None:
        if len(matches) > 1:
            raise PatchError(
                "anchor_ambiguous",
                f"heading {asked!r} matches {len(matches)} sections: "
                + ", ".join(f"'{'#' * s.level} {s.title}' (line {s.heading_line + 1})" for s in matches)
                + "; re-send one with its #s, its breadcrumb ('Parent › Title'), or chunk_hash",
            )
        occurrence = 1
    if occurrence < 1 or occurrence > len(matches):
        raise PatchError(
            "anchor_ambiguous" if len(matches) > 1 else "anchor_not_found",
            f"heading {heading!r} occurrence {occurrence} not found ({len(matches)} match(es))",
        )
    return matches[occurrence - 1]


def section_from_chunk(lines: list[str], start_line: int, heading_level: int) -> Section:
    """Resolve section bounds from index chunk metadata (start_line is 1-based)."""
    if start_line < 1:
        start_line = 1
    idx = start_line - 1
    if idx >= len(lines):
        idx = max(0, len(lines) - 1)

    heading_line = idx
    level = heading_level
    title = ""

    if heading_level > 0:
        for i in range(idx, -1, -1):
            m = _HEADING_RE.match(lines[i])
            if m:
                lvl = len(m.group(1))
                if lvl <= heading_level:
                    heading_line = i
                    level = lvl
                    title = m.group(2).strip()
                    break
        body_start = heading_line + 1
        body_end = len(lines)
        for i in range(heading_line + 1, len(lines)):
            m = _HEADING_RE.match(lines[i])
            if m and len(m.group(1)) <= level:
                body_end = i
                break
    else:
        body_start = 0
        body_end = len(lines)
        for i, line in enumerate(lines):
            if _HEADING_RE.match(line):
                body_end = i
                break

    return Section(level=level, title=title, heading_line=heading_line, body_start=body_start, body_end=body_end)


def _frontmatter_bounds(lines: list[str]) -> tuple[int, int] | None:
    if not lines or lines[0].strip() != "---":
        return None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            return 0, i
    return None


def _dump_frontmatter_fence(fm: dict[str, Any]) -> list[str]:
    """Serialize a mapping as ``---`` / body / ``---`` fence lines (no trailing blank).

    Round-trip emit: comments and formatting on a mapping loaded by
    :func:`_load_frontmatter_mapping` survive the fence rewrite.
    """
    from apo_engine import yaml_rt

    body = yaml_rt.dump(fm).rstrip("\n")
    if not body:
        return ["---", "---"]
    return ["---", *body.split("\n"), "---"]


def _load_frontmatter_mapping(lines: list[str]) -> tuple[dict[str, Any], int, int] | None:
    """Parse FM fence → (mapping, start_idx, end_idx of closing ---).

    Round-trip parse first so a later ``_dump_frontmatter_fence`` can re-emit the
    block with its comments; unparseable-by-ruamel blocks fall back to the
    tolerant PyYAML loader (and still raise ``invalid_frontmatter`` if broken).
    """
    from apo_engine import yaml_rt
    from apo_engine.note_format import _TolerantLoader

    bounds = _frontmatter_bounds(lines)
    if bounds is None:
        return None
    start, end = bounds
    text = "\n".join(lines[start + 1 : end])
    rt = yaml_rt.load(text)
    if rt is not None:
        return rt, start, end
    try:
        data = yaml.load(text, Loader=_TolerantLoader) if text.strip() else {}
    except (yaml.YAMLError, ValueError, OverflowError) as e:
        raise PatchError(
            "invalid_frontmatter",
            f"cannot parse YAML frontmatter: {e}",
        ) from e
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise PatchError(
            "invalid_frontmatter",
            "YAML frontmatter must be a mapping (object)",
        )
    return data, start, end


def _set_field_lines(lines: list[str], field: str, value: Any) -> list[str]:
    """Set a (possibly nested) frontmatter field via parse → mutate → dump.

    Accepts structured ``value`` (list/dict). Multi-line keys like ``todos:`` are
    replaced as a whole subtree — no orphaned continuation lines.

    String scalars are kept as strings (not YAML-coerced) so ISO timestamps and
    intentional string dates survive round-trip; pass native list/dict for structure.
    """
    from apo_engine.fm_path import FmPathError, set_at_path

    # Preserve str scalars; structured values (list/dict/bool/int) pass through.
    coerced = value if not isinstance(value, str) else value

    loaded = _load_frontmatter_mapping(lines)
    if loaded is None:
        fm: dict[str, Any] = {}
        try:
            set_at_path(fm, field, coerced)
        except FmPathError as e:
            raise PatchError(e.code, e.message) from e
        return _dump_frontmatter_fence(fm) + [""] + lines

    fm, _start, end = loaded
    coerced = _keep_type(fm, field, coerced)
    try:
        set_at_path(fm, field, coerced)
    except FmPathError as e:
        raise PatchError(e.code, e.message) from e
    return _dump_frontmatter_fence(fm) + lines[end + 1 :]


def _keep_type(fm: dict[str, Any], field: str, value: Any) -> Any:
    """A numeric/bool string replacing a number/bool keeps the field's type ("6" over 6 → 6)."""
    if not isinstance(value, str):
        return value
    from apo_engine.fm_path import FmPathError, get_at_path

    try:
        old = get_at_path(fm, field)
    except (FmPathError, KeyError, IndexError, TypeError):
        return value
    v = value.strip()
    if isinstance(old, bool):
        return {"true": True, "false": False}.get(v.lower(), value)
    if isinstance(old, int):
        return int(v) if re.fullmatch(r"[-+]?\d+", v) else value
    if isinstance(old, float):
        try:
            return float(v)
        except ValueError:
            return value
    return value


def _delete_field_lines(lines: list[str], field: str) -> list[str]:
    """Delete a (possibly nested) frontmatter field via parse → mutate → dump."""
    from apo_engine.fm_path import FmPathError, delete_at_path

    loaded = _load_frontmatter_mapping(lines)
    if loaded is None:
        raise PatchError(
            "invalid_frontmatter",
            "no YAML frontmatter block found; use set_field to create --- fields, "
            "or write_note with a frontmatter stub",
        )
    fm, _start, end = loaded
    try:
        delete_at_path(fm, field)
    except FmPathError as e:
        raise PatchError(e.code, e.message) from e
    return _dump_frontmatter_fence(fm) + lines[end + 1 :]


def _insert_text_lines(existing: list[str], insert_lines: list[str], at: int) -> tuple[list[str], int]:
    if not insert_lines:
        return existing, 0
    before = existing[:at]
    after = existing[at:]
    merged = before + insert_lines + after
    return merged, len(insert_lines)


_JOINABLE_RE = re.compile(r"^\s*(?:[-*+]\s|\d+[.)]\s|\|)")


def _block_gap(prev: str | None, nxt: str | None) -> list[str]:
    """Blank line to put between two adjacent lines of a section edit, if any.

    One blank line separates blocks. None goes at a section edge (no neighbour),
    next to an existing blank line, or between two list items or two table rows,
    which would split the list or table.
    """
    if prev is None or nxt is None or not prev.strip() or not nxt.strip():
        return []
    if _JOINABLE_RE.match(prev) and _JOINABLE_RE.match(nxt) and (prev.lstrip()[0] == "|") == (nxt.lstrip()[0] == "|"):
        return []
    return [""]


def _trim_blank_edges(block: list[str]) -> list[str]:
    start, end = 0, len(block)
    while start < end and not block[start].strip():
        start += 1
    while end > start and not block[end - 1].strip():
        end -= 1
    return block[start:end]


def _splice_block(lines: list[str], block: list[str], at: int) -> list[str]:
    """Insert ``block`` at ``at`` with one blank line on each side where blocks meet."""
    before, after = lines[:at], lines[at:]
    return (
        before
        + _block_gap(before[-1] if before else None, block[0])
        + block
        + _block_gap(block[-1], after[0] if after else None)
        + after
    )


def _strip_leading_anchor_heading(insert_lines: list[str], section_title: str) -> list[str]:
    """Drop a leading markdown heading that repeats the section anchor.

    MCP clients often pass ``heading="## Session log"`` *and* put the same
    heading at the start of ``text``. Without this, append_note writes a
    duplicate ``## Session log`` into the section body.
    """
    if not insert_lines or not section_title:
        return insert_lines
    i = 0
    while i < len(insert_lines) and insert_lines[i].strip() == "":
        i += 1
    if i >= len(insert_lines):
        return insert_lines
    m = _HEADING_RE.match(insert_lines[i])
    if not m:
        return insert_lines
    if _normalize_heading(m.group(2)) != _normalize_heading(section_title):
        return insert_lines
    i += 1
    while i < len(insert_lines) and insert_lines[i].strip() == "":
        i += 1
    return insert_lines[i:]


def apply_append(
    lines: list[str],
    text: str,
    *,
    heading: str | None = None,
    section: Section | None = None,
    position: str = "end",
) -> tuple[list[str], str]:
    # str.split("\n") on a "\n"-terminated string already yields a trailing "" element,
    # so insert_lines is correctly shaped for either case without further adjustment.
    from .list_items import tighten_list

    insert_lines = tighten_list(text.replace("\r\n", "\n").replace("\r", "\n")).split("\n")

    if section is None and heading:
        section = find_section(lines, heading)

    if section is None:
        # Bare position=start (no heading) → document body start after FM.
        # Bare position=end keeps EOF. Headed position=start uses section.body_start below.
        if position == "start":
            bounds = _frontmatter_bounds(lines)
            at = (bounds[1] + 1) if bounds else 0
            while at < len(lines) and not lines[at].strip():
                at += 1
            block = _trim_blank_edges(insert_lines)
            merged = _splice_block(lines, block, at) if block else lines
            return merged, f"appended {len(block)} line(s) at document start"
        at = len(lines)
        if lines and lines[-1] != "":
            insert_lines = (["\n"] if lines[-1].strip() else []) + insert_lines
        merged, n = _insert_text_lines(lines, insert_lines, at)
        opened = _opened_heading(insert_lines, 0)
        return merged, (f"added section {opened} at EOF ({n} line(s))" if opened else f"appended {n} line(s) at EOF")

    block = _trim_blank_edges(_strip_leading_anchor_heading(insert_lines, section.title))
    label = f"{'#' * section.level} {section.title}" if section.title else "EOF"
    if not block:
        return lines, f"appended 0 line(s) under {label} ({position})"

    # Land inside the body, not in the blank lines that pad it: after the blank
    # under the heading (start), or before the blank above the next heading (end).
    # _splice_block then puts one blank line wherever two blocks meet.
    if position == "end" and not section.exact and has_subsections(lines, section):
        hint = f"{'#' * section.level} {section.title}"
        raise PatchError(
            "anchor_inexact",
            f"heading {heading!r} not found; did you mean {hint!r}? It holds sub-sections, "
            "so an append would land after the last one. Re-send with the exact heading of the "
            "section you mean.",
            [{"heading": hint, "line": section.heading_line + 1}],
        )
    if position == "start":
        at = section.body_start
        while at < section.body_end and not lines[at].strip():
            at += 1
    else:
        at = section.body_end
        while at > section.body_start and not lines[at - 1].strip():
            at -= 1

    merged = _splice_block(lines, block, at)
    # Text that opens its own sibling or parent heading is not "under" the anchor: say where it landed.
    opened = _opened_heading(block, section.level)
    if opened:
        if position == "end":
            return merged, f"added section {opened} after {label} ({len(block)} line(s))"
        return merged, (f"added section {opened} right below the heading {label}; "
                        f"the old body of {label} now sits under {opened} ({len(block)} line(s))")
    return merged, f"appended {len(block)} line(s) under {label} ({position})"


def _opened_heading(block: list[str], level: int) -> str:
    """First non-blank line of ``block`` if it is an ATX heading at ``level`` or above (0 = any)."""
    first = next((ln.strip() for ln in block if ln.strip()), "")
    m = re.match(r"^(#{1,6})\s+\S", first)
    return first if m and (level == 0 or len(m.group(1)) <= level) else ""


def _frontmatter_line_count(lines: list[str]) -> int:
    """Lines a leading ``---`` frontmatter block occupies (0 when none)."""
    if not lines or lines[0].strip() != "---":
        return 0
    for i in range(1, len(lines)):
        if lines[i].strip() in ("---", "..."):
            return i + 1
    return 0


def apply_replace_text(
    lines: list[str],
    find: str,
    replace: str,
    *,
    count: int | str = 1,
    scope_heading: str | None = None,
    body_only: bool = True,
) -> tuple[list[str], str]:
    """Replace ``find`` exactly ``count`` times (``"all"``: every occurrence).

    Scoped to a section with ``scope_heading``; otherwise the note body, or the
    whole file (frontmatter included) with ``body_only=False``.
    """
    if find == "":
        raise PatchError("invalid_op", "replace_text requires a non-empty find")
    if count != "all" and (not isinstance(count, int) or count < 1):
        raise PatchError(
            "invalid_op",
            f"replace_text count must be >= 1 or \"all\" (got {count!r}); "
            "a number is the exact count of replacements",
        )
    preview = find if len(find) <= 80 else find[:77] + "..."
    if scope_heading:
        section = find_section(lines, scope_heading, exact_only=True)
        lo, hi, where = section.body_start, section.body_end, f"section {scope_heading!r}"
    else:
        lo = _frontmatter_line_count(lines) if body_only else 0
        hi, where = len(lines), ("note body" if body_only else "note")
    segment = "\n".join(lines[lo:hi])
    occurrences = segment.count(find)
    if not occurrences:
        if not scope_heading and body_only and find in "\n".join(lines[:lo]):
            raise PatchError("match_not_found", f"text is only in the frontmatter (find={preview!r}): "
                             "use set_field, or body_only=false to replace it there")
        hint = "read_note(path, heading=…)" if scope_heading else "read_note"
        raise PatchError("match_not_found", f"text not found in {where} (find={preview!r}); re-read with {hint} and retry")
    n = occurrences if count == "all" else count
    if n > occurrences:
        raise PatchError("match_not_found", f"expected {n} replacement(s), found {occurrences} in {where}")
    new_lines = segment.replace(find, replace, n).split("\n")
    merged = lines[:lo] + new_lines + lines[hi:]
    detail = f"replaced {n} occurrence(s)" + (f" in {scope_heading!r}" if scope_heading else "")
    return merged, detail


def apply_replace_section(lines: list[str], heading: str, text: str) -> tuple[list[str], str]:
    from .list_items import tighten_list

    text = tighten_list(text)
    section = find_section(lines, heading, exact_only=True)
    new_body = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    new_body = _trim_blank_edges(_strip_leading_anchor_heading(new_body, section.title))
    if not new_body:
        merged = lines[: section.body_start] + lines[section.body_end :]
    else:
        # One blank line under the heading, and one above the next heading if any.
        merged = _splice_block(lines[: section.body_start] + lines[section.body_end :], new_body, section.body_start)
    return merged, f"replaced body under {'#' * section.level} {section.title}"


def _scope_heading_from_op(op: dict[str, Any]) -> str | None:
    """Resolve scope heading from ``scope.heading`` or top-level ``heading`` alias."""
    scope = op.get("scope") or {}
    scope_h = scope.get("heading") if isinstance(scope, dict) else None
    top = op.get("heading")
    if top is not None and scope_h is not None and str(top) != str(scope_h):
        raise PatchError(
            "invalid_op",
            f"conflicting heading and scope.heading: {top!r} vs {scope_h!r}",
        )
    if scope_h is not None:
        return str(scope_h)
    if top is not None:
        return str(top)
    return None


def _target_heading_from_op(op: dict[str, Any]) -> str | None:
    """The section an op names (``heading``)."""
    heading = op.get("heading")
    return str(heading) if heading is not None else None


def apply_op(lines: list[str], op: dict[str, Any]) -> tuple[list[str], str]:
    kind = op.get("op")
    if kind == "set_field":
        field = op.get("field")
        if not field:
            raise PatchError(
                "invalid_op",
                "set_field requires field (op uses field/value — not key/old/new)",
            )
        merged = _set_field_lines(lines, str(field), op.get("value", ""))
        return merged, f"set frontmatter field {field!r}"
    if kind == "delete_field":
        field = op.get("field")
        if not field:
            raise PatchError("invalid_op", "delete_field requires field")
        merged = _delete_field_lines(lines, str(field))
        return merged, f"deleted frontmatter field {field!r}"
    if kind == "replace_text":
        find = op.get("find")
        if find is None:
            raise PatchError(
                "invalid_op",
                "replace_text requires find (use find/replace — not old/new)",
            )
        return apply_replace_text(
            lines,
            str(find),
            str(op.get("replace", "")),
            count=op.get("count", 1) if op.get("count", 1) == "all" else int(op.get("count", 1)),
            scope_heading=_scope_heading_from_op(op),
            body_only=op.get("body_only") is not False,
        )
    if kind == "replace_section":
        heading = _target_heading_from_op(op)
        if not heading:
            raise PatchError(
                "invalid_op",
                "replace_section requires heading (section title)",
            )
        return apply_replace_section(lines, heading, str(op.get("text", "")))
    if kind in ("add_item", "insert_after"):
        from .list_items import ListItemError, apply_add_item, apply_insert_after

        try:
            if kind == "insert_after":
                within = None
                if op.get("heading"):
                    sec = find_section(lines, str(op["heading"]), exact_only=True)
                    within = (sec.body_start, sec.body_end)
                return apply_insert_after(lines, str(op.get("after") or ""), str(op.get("text") or ""), within=within)
            heading = _target_heading_from_op(op)
            if not heading:
                raise PatchError("invalid_op", "add_item requires heading (the section the list is in)")
            sec = find_section(lines, heading)
            return apply_add_item(
                lines, sec.heading_line + 1, sec.body_end, str(op.get("item") or ""),
                position=str(op.get("position") or "auto"),
                default_order=str(op.get("_default_order") or "oldest_first"),
                default_source=str(op.get("_default_source") or "default"),
                heading=sec.title,
            )
        except ListItemError as e:
            raise PatchError(e.code, str(e)) from e
    raise PatchError(
        "invalid_op",
        f"unknown op {kind!r}; allowed: set_field, delete_field, replace_text, "
        "replace_section, add_item, insert_after (add prose with append)",
    )


def _inexact_resolution(lines: list[str], op: dict[str, Any]) -> str | None:
    """``'## Title'`` when an additive op's heading matched only by its words."""
    if op.get("op") != "add_item" or op.get("_section"):
        return None
    try:
        heading = _target_heading_from_op(op)
        if not heading:
            return None
        sec = find_section(lines, heading)
    except PatchError:
        return None  # apply_op raises the real error
    return None if sec.exact else f"{'#' * sec.level} {sec.title}"



def _mark_rolled_back(results: list[dict[str, Any]]) -> None:
    """Strict failure: ops that had applied were undone with the rest."""
    for r in results:
        if r.get("status") == "ok":
            r["status"] = "rolled_back"

def apply_patch(content: str, ops: list[dict[str, Any]], *, strict: bool = False) -> PatchResult:
    had_nl = content.endswith("\n")
    lines = normalize_lines(content)
    original = content
    results: list[dict[str, Any]] = []
    applied = 0
    lines_added = 0
    all_suggestions: list[dict[str, Any]] = []

    for i, op in enumerate(ops):
        try:
            before_len = len(lines)
            resolved = _inexact_resolution(lines, op)
            lines, detail = apply_op(lines, op)
            added = max(0, len(lines) - before_len)
            if op.get("op") in ("add_item", "insert_after"):
                lines_added += added
            row: dict[str, Any] = {"op_index": i, "op": op.get("op"), "status": "ok", "detail": detail}
            if resolved:
                row["resolved_heading"] = resolved
                row["detail"] = f"{detail} (heading {_target_heading_from_op(op)!r} matched {resolved!r} by its words)"
            results.append(row)
            applied += 1
        except PatchError as e:
            results.append({"op_index": i, "op": op.get("op"), "status": "error", "code": e.code, "message": e.message})
            all_suggestions.extend(e.suggestions)
            if strict:
                _mark_rolled_back(results)
                return PatchResult(
                    ok=False,
                    content=original,
                    applied=0,
                    results=results,
                    error={"op_index": i, "code": e.code, "message": e.message},
                    suggestions=all_suggestions,
                )

    if applied == 0 and any(r["status"] == "error" for r in results):
        return PatchResult(
            ok=False,
            content=original,
            applied=0,
            results=results,
            error=next(({"op_index": r["op_index"], "code": r["code"], "message": r["message"]} for r in results if r["status"] == "error"), None),
            suggestions=all_suggestions,
        )

    new_content = join_lines(lines, had_nl)
    failed = sum(1 for r in results if r.get("status") == "error")
    return PatchResult(
        ok=failed == 0,
        content=new_content if (applied > 0 or failed == 0) else original,
        applied=applied,
        results=results,
        suggestions=all_suggestions,
        lines_added=lines_added,
        error=(
            next(
                (
                    {"op_index": r["op_index"], "code": r["code"], "message": r["message"]}
                    for r in results
                    if r["status"] == "error"
                ),
                None,
            )
            if failed
            else None
        ),
    )


def minimal_note_stub(path_hint: str) -> str:
    from apo_engine.note_format import dump_yaml_document, is_yaml_note

    stem = path_hint.rsplit("/", 1)[-1]
    for suf in (".md", ".yaml", ".yml"):
        if stem.lower().endswith(suf):
            stem = stem[: -len(suf)]
            break
    title = stem.replace("-", " ").title()
    if is_yaml_note(path_hint):
        return dump_yaml_document({"title": title})
    return f"---\ntitle: \"{title}\"\n---\n\n"
