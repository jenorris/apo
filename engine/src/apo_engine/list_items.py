"""Lists, dated lists, anchors and computed fields: the placement logic shared by
patch_note (add_item, insert_after), the write path (computed fields) and lint
(list.dated_order). Pure functions over a note's lines; 1-based line numbers.

Moved here from the vault CLI (cli/apo.py, 0.41.0) so every client gets one
implementation.
"""
from __future__ import annotations

import difflib
import json
import re


class ListItemError(ValueError):
    """A placement request that cannot be carried out; the message says why."""

    def __init__(self, message: str, code: str = "invalid_op"):
        super().__init__(message)
        self.code = code


_LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s")


def tighten_list(text: str) -> str:
    """A text that is only list items loses the blank lines between them.

    Small models often send `- a\n\n- b`, which makes a loose list. When every
    non-blank line is a list item the blank lines carry no meaning, so they go;
    any other text (paragraphs, nested continuation lines) is left as sent.
    """
    lines = [ln for ln in text.split("\n") if ln.strip()]
    if len(lines) > 1 and all(_LIST_ITEM_RE.match(ln) for ln in lines):
        return "\n".join(lines)
    return text


_HEADING_LINE_RE = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)[ \t#]*$")


_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


_TPL_FIELD_RE = re.compile(r"\{([A-Za-z_][\w-]*)((?:\|\w+(?::[^|{}]*)?)*)\}")


_TPL_OPT_RE = re.compile(r"\[([^\[\]]*)\]")


def _computed_spec(spec) -> dict:
    return {"template": spec} if isinstance(spec, str) else dict(spec)


def template_fields(template: str) -> list[str]:
    """The note fields a template reads (path builtins such as _stem excluded)."""
    return list(dict.fromkeys(m.group(1) for m in _TPL_FIELD_RE.finditer(template) if m.group(1) not in BUILTINS))


#: Path builtins a template may use: {_path} (vault-relative, no .md), {_stem}, {_dir}.
BUILTINS = ("_path", "_stem", "_dir")


def path_builtins(rel: str | None) -> dict:
    if not rel:
        return {}
    rel = rel.replace("\\", "/")
    no_ext = rel[:-3] if rel.endswith(".md") else rel
    return {"_path": no_ext, "_stem": no_ext.rsplit("/", 1)[-1],
            "_dir": no_ext.rsplit("/", 1)[0] if "/" in no_ext else ""}


def _tpl_value(v, filters: str | None) -> str:
    """Render a value through filters: |float (1 -> 1.0), |strip:PREFIX, |date (its first date, ISO)."""
    out = v
    for f in [x for x in (filters or "").split("|") if x]:
        name, _, arg = f.partition(":")
        if name == "float" and isinstance(out, (int, float)) and not isinstance(out, bool):
            t = f"{float(out):g}"
            out = t if any(c in t for c in ".en") else t + ".0"
        elif name == "strip":
            out = str(out)
            out = out[len(arg):] if out.startswith(arg) else out
        elif name == "date":
            d = item_date(str(out))
            out = _fmt_date(d) if d else ""
    if isinstance(out, list):
        return ", ".join(map(str, out))
    return str(out)


def _fmt_date(d: tuple) -> str:
    return f"{d[0]:04d}-{d[1]:02d}-{d[2]:02d}"


def render_template(template: str, fields: dict) -> str:
    """Fill {field} and {field|float}; a [...] part is kept only if every field in it has a value."""
    def empty(name):
        return fields.get(name) in (None, "", [])

    def opt(m):
        part = m.group(1)
        return "" if any(empty(m.group(1)) for m in _TPL_FIELD_RE.finditer(part)) else part

    t = _TPL_OPT_RE.sub(opt, template)
    return _TPL_FIELD_RE.sub(lambda m: "" if empty(m.group(1)) else _tpl_value(fields[m.group(1)], m.group(2)), t)


def coerce_field(name: str, value, ftype: str):
    if ftype == "number":
        if isinstance(value, bool):
            raise ListItemError(f"field '{name}' must be a number")
        try:
            n = float(value)
        except (TypeError, ValueError):
            raise ListItemError(f"field '{name}' must be a number, not {json.dumps(value)}") from None
        if n != n or n in (float("inf"), float("-inf")):
            raise ListItemError(f"field '{name}' must be a finite number")
        return int(n) if n.is_integer() and not (isinstance(value, str) and "." in value) else n
    if ftype == "text":
        return ", ".join(map(str, value)) if isinstance(value, list) else str(value)
    if ftype == "list":
        return value if isinstance(value, list) else [value]
    return value


def _squash(t: str) -> str:
    return " ".join(t.strip().lower().split())


def find_anchor_line(lines: list[str], anchor: str) -> int:
    """1-based number of the one line matching anchor: an exact line first, else a line containing it."""
    want = _squash(anchor or "")
    if not want:
        raise ListItemError("after is empty: copy the line the text should follow")
    bare = lambda ln: _squash(re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", ln).lstrip("#"))  # noqa: E731
    want_bare = bare(anchor)
    exact = [n for n, ln in enumerate(lines, 1) if _squash(ln) == want or bare(ln) == want_bare]
    if len(exact) == 1:
        return exact[0]
    hits = exact or [n for n, ln in enumerate(lines, 1) if want_bare and want_bare in bare(ln)]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        close = difflib.get_close_matches(want, [_squash(ln) for ln in lines if ln.strip()], n=2, cutoff=0.5)
        hint = "; closest: " + " / ".join(f"'{c}'" for c in close) if close else ""
        raise ListItemError(f"no line matches after='{anchor}'{hint}")
    shown = "; ".join(f"'{lines[n - 1].strip()}'" for n in hits[:4])
    raise ListItemError(f"after='{anchor}' matches {len(hits)} lines ({shown}): copy more of the line you mean")


_TABLE_RE = re.compile(r"^\s*\|")


_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")


def find_list_block(lines: list[str], start: int, end: int, stop_at_heading: bool = True):
    """The first list or table inside lines start..end (1-based, heading at start).

    Returns (kind, first_line, last_line, items, header): items is a list of
    line-lists (one per list item or table row); header is the table's
    header cells (tables only). None when the section has no list or table.
    """
    fence = None
    n = start + 1
    while n <= end:
        ln = lines[n - 1]
        m = _FENCE_RE.match(ln)
        if fence:
            if m and m.group(1)[0] == fence[0]:
                fence = None
            n += 1
            continue
        if m:
            fence = m.group(1)
            n += 1
            continue
        if stop_at_heading and _HEADING_LINE_RE.match(ln):
            return None  # a sub-section's list is not this section's
        if _TABLE_RE.match(ln) and n < end and _TABLE_SEP_RE.match(lines[n]):
            header = _cells(ln)
            first = n + 2
            last = first - 1
            rows = []
            while last + 1 <= end and _TABLE_RE.match(lines[last]):
                last += 1
                rows.append([lines[last - 1]])
            if not rows:  # header only: new rows go right under the separator
                return "table", first, first - 1, [], header
            return "table", first, last, rows, header
        if _LIST_ITEM_RE.match(ln) and len(ln) - len(ln.lstrip()) < 2:
            indent = len(ln) - len(ln.lstrip())
            items: list[list[str]] = []
            first = last = n
            while n <= end:
                cur = lines[n - 1]
                cur_indent = len(cur) - len(cur.lstrip())
                if _LIST_ITEM_RE.match(cur) and cur_indent == indent:
                    items.append([cur])
                elif cur.strip() and cur_indent > indent and items:
                    items[-1].append(cur)
                elif not cur.strip():
                    # A blank line continues the list only if another item follows.
                    j = n  # 0-based index of the line after this blank
                    while j < end and not lines[j].strip():
                        j += 1
                    if j < end and _LIST_ITEM_RE.match(lines[j]) \
                            and len(lines[j]) - len(lines[j].lstrip()) == indent:
                        n += 1
                        continue
                    break
                else:
                    break
                last = n
                n += 1
            return "list", first, last, items, None
        n += 1
    return None


def _cells(row: str) -> list[str]:
    r = row.strip()
    if r.startswith("|"):
        r = r[1:]
    if r.endswith("|") and not r.endswith("\\|"):
        r = r[:-1]
    return [c.strip() for c in re.split(r"(?<!\\)\|", r)]


def _as_table_row(item: str, header: list[str]) -> str:
    if "\n" in item.strip():
        raise ListItemError("a table row must be one line")
    cells = _cells(item)
    if len(cells) != len(header):
        raise ListItemError(f"the table has {len(header)} columns ({' | '.join(header)}); give the row as "
                       + " | ".join(f"<{h or '...'}>" for h in header))
    return "| " + " | ".join(cells) + " |"


_MARKER_RE = re.compile(r"^(\s*)([-*+]|\d+[.)])(\s+)")


def _marker_of(line: str) -> str:
    m = _MARKER_RE.match(line)
    return m.group(0) if m else "- "


def _as_list_item(item: str, marker: str) -> list[str]:
    body = item.strip("\n").split("\n")
    body[0] = _MARKER_RE.sub("", body[0], count=1).strip()
    pad = " " * len(marker)
    return [marker + body[0]] + [pad + ln.strip() if ln.strip() else "" for ln in body[1:]]


def _renumber(items: list[list[str]]) -> list[list[str]]:
    m0 = _MARKER_RE.match(items[0][0]) if items else None
    if not m0 or not m0.group(2)[0].isdigit():
        return items
    start, sep = int(m0.group(2)[:-1]), m0.group(2)[-1]
    out = []
    for i, it in enumerate(items):
        m = _MARKER_RE.match(it[0])
        out.append([f"{m.group(1)}{start + i}{sep}{m.group(3)}" + it[0][m.end():]] + it[1:] if m else it)
    return out


def renumber_list_at(lines: list[str], idx: int) -> list[str]:
    """Renumber the numbered list that contains lines[idx] (0-based)."""
    m = _MARKER_RE.match(lines[idx])
    if not m or not m.group(2)[0].isdigit():
        return lines
    indent = len(m.group(1))
    is_item = lambda ln: bool(_MARKER_RE.match(ln)) and len(ln) - len(ln.lstrip()) == indent  # noqa: E731
    inside = lambda ln: is_item(ln) or bool(ln.strip() and len(ln) - len(ln.lstrip()) > indent)  # noqa: E731
    lo = idx
    while lo > 0 and inside(lines[lo - 1]):
        lo -= 1
    hi = idx
    while hi + 1 < len(lines) and inside(lines[hi + 1]):
        hi += 1
    items: list[list[str]] = []
    for ln in lines[lo:hi + 1]:
        if is_item(ln) or not items:
            items.append([ln])
        else:
            items[-1].append(ln)
    flat = [ln for it in _renumber(items) for ln in it]
    return lines[:lo] + flat + lines[hi + 1:]


def _norm_item(t: str) -> str:
    t = _MARKER_RE.sub("", t.strip(), count=1)
    return _squash(t.strip("|").replace("|", " "))


_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


_ISO_DATE_RE = re.compile(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?:[T ](\d{1,2}):(\d{2}))?")


_MDY_RE = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b", re.I)


_DMY_RE = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,?\s+(\d{4})\b", re.I)


def item_date(text: str) -> tuple | None:
    """The first date in an item, as a sortable tuple, or None."""
    found = []
    m = _ISO_DATE_RE.search(text)
    if m:
        found.append((m.start(), (int(m[1]), int(m[2]), int(m[3]), int(m[4] or 0), int(m[5] or 0))))
    m = _MDY_RE.search(text)
    if m:
        found.append((m.start(), (int(m[3]), _MONTHS[m[1].lower()[:3]], int(m[2]), 0, 0)))
    m = _DMY_RE.search(text)
    if m:
        found.append((m.start(), (int(m[3]), _MONTHS[m[2].lower()[:3]], int(m[1]), 0, 0)))
    return min(found)[1] if found else None




_LIST_START_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s")

ORDERS = {"oldest_first": "oldest first", "newest_first": "newest first"}


def analyze_dates(texts: list[str]) -> tuple[str | None, list[int]]:
    """The order a list's dates run in, and the indexes of items that break it.

    Direction is the majority of neighbouring dated pairs, so one misplaced
    item is reported as a mistake instead of making the list "unordered".
    Returns (None, []) when fewer than two distinct dates exist or the
    pairs are evenly split.
    """
    dated = [(i, d) for i, d in ((i, item_date(t)) for i, t in enumerate(texts)) if d]
    pairs = list(zip(dated, dated[1:]))
    up = sum(1 for (_, a), (_, b) in pairs if a < b)
    down = sum(1 for (_, a), (_, b) in pairs if a > b)
    if up == down:
        return None, []
    order = "oldest_first" if up > down else "newest_first"
    # Out of place = not in the longest run of items already in that order.
    ds = [d for _, d in dated]
    ok = (lambda a, b: a <= b) if order == "oldest_first" else (lambda a, b: a >= b)
    best = [1] * len(ds)
    prev = [-1] * len(ds)
    for j in range(len(ds)):
        for i in range(j):
            if ok(ds[i], ds[j]) and best[i] + 1 > best[j]:
                best[j], prev[j] = best[i] + 1, i
    keep, j = set(), max(range(len(ds)), key=lambda k: best[k]) if ds else -1
    while j >= 0:
        keep.add(j)
        j = prev[j]
    bad = [dated[k][0] for k in range(len(ds)) if k not in keep]
    return order, bad


def place_item(existing: list[str], item: str, position: str,
               default_order: str = "oldest_first", default_source: str = "default") -> tuple[int, str]:
    """Index to insert item at among existing items, and why (for the caller to report)."""
    if position == "first":
        return 0, "first in the list, as asked."
    if position == "last":
        return len(existing), "last in the list, as asked."
    new = item_date(item)
    order, bad = analyze_dates(existing)
    flag = ""
    if bad:
        shown = "; ".join(f"'{existing[i].strip().splitlines()[0][:50]}'" for i in bad[:3])
        flag = f" WARNING: the list runs {ORDERS[order]} but these items are out of order: {shown}."
    if new is None:
        if order:
            return len(existing), (f"at the end. NOTE: the list is dated ({ORDERS[order]}) but the item has no "
                                   "date; give it a date like the others so it can be placed." + flag)
        return len(existing), "last in the list (it is not a dated list)."
    if not existing:
        return 0, "the list's first item."
    src = ""
    if order is None:
        order, src = default_order, f" (too few dates to tell; {ORDERS[default_order]} is the {default_source})"
    dates = [item_date(t) for t in existing]
    for i, d in enumerate(dates):
        if d is None or i in bad:
            continue
        if (order == "oldest_first" and d > new) or (order == "newest_first" and d <= new):
            nb = existing[i].strip().split("\n")[0][:60]
            return i, f"in date order, {ORDERS[order]}{src}: {_fmt_date(new)} goes before '{nb}'." + flag
    return len(existing), f"in date order, {ORDERS[order]}{src}: {_fmt_date(new)} goes last." + flag


def date_style(text: str) -> str | None:
    found = [(m.start(), k) for k, r in (("iso", _ISO_DATE_RE), ("mdy", _MDY_RE), ("dmy", _DMY_RE))
             for m in [r.search(text)] if m]
    return min(found)[1] if found else None


def match_date_style(existing: list[str], item: str) -> tuple[str, str]:
    """Rewrite the item's date as ISO when every dated item in the list uses ISO."""
    styles = [st for st in (date_style(t) for t in existing) if st]
    mine = date_style(item)
    if not styles or mine in (None, "iso") or any(st != "iso" for st in styles):
        return item, ""
    r = _MDY_RE if mine == "mdy" else _DMY_RE
    m = r.search(item)
    d = item_date(m.group(0))
    iso = _fmt_date(d)
    return item[:m.start()] + iso + item[m.end():], f" Its date '{m.group(0)}' was written as {iso} to match the list."


# --------------------------------------------------------------------------- engine entry points


def body_start(lines: list[str]) -> int:
    """0-based index of the first line after a leading frontmatter block."""
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() in ("---", "..."):
                return i + 1
    return 0


_DATE_HEADER_RE = re.compile(r"\b(date|dated|when|day|time|updated|created|logged)\b", re.I)


def table_date_col(header: list[str] | None) -> int:
    """The column a table is ordered by: the first header naming a date, else column 0."""
    for i, h in enumerate(header or []):
        if _DATE_HEADER_RE.search(h):
            return i
    return 0


def order_texts(kind: str, items: list[list[str]], header: list[str] | None) -> list[str]:
    """The text whose date orders each item: a list item's whole text, a table row's date cell."""
    if kind != "table":
        return ["\n".join(it) for it in items]
    col = table_date_col(header)
    out = []
    for it in items:
        cells = _cells(it[0])
        out.append(cells[col] if col < len(cells) else "")
    return out


def iter_lists(lines: list[str], lo: int, hi: int):
    """Every top-level list or table in lines lo..hi (1-based, inclusive)."""
    n = lo
    while n <= hi:
        blk = find_list_block(lines, n - 1, hi, stop_at_heading=False)
        if not blk:
            return
        yield blk
        first, last = blk[1], blk[2]
        n = max(last, first) + 1


def dated_lists(lines: list[str], lo: int = 1, hi: int | None = None,
                min_items: int = 3, min_share: float = 0.8) -> list[dict]:
    """Each dated list or table (most items dated): lines, kind, order, and the lines out of order.

    A table counts by its date column only, so incidental dates in other
    cells (a ports table noting "stopped 2026-10-09") do not make it a log.
    """
    hi = len(lines) if hi is None else hi
    out = []
    for kind, first, last, items, header in iter_lists(lines, lo, hi):
        texts = order_texts(kind, items, header)
        n_dated = sum(1 for t in texts if item_date(t))
        if n_dated < min_items or n_dated < min_share * len(texts):
            continue
        order, bad = analyze_dates(texts)
        if not order:
            continue
        starts, n = [], first
        for it in items:
            starts.append(n)
            n += len(it)
            while n <= last and not lines[n - 1].strip():
                n += 1
        out.append({"first": first, "last": last, "kind": kind, "order": order,
                    "out_of_order": [starts[i] for i in bad]})
    return out


def apply_add_item(lines: list[str], heading_line: int, section_end: int, item: str,
                   position: str = "auto", default_order: str = "oldest_first",
                   default_source: str = "default", heading: str = "") -> tuple[list[str], str]:
    """Add one item to the first list or table directly under a heading.

    heading_line and section_end are 1-based and inclusive. Returns the new
    lines and a sentence saying where the item went and why; lines are
    returned unchanged (with a NO CHANGE sentence) for a duplicate.
    """
    if position not in ("auto", "first", "last"):
        raise ListItemError("position must be auto, first or last")
    item = (item or "").strip("\n")
    if not item.strip():
        raise ListItemError("item is empty")
    label = f"'{heading}'" if heading else "the section"
    # The section's own body ends at its first sub-heading (engine sections own their sub-sections).
    fence = None
    for n in range(heading_line + 1, section_end + 1):
        ln = lines[n - 1]
        m = _FENCE_RE.match(ln)
        if fence:
            if m and m.group(1)[0] == fence[0]:
                fence = None
            continue
        if m:
            fence = m.group(1)
        elif _HEADING_LINE_RE.match(ln):
            section_end = n - 1
            break
    blk = find_list_block(lines, heading_line, section_end)
    if blk is None:
        new_item = _as_list_item(item, "- ")
        sec = lines[:section_end]
        while len(sec) > heading_line and not sec[-1].strip():
            sec.pop()
        rest = lines[section_end:]
        new = sec + _gap(sec[-1], new_item[0]) + new_item + _gap(new_item[-1], rest[0] if rest else None) + rest
        return new, f"started a list under {label} (it had none)."
    kind, first, last, items, header = blk
    texts = ["\n".join(it) for it in items]
    if kind == "table":
        fixed, restyled = match_date_style(order_texts(kind, items, header), _as_table_row(item, header))
        new_item = [fixed]
    else:
        new_item = _as_list_item(item, _marker_of(items[0][0]) if items else "- ")
        new_item[0], restyled = match_date_style(texts, new_item[0])
    if any(_norm_item(t) == _norm_item("\n".join(new_item)) for t in texts):
        return lines, f"NO CHANGE: that item is already in the {kind} under {label}."
    if kind == "table":
        k, why = place_item(order_texts(kind, items, header), order_texts(kind, [new_item], header)[0],
                            position, default_order, default_source)
    else:
        k, why = place_item(texts, "\n".join(new_item), position, default_order, default_source)
    items = items[:k] + [new_item] + items[k:]
    if kind == "list":
        items = _renumber(items)
    loose = kind == "list" and any(not ln.strip() for ln in lines[first - 1:last])
    region: list[str] = []
    for i, it in enumerate(items):
        if i and loose:
            region.append("")
        region += it
    new = lines[: first - 1] + region + lines[last:]
    return new, f"added to the {kind} under {label}, {why}{restyled}"


def apply_insert_after(
    lines: list[str], anchor: str, text: str, *, within: tuple[int, int] | None = None,
) -> tuple[list[str], str]:
    """Insert text after the one body line matching anchor; after a list item it becomes the next item.

    ``within``: 0-based ``[start, end)`` lines of one section, to look (and insert) only there.
    """
    block = tighten_list((text or "").strip("\n")).split("\n")
    if not "".join(block).strip():
        raise ListItemError("text is empty")
    off, end = within or (body_start(lines), len(lines))
    body = lines[off:end]
    n = find_anchor_line(body, anchor)  # 1-based within body
    anchor_line = body[n - 1]
    if _LIST_ITEM_RE.match(anchor_line):
        while n < len(body) and body[n].startswith((" ", "\t")) and body[n].strip() \
                and not _LIST_ITEM_RE.match(body[n]):
            n += 1
    as_item = bool(_LIST_ITEM_RE.match(anchor_line)) and len(block) == 1
    if as_item:
        block = _as_list_item(block[0], _marker_of(anchor_line))
    before, after = body[:n], body[n:]
    new = before + _gap(before[-1] if before else None, block[0]) + block \
        + _gap(block[-1], after[0] if after else lines[end] if end < len(lines) else None) + after
    if as_item:
        new = renumber_list_at(new, n)
    return lines[:off] + new + lines[end:], f"inserted after body line {n}" + (" as the next list item" if as_item else "")


def _gap(prev: str | None, nxt: str | None) -> list[str]:
    """One blank line where two blocks meet; none at an edge, beside a blank,
    or between two list items or two table rows."""
    if prev is None or nxt is None or not prev.strip() or not nxt.strip():
        return []
    if _LIST_ITEM_RE.match(prev) and _LIST_ITEM_RE.match(nxt):
        return []
    if prev.lstrip().startswith("|") and nxt.lstrip().startswith("|"):
        return []
    return [""]


def computed_values(fields: dict, computed: dict, rel: str | None = None) -> dict:
    """Each computed field's value from the note's fields (and its path, for the _path builtins)."""
    ctx = {**fields, **path_builtins(rel)}
    return {name: render_template(_computed_spec(spec)["template"], ctx) for name, spec in computed.items()}


def append_order_tip(lines: list[str], heading_line: int, body_end: int, text: str, position: str) -> str | None:
    """A tip when a plain append put a dated list item or table row out of order.

    ``heading_line`` is 0-based, ``body_end`` exclusive (a markdown_patch Section);
    ``lines`` is the note *before* the append. Fires only when the text is one list
    item (or table row) going into the section's last block, that block is a dated
    list running a known way, and the new date belongs at the other end. Prose,
    undated text and correctly placed items get nothing.
    """
    rows = [ln for ln in text.strip("\n").split("\n") if ln.strip()]
    if len(rows) != 1:
        return None
    row = rows[0]
    new_date = item_date(row)
    if new_date is None:
        return None
    blk = find_list_block(lines, heading_line + 1, body_end)
    if not blk:
        return None
    kind, first, last, items, header = blk
    if (kind == "table") != row.lstrip().startswith("|"):
        return None
    if kind != "table" and not _LIST_START_RE.match(row):
        return None
    tail = [ln for ln in lines[last:body_end] if ln.strip()]
    head = [ln for ln in lines[heading_line + 1:first - 1] if ln.strip()]
    if (position == "end" and tail) or (position == "start" and head):
        return None  # the text did not land in the list
    texts = order_texts(kind, items, header)
    order, _ = analyze_dates(texts)
    dates = [d for d in (item_date(t) for t in texts) if d]
    if order is None or not dates:
        return None
    edge = dates[-1] if position == "end" else dates[0]
    wrong = (order == "newest_first" and position == "end" and new_date > edge) or \
            (order == "oldest_first" and position == "start" and new_date > edge) or \
            (order == "newest_first" and position == "start" and new_date < edge) or \
            (order == "oldest_first" and position == "end" and new_date < edge)
    if not wrong:
        return None
    return (f"this section's {kind} runs {ORDERS[order]} and the item landed out of order; "
            "the add_item op (apo-local patch) places dated items in order")
