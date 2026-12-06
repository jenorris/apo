#!/usr/bin/env python3
"""apo: the vault CLI. A small, vault-scoped prose toolset over the Apo engine.

Five operations (search, read, insert, replace, rewrite) with flat arguments a
person or a small local model can drive. There is no whole-note overwrite, no
move, no delete, no frontmatter or admin surface: that is `apo-engine`.

Which vault: --vault, else $APO_VAULT, else the registered vault whose root
contains the current directory (the way git finds its repo). Otherwise it
refuses; it never falls back to the server's default vault. `apo vault` shows
which one it picked and why. Paths resolve from the current directory.

Two front ends share one core:

  CLI   apo <op> ...
  MCP   apo mcp [--vault V] --write-prefix P [--read-prefix P ...]
        stdio MCP server pinned to one vault, writes confined to the given
        folder prefixes (for omp and other agent harnesses).

Every write reads the note first, passes its mtime as expected_mtime (so a
concurrent edit fails instead of being clobbered), reads it again, and returns
the actual body diff, or says plainly that nothing changed.

Talks to the running apo-engine MCP server through the Go client
(`apo-remote call <tool>`, built by `just client-install`). Stdlib only.

Naming: `apo` = this vault CLI; `apo-engine` = admin/index ops plus raw MCP
access (`apo-engine call|tools`); `apo-local` / `apo-mcp` unchanged.
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import posixpath
import re
import subprocess
import sys
from dataclasses import dataclass, field

# Never "apo": that is this program, and calling it would recurse.
APO_BIN = os.environ.get("APO_REMOTE_BIN", "apo-remote")
DIFF_MAX_CHARS = 4000
VERSION = "0.40.2"
REMOTE_VERBS = ("call", "tools")


class ApoError(Exception):
    """A failure to report back to the caller as a plain message."""


# --------------------------------------------------------------------------- engine


def apo_call(tool: str, args: dict) -> dict:
    try:
        proc = subprocess.run(
            [APO_BIN, "call", tool, "--args", json.dumps(args)],
            capture_output=True, text=True, timeout=120,
        )
    except FileNotFoundError as e:
        raise ApoError(f"{APO_BIN} not found — build it with `just client-install` in the Apo repo") from e
    except subprocess.TimeoutExpired as e:
        raise ApoError(f"apo {tool} timed out") from e
    out = proc.stdout.strip()
    if proc.returncode != 0 and not out:
        raise ApoError(f"apo {tool} failed: {proc.stderr.strip()[:500]}")
    try:
        data = json.loads(out)
    except json.JSONDecodeError as e:
        raise ApoError(f"apo {tool}: unreadable response: {out[:300]}") from e
    if isinstance(data, str):  # engine validation errors come back as a bare string
        raise ApoError(data)
    if not data.get("ok", False):
        raise ApoError(data.get("message") or data.get("error") or json.dumps(data)[:500])
    return data


def vault_roots() -> dict[str, str]:
    data = apo_call("vault", {"request": {"action": "list"}})
    return {vid: v["root"] for vid, v in data["vaults"].items() if v.get("root")}


# --------------------------------------------------------------------------- scope


def _norm_prefix(p: str) -> str:
    p = p.strip().strip("/")
    return "" if p in ("", ".") else p + "/"


@dataclass
class Scope:
    vault: str
    write_prefixes: list[str] = field(default_factory=lambda: [""])
    read_prefixes: list[str] = field(default_factory=lambda: [""])
    locked_fields: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.write_prefixes = [_norm_prefix(p) for p in self.write_prefixes]
        self.read_prefixes = [_norm_prefix(p) for p in self.read_prefixes]

    def rel(self, path: str) -> str:
        """Vault-relative path from model/user input; refuses escapes and other vaults."""
        p = (path or "").strip()
        if not p:
            raise ApoError("path is required")
        if ":" in p.split("/", 1)[0]:
            vid, p = p.split(":", 1)
            if vid != self.vault:
                raise ApoError(f"only vault '{self.vault}' is available here, not '{vid}'")
        p = posixpath.normpath(p.lstrip("/"))
        if p == "." or p.startswith("../") or p == "..":
            raise ApoError(f"path '{path}' is outside the vault")
        return p

    def check_read(self, rel: str) -> None:
        if not any(rel.startswith(px) or px == "" for px in self.read_prefixes):
            raise ApoError(f"'{rel}' is outside the readable folders: {self.describe(self.read_prefixes)}")

    def check_write(self, rel: str) -> None:
        if not rel.endswith(".md"):
            raise ApoError(f"'{rel}' is not a markdown note (.md)")
        if not any(rel.startswith(px) or px == "" for px in self.write_prefixes):
            raise ApoError(f"'{rel}' is outside the writable folders: {self.describe(self.write_prefixes)}")

    @staticmethod
    def describe(prefixes: list[str]) -> str:
        return ", ".join(px or "(whole vault)" for px in prefixes)


# --------------------------------------------------------------------------- core ops


class Ops:
    def __init__(self, scope: Scope, guard_lines: bool = False):
        self.s = scope
        # guard_lines (MCP): line edits need a read of the note's current state,
        # so a model never edits by stale line numbers. Off for people at a shell.
        self.guard_lines = guard_lines
        self.seen: dict[str, float | None] = {}

    def _body_lines(self, rel: str) -> tuple[str, list[str], float | None]:
        raw, mtime = self._raw(rel)
        if raw is None:
            raise ApoError(f"note not found: {rel}")
        fm, body = split_frontmatter(raw)
        # Blank lines before the first content belong with the frontmatter, so
        # line 1 is the note's first real line.
        stripped = body.lstrip("\n")
        fm, body = fm + body[: len(body) - len(stripped)], stripped
        lines = body.split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        return fm, lines, mtime

    def _check_seen(self, rel: str, mtime: float | None) -> None:
        if self.guard_lines and self.seen.get(rel) != mtime:
            raise ApoError(f"read {rel} first (it is new to you or changed since you read it), "
                           "then use the line numbers from that read")

    def _write_lines(self, rel: str, fm: str, lines: list[str], what: str, same_count: bool) -> str:
        out = self._write(rel, "write_note", {"content": fm + "\n".join(lines) + "\n"}, what)
        if same_count:
            # Line numbers did not move: keep the model's view valid, and show it.
            _, mtime = self._raw(rel)
            self.seen[rel] = mtime
        else:
            self.seen.pop(rel, None)
            out += "\nLine numbers have changed: read the note again before another line edit."
        return out

    # -- helpers
    def _raw(self, rel: str) -> tuple[str, float] | tuple[None, None]:
        try:
            d = apo_call("read_note", {"vault": self.s.vault, "path": rel, "raw": True})
        except ApoError as e:
            if "not found" in str(e).lower() or "no such" in str(e).lower():
                return None, None
            raise
        return d["content"], d.get("mtime")

    def _write(self, rel: str, tool: str, args: dict, what: str, allow_create: bool = False) -> str:
        self.s.check_write(rel)
        before, mtime = self._raw(rel)
        if before is None and not allow_create:
            raise ApoError(f"note '{rel}' does not exist")
        args = {"vault": self.s.vault, "path": rel, **args}
        if mtime is not None:
            args["expected_mtime"] = mtime
        try:
            apo_call(tool, args)
        except ApoError as e:
            if "stale" in str(e).lower():
                raise ApoError(f"'{rel}' changed since it was read; read it again and retry") from e
            raise
        after, _ = self._raw(rel)
        return render_diff(rel, before or "", after or "", what)

    # -- the five operations
    def search(self, query: str, folder: str | None = None, limit: int = 5) -> str:
        args: dict = {"vault": self.s.vault, "query": query, "limit": max(1, min(int(limit or 5), 15)),
                      "snippet_chars": 300}
        if folder:
            f = self.s.rel(folder)
            self.s.check_read(f + "/")
            args["folder"] = f
        elif self.s.read_prefixes != [""]:
            args["folders"] = [px.rstrip("/") for px in self.s.read_prefixes]
        hits = apo_call("search_notes", args).get("results", [])
        if not hits:
            return "No matches."
        lines = []
        for h in hits:
            head = f" › {h['heading']}" if h.get("heading") else ""
            snip = " ".join((h.get("content") or "").split())
            lines.append(f"- {h['source']}{head}\n  {snip}")
        return "\n".join(lines)

    def read(self, path: str, heading: str | None = None, outline: bool = False,
             numbered: bool = False) -> str:
        rel = self.s.rel(path)
        self.s.check_read(rel)
        if numbered and not outline:
            return self._read_numbered(rel, heading)
        if outline:
            d = apo_call("read_note", {"vault": self.s.vault, "path": rel, "mode": "toc"})
            # The engine's toc also lists tables/rows (level 0); an outline is headings only.
            toc = [t for t in d.get("toc", []) if t.get("level", 0) >= 1 and t.get("chunk_kind", "section") == "section"]
            if not toc:
                return f"{rel}: no headings"
            return f"{rel} headings:\n" + "\n".join(f"{'  ' * (t['level'] - 1)}{'#' * t['level']} {t['title']}" for t in toc)
        args = {"vault": self.s.vault, "path": rel, "fields": []}
        if heading:
            args["heading"] = heading
        d = apo_call("read_note", args)
        body = d.get("content", "")
        if d.get("truncated"):
            body += "\n[... truncated; read one heading at a time ...]"
        return f"{rel}" + (f" › {heading}" if heading else "") + f"\n\n{body.strip()}\n"

    MAX_LINES = 400

    def _read_numbered(self, rel: str, heading: str | None) -> str:
        fm, lines, mtime = self._body_lines(rel)
        start, end = 1, len(lines)
        if heading:
            start, end = find_heading_span(lines, heading)
        shown = lines[start - 1:end]
        more = len(shown) - self.MAX_LINES
        if more > 0:
            shown = shown[: self.MAX_LINES]
        self.seen[rel] = mtime
        out = [rel + (f" › {heading}" if heading else "")]
        fields = self._fields(rel) if fm else {}
        if fields:
            out.append("Fields:")
            out += [f"  {k}: {json.dumps(v, ensure_ascii=False)}" for k, v in fields.items()]
        out.append("Lines (number| text; the numbers are not part of the note):")
        out += [f"{n:>4}| {ln}" for n, ln in enumerate(shown, start)]
        if not lines:
            out.append("   (the note has no body lines)")
        if more > 0:
            out.append(f"[... {more} more lines; read one heading at a time ...]")
        dl = self._dated_list_notes(lines, start, end)
        if dl:
            out.append("Dated lists (add_item keeps their order): " + "; ".join(dl))
        return "\n".join(out)

    _contract_cache: dict | None = None

    def _okf_contract(self) -> dict:
        if Ops._contract_cache is None:
            try:
                d = apo_call("vault", {"request": {"action": "describe", "vaults": [self.s.vault], "full": True}})
                Ops._contract_cache = (((d or {}).get("contracts") or {}).get("okf-contract") or {}).get("data") or {}
            except ApoError:
                Ops._contract_cache = {}
        return Ops._contract_cache

    def default_order(self, rel: str) -> tuple[str, str]:
        """Which way a dated list runs when the list itself cannot tell: the note's OKF type
        profile (dated_lists), else the vault contract's dated_lists, else oldest first."""
        data = self._okf_contract()
        okf_type = (self._fields(rel) or {}).get("okf_type")
        prof = ((data.get("type_profiles") or {}).get(okf_type) or {}) if okf_type else {}
        for val, src in ((prof.get("dated_lists"), f"default for {okf_type} notes"),
                         (data.get("dated_lists"), "vault's default")):
            if val in ORDERS:
                return val, src
        return "oldest_first", "default"

    def type_profile(self, rel: str, fields: dict | None = None) -> tuple[str | None, dict]:
        """The note's OKF type and its type_profiles entry from the vault contract ({} if none)."""
        okf_type = (fields if fields is not None else self._fields(rel) or {}).get("okf_type")
        if not okf_type:
            return None, {}
        return okf_type, ((self._okf_contract().get("type_profiles") or {}).get(okf_type) or {})

    def list_notes(self, folder: str, query: str | None = None, fields: list[str] | None = None,
                   max_lines: int = 400) -> str:
        f = self.s.rel(folder).rstrip("/")
        self.s.check_read(f + "/")
        fields = [x for x in (fields or []) if x]
        notes, offset = [], 0
        while True:
            d = apo_call("filter_notes", {"vault": self.s.vault, "where": {}, "folder": f, "limit": 200,
                                          "offset": offset, "fields": fields or ["title"]})
            batch = d.get("notes") or []
            notes += [n for n in batch if n.get("path", "").endswith(".md")]
            offset += len(batch)
            if not d.get("has_more") or not batch:
                break
        words = _squash(query or "").split()

        def shown(v):
            return ", ".join(map(str, v)) if isinstance(v, list) else str(v)

        rows = []
        for n in sorted(notes, key=lambda n: n["path"].lower()):
            fm = n.get("frontmatter") or {}
            vals = [(k, fm[k]) for k in fields if fm.get(k) not in (None, "", [])]
            hay = _squash(n["path"] + " " + " ".join(shown(v) for _, v in vals))
            if all(w in hay for w in words):
                rows.append((n["path"], vals))
        if not rows:
            return f"No notes in {f}/" + (f" match '{query}'." if query else ".") + \
                (" A note written in the last few seconds may not be indexed yet." if query else "")
        out = [f"{len(rows)} note(s) in {f}/" + (f" matching '{query}'" if query else "") + "."]
        group = None
        for path, vals in rows:
            parent = posixpath.dirname(path)
            if parent != group:
                group = parent
                out.append(f"\n{parent}/ ({sum(1 for p, _ in rows if posixpath.dirname(p) == parent)}):")
            if len(vals) == 1:
                line = f"- {posixpath.basename(path)}: {shown(vals[0][1])}"
            else:
                line = f"- {posixpath.basename(path)}" + "".join(f" · {k}: {shown(v)}" for k, v in vals)
            out.append(line)
            if len(out) > max_lines:
                out.append(f"[... more; narrow it with query or a deeper folder ...]")
                break
        return "\n".join(out)

    def _dated_list_notes(self, lines: list[str], lo: int, hi: int) -> list[str]:
        out = []
        n = lo
        while n <= hi:
            blk = find_list_block(lines, n - 1, hi)
            if not blk:
                break
            kind, first, last, items, _ = blk
            texts = ["\n".join(it) for it in items]
            order, bad = analyze_dates(texts)
            if order:
                msg = f"lines {first}-{last}: dated {kind}, {ORDERS[order]}"
                if bad:
                    msg += "; out of order: " + ", ".join(
                        f"line {first + sum(len(x) for x in items[:i])}" for i in bad)
                out.append(msg)
            n = max(last, first) + 1
        return out

    def _fields(self, rel: str) -> dict:
        d = apo_call("read_note", {"vault": self.s.vault, "path": rel})
        return d.get("frontmatter") or {}

    # -- line and field operations
    def edit_lines(self, path: str, start: int, end: int | None, text: str) -> str:
        rel = self.s.rel(path)
        self.s.check_write(rel)
        fm, lines, mtime = self._body_lines(rel)
        self._check_seen(rel, mtime)
        start, end = int(start), int(end if end is not None else start)
        if not 1 <= start <= end <= len(lines):
            raise ApoError(f"lines {start}-{end} are outside the note's {len(lines)} body lines")
        new = [] if text is None or text == "" else text.strip("\n").split("\n")
        new_lines = lines[: start - 1] + new + lines[end:]
        what = (f"deleted line(s) {start}-{end}" if not new else f"replaced line(s) {start}-{end}")
        return self._write_lines(rel, fm, new_lines, what, same_count=len(new) == end - start + 1)

    def insert_after(self, path: str, anchor: str, text: str) -> str:
        """Insert text after the one line that matches anchor (its text, quoted by the caller)."""
        rel = self.s.rel(path)
        self.s.check_write(rel)
        block = tighten_list((text or "").strip("\n")).split("\n")
        if not "".join(block).strip():
            raise ApoError("text is empty")
        fm, lines, _ = self._body_lines(rel)
        n = find_anchor_line(lines, anchor)
        # After a list item, skip its indented continuation lines.
        if _LIST_ITEM_RE.match(lines[n - 1]):
            while n < len(lines) and lines[n].startswith((" ", "\t")) and lines[n].strip() \
                    and not _LIST_ITEM_RE.match(lines[n]):
                n += 1
        anchor_line = lines[find_anchor_line(lines, anchor) - 1]
        as_item = bool(_LIST_ITEM_RE.match(anchor_line)) and len(block) == 1
        if as_item:
            # Text placed after a list item is the next item: same marker, and renumbered.
            block = _as_list_item(block[0], _marker_of(anchor_line))
        before, after = lines[:n], lines[n:]
        new = before + _gap(before[-1] if before else None, block[0]) + block \
            + _gap(block[-1], after[0] if after else None) + after
        if as_item:
            new = renumber_list_at(new, n)  # n = 0-based index of the new item
        return self._write_lines(rel, fm, new, f"inserted after line {n}", same_count=False)

    def check_not_a_list_item(self, path: str, heading: str | None, text: str) -> None:
        """Refuse insert of a list item or dated line where add_item should place it: into a
        section that holds a list, or (no heading) into a note that has a list."""
        t = (text or "").strip()
        if not t or "\n\n" in t or not (_LIST_ITEM_RE.match(t) or t.startswith("|") or item_date(t)):
            return
        rel = self.s.rel(path)
        try:
            _, lines, _ = self._body_lines(rel)
        except ApoError:
            return
        if heading:
            try:
                lo, hi = find_heading_span(lines, heading)
            except ApoError:
                return
            blk = find_list_block(lines, lo, hi)
            if blk:
                raise ApoError(f"section '{heading}' has a {blk[0]}: use add_item to add this, so it lands in "
                               "the right place and format")
            return
        # No heading: which sections hold lists (dated ones first, if the text has a date)?
        found = []
        for n, ln in enumerate(lines, 1):
            h = _HEADING_LINE_RE.match(ln)
            if not h:
                continue
            lo, hi = find_heading_span(lines, h.group(2))
            if lo != n:
                continue
            blk = find_list_block(lines, lo, hi)
            if blk and not any(_HEADING_LINE_RE.match(x) for x in lines[lo:blk[1] - 1]):
                dated = analyze_dates(["\n".join(it) for it in blk[3]])[0] is not None
                found.append((not dated, h.group(2)))
        if found:
            names = ", ".join(f"'{t}'" for _, t in sorted(found)[:4])
            raise ApoError(f"this looks like a list item, and the note has lists under {names}: use add_item "
                           "with that heading. To add it as plain text anyway, give insert a heading or after")

    def add_item(self, path: str, heading: str, item: str, position: str = "auto") -> str:
        """Add one item to the first list or table in a section, in the place it belongs."""
        rel = self.s.rel(path)
        self.s.check_write(rel)
        if position not in ("auto", "first", "last"):
            raise ApoError("position must be auto, first or last")
        item = (item or "").strip("\n")
        if not item.strip():
            raise ApoError("item is empty")
        fm, lines, _ = self._body_lines(rel)
        h_start, h_end = find_heading_span(lines, heading)
        blk = find_list_block(lines, h_start, h_end)
        if blk is None:
            # No list yet: start one at the end of the section.
            new_item = _as_list_item(item, "- ")
            sec = lines[:h_end]
            while sec and not sec[-1].strip() and len(sec) > h_start:
                sec.pop()
            rest = lines[h_end:]
            new = sec + _gap(sec[-1], new_item[0]) + new_item + _gap(new_item[-1], rest[0] if rest else None) + rest
            return self._write_lines(rel, fm, new, f"added the first item to section '{heading}'",
                                     same_count=False) + "\nPlacement: the section had no list, so a new list was started."
        kind, first, last, items, header = blk
        if kind == "table":
            new_item = [_as_table_row(item, header)]
        else:
            new_item = _as_list_item(item, _marker_of(items[0][0]))
        texts = ["\n".join(it) for it in items]
        restyled = ""
        if kind == "list":
            fixed, restyled = match_date_style(texts, new_item[0])
            new_item[0] = fixed
        else:
            fixed, restyled = match_date_style(texts, new_item[0])
            new_item = [fixed]
        key = lambda t: _norm_item(t)  # noqa: E731
        if any(key(t) == key("\n".join(new_item)) for t in texts):
            return f"NO CHANGE to {rel}: that item is already in the list under '{heading}'."
        order, source = self.default_order(rel)
        k, why = place_item(texts, "\n".join(new_item), position, order, source)
        why += restyled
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
        return self._write_lines(rel, fm, new, f"added an item to the {kind} under '{heading}'",
                                 same_count=False) + f"\nPlacement: {why}"

    def set_field(self, path: str, name: str, value=None, action: str = "set") -> str:
        if action not in ("set", "add", "remove"):
            raise ApoError("action must be set, add or remove")
        remove, add = action == "remove", action == "add"
        rel = self.s.rel(path)
        self.s.check_write(rel)
        name = (name or "").strip()
        if not name:
            raise ApoError("field name is required")
        if name in self.s.locked_fields:
            raise ApoError(f"field '{name}' is locked here (another tool maintains it)")
        raw, mtime = self._raw(rel)
        if raw is None:
            raise ApoError(f"note not found: {rel}")
        before = self._fields(rel)
        okf_type, prof = self.type_profile(rel, before)
        computed = prof.get("computed") or {}
        if name in computed:
            ins = ", ".join(template_fields(_computed_spec(computed[name])["template"]))
            raise ApoError(f"field '{name}' is computed from {ins} ({okf_type} notes): set those instead")
        ftype = (prof.get("field_types") or {}).get(name)
        if ftype and value is not None and action != "remove":
            value = coerce_field(name, value, ftype)
        if remove:
            if name not in before:
                return f"NO CHANGE to {rel}: it has no field '{name}'."
            op = {"op": "delete_field", "field": name}
        else:
            if value is None:
                raise ApoError("value is required (or action=remove)")
            if add:
                # Add to a list field, keeping what is there and skipping duplicates.
                cur = before.get(name)
                if cur is not None and not isinstance(cur, list):
                    raise ApoError(f"field '{name}' is not a list ({json.dumps(cur, ensure_ascii=False)}); set it instead")
                items = value if isinstance(value, list) else [value]
                value = list(cur or []) + [v for v in items if v not in (cur or [])]
            op = {"op": "set_field", "field": name, "value": value}
        args = {"vault": self.s.vault, "path": rel, "ops": [op]}
        if mtime is not None:
            args["expected_mtime"] = mtime
        try:
            apo_call("patch_note", args)
        except ApoError as e:
            if "stale" in str(e).lower():
                raise ApoError(f"'{rel}' changed since it was read; read it again and retry") from e
            raise
        after = self._fields(rel)
        old, new = before.get(name), after.get(name)
        if name in before and name in after and old == new:
            return f"NO CHANGE to {rel}: field '{name}' was already {json.dumps(new, ensure_ascii=False)}."
        extra = self._recompute(rel, after, computed, changed=name)
        if self.seen.get(rel) == mtime:  # fields changed, body lines did not move
            self.seen[rel] = self._raw(rel)[1]
        fmt = lambda v: json.dumps(v, ensure_ascii=False)  # noqa: E731
        if remove:
            return f"CHANGED {rel}: removed field '{name}' (was {fmt(old)})." + extra
        if name not in before:
            return f"CHANGED {rel}: added field '{name}': {fmt(new)}." + extra
        return f"CHANGED {rel}: field '{name}': {fmt(old)} → {fmt(new)}." + extra

    def _recompute(self, rel: str, fields: dict, computed: dict, changed: str | None = None) -> str:
        """Refresh computed fields (and their mirror sections) that depend on a changed field."""
        out = []
        for cname, raw_spec in computed.items():
            spec = _computed_spec(raw_spec)
            if changed is not None and changed not in template_fields(spec["template"]):
                continue
            val = render_template(spec["template"], fields)
            if val != fields.get(cname):
                args = {"vault": self.s.vault, "path": rel,
                        "ops": [{"op": "set_field", "field": cname, "value": val}]}
                apo_call("patch_note", args)
                out.append(f"\nComputed field '{cname}' is now {json.dumps(val, ensure_ascii=False)}.")
                fields[cname] = val
            sec = spec.get("section")
            if sec:
                _, lines, _ = self._body_lines(rel)
                try:
                    lo, hi = find_heading_span(lines, sec)
                except ApoError:
                    continue
                body = [ln for ln in lines[lo:hi] if ln.strip()]
                if body != [val]:
                    # heading, blank, the value, then one blank line before whatever followed the section
                    new = lines[:lo] + ["", val] + ([""] + lines[hi:] if hi < len(lines) else [])
                    fm, _, _ = self._body_lines(rel)
                    self._write(rel, "write_note", {"content": fm + "\n".join(new) + "\n"}, "computed section")
                    out.append(f" Section '{sec}' now reads: {val}")
        return "".join(out)

    def insert(self, path: str, text: str, heading: str | None = None, position: str = "end") -> str:
        rel = self.s.rel(path)
        if position not in ("start", "end"):
            raise ApoError("position must be 'start' or 'end'")
        body = tighten_list((text or "").strip("\n"))
        if not body.strip():
            raise ApoError("text is empty")
        if not heading and self._raw(rel)[0] is None:
            # New note: write_note gives a clean body. append_note(create=True)
            # pads the top with blank lines (our separator plus the engine's).
            self.s.check_write(rel)
            return self._write(rel, "write_note", {"content": body + "\n"}, "new note", allow_create=True)
        args: dict = {"text": body, "position": position}  # the engine adds the blank lines between blocks
        where = "end of note"
        if heading:
            args["heading"] = heading
            where = f"{position} of section '{heading}'"
        return self._write(rel, "append_note", args, f"inserted at {where}")

    def replace_text(self, path: str, find: str, replace: str, heading: str | None = None,
                     all: bool = True, ignore_case: bool = False) -> str:
        rel = self.s.rel(path)
        self.s.check_write(rel)
        if not find:
            raise ApoError("find is empty")
        scope_text = self._scope_text(rel, heading)
        if ignore_case:
            variants: dict[str, int] = {}
            for m in re.finditer(re.escape(find), scope_text, flags=re.IGNORECASE):
                variants[m.group(0)] = variants.get(m.group(0), 0) + 1
        else:
            n = scope_text.count(find)
            variants = {find: n} if n else {}
        if not variants:
            where = f" under '{heading}'" if heading else ""
            raise ApoError(f"'{find}' not found in {rel}{where}" + (" (matching is case-sensitive; ignore_case / -i turns that off)" if not ignore_case else ""))
        what = f"replaced '{find}' → '{replace}'"
        if not heading:
            # The engine's unscoped replace_text runs over the whole file, frontmatter
            # included. This CLI never edits frontmatter, so when the text also appears
            # there, replace in the body here and write the frontmatter back unchanged.
            raw, _ = self._raw(rel)
            fm, body = split_frontmatter(raw or "")
            if any(v in fm for v in variants):
                for variant, n in variants.items():
                    body = body.replace(variant, replace, n if all else 1)
                    if not all:
                        break
                return self._write(rel, "write_note", {"content": fm + body}, what)
        ops = []
        for variant, n in variants.items():
            op = {"op": "replace_text", "find": variant, "replace": replace, "count": n if all else 1}
            if heading:
                op["scope"] = {"heading": heading}
            ops.append(op)
            if not all:
                break
        return self._write(rel, "patch_note", {"ops": ops}, what)

    def rewrite_section(self, path: str, heading: str, text: str) -> str:
        rel = self.s.rel(path)
        if not heading:
            raise ApoError("heading is required (rewrite_section only replaces one section's body)")
        body = tighten_list((text or "").strip("\n"))
        if not body.strip():
            raise ApoError("text is empty; refusing to blank a section")
        if re.match(r"^#{1,6}\s", body):
            raise ApoError("text must be the section body only, without the heading line")
        op = {"op": "replace_section", "heading": heading, "text": body}
        return self._write(rel, "patch_note", {"ops": [op]}, f"rewrote section '{heading}'")

    def _scope_text(self, rel: str, heading: str | None) -> str:
        args = {"vault": self.s.vault, "path": rel, "fields": []}
        if heading:
            args["heading"] = heading
        return apo_call("read_note", args).get("content", "")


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


def _norm_heading(h: str) -> str:
    return " ".join(h.strip().lstrip("#").strip().lower().split())


def find_heading_span(lines: list[str], heading: str) -> tuple[int, int]:
    """1-based (first, last) body lines of a section, heading line included."""
    want = _norm_heading(heading)
    fence = None
    heads: list[tuple[int, int, str]] = []  # (line no, level, title)
    for n, ln in enumerate(lines, 1):
        m = _FENCE_RE.match(ln)
        if fence:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence):
                fence = None
            continue
        if m:
            fence = m.group(1)
            continue
        h = _HEADING_LINE_RE.match(ln)
        if h:
            heads.append((n, len(h.group(1)), h.group(2)))
    titles = [_norm_heading(t) for _, _, t in heads]
    hits = [i for i, t in enumerate(titles) if t == want]
    if not hits:
        # One heading containing the words asked for ("log" -> "Render log", "logs" too).
        stem = lambda w: w[:-1] if len(w) > 3 and w.endswith("s") else w  # noqa: E731
        want_words = {stem(w) for w in want.split()}
        hits = [i for i, t in enumerate(titles) if want_words <= {stem(w) for w in t.split()}]
    for i, (n, level, title) in enumerate(heads):
        if len(hits) == 1 and i == hits[0]:
            end = len(lines)
            for n2, level2, _ in heads[i + 1:]:
                if level2 <= level:
                    end = n2 - 1
                    break
            return n, end
    if len(hits) > 1:
        raise ApoError(f"heading '{heading}' matches " + ", ".join(f"'{heads[i][2]}'" for i in hits)
                       + ": give the whole heading")
    close = difflib.get_close_matches(want, titles, n=1, cutoff=0.6)
    hint = f" (did you mean '{close[0]}'?)" if close else ""
    allh = ", ".join(f"'{t}'" for _, _, t in heads[:12]) or "none"
    raise ApoError(f"heading '{heading}' not found{hint}. The note's headings: {allh}")


def resolve_heading(lines: list[str], heading: str) -> str:
    """The note's own text for the heading the caller means."""
    n, _ = find_heading_span(lines, heading)
    return _HEADING_LINE_RE.match(lines[n - 1]).group(2)


_TPL_FIELD_RE = re.compile(r"\{([A-Za-z_][\w-]*)(?:\|(\w+))?\}")
_TPL_OPT_RE = re.compile(r"\[([^\[\]]*)\]")


def _computed_spec(spec) -> dict:
    return {"template": spec} if isinstance(spec, str) else dict(spec)


def template_fields(template: str) -> list[str]:
    return list(dict.fromkeys(m.group(1) for m in _TPL_FIELD_RE.finditer(template)))


def _tpl_value(v, filt: str | None) -> str:
    if isinstance(v, list):
        return ", ".join(map(str, v))
    if filt == "float" and isinstance(v, (int, float)) and not isinstance(v, bool):
        t = f"{float(v):g}"
        return t if any(c in t for c in ".en") else t + ".0"
    return str(v)


def render_template(template: str, fields: dict) -> str:
    """Fill {field} and {field|float}; a [...] part is kept only if every field in it has a value."""
    def empty(name):
        return fields.get(name) in (None, "", [])

    def opt(m):
        part = m.group(1)
        return "" if any(empty(f) for f in template_fields(part)) else part

    t = _TPL_OPT_RE.sub(opt, template)
    return _TPL_FIELD_RE.sub(lambda m: "" if empty(m.group(1)) else _tpl_value(fields[m.group(1)], m.group(2)), t)


def coerce_field(name: str, value, ftype: str):
    if ftype == "number":
        if isinstance(value, bool):
            raise ApoError(f"field '{name}' must be a number")
        try:
            n = float(value)
        except (TypeError, ValueError):
            raise ApoError(f"field '{name}' must be a number, not {json.dumps(value)}") from None
        if n != n or n in (float("inf"), float("-inf")):
            raise ApoError(f"field '{name}' must be a finite number")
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
        raise ApoError("after is empty: copy the line the text should follow")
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
        raise ApoError(f"no line matches after='{anchor}'{hint}")
    shown = "; ".join(f"'{lines[n - 1].strip()}'" for n in hits[:4])
    raise ApoError(f"after='{anchor}' matches {len(hits)} lines ({shown}): copy more of the line you mean")


_TABLE_RE = re.compile(r"^\s*\|")
_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")


def find_list_block(lines: list[str], start: int, end: int):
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
        raise ApoError("a table row must be one line")
    cells = _cells(item)
    if len(cells) != len(header):
        raise ApoError(f"the table has {len(header)} columns ({' | '.join(header)}); give the row as "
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


def _fmt_date(d: tuple) -> str:
    return f"{d[0]:04d}-{d[1]:02d}-{d[2]:02d}"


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


def split_frontmatter(text: str) -> tuple[str, str]:
    """(frontmatter block including both `---` lines, body); ("", text) if none."""
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            return text[: end + 5], text[end + 5:]
    return "", text


def strip_frontmatter(text: str) -> str:
    """Body only: the engine bumps frontmatter (e.g. timestamp) on writes, which is noise here."""
    return split_frontmatter(text)[1]


def render_diff(rel: str, before: str, after: str, what: str) -> str:
    before, after = strip_frontmatter(before), strip_frontmatter(after)
    if before == after:
        return f"NO CHANGE to {rel} ({what}): the note is identical to before."
    diff = "".join(difflib.unified_diff(
        before.splitlines(keepends=True), after.splitlines(keepends=True),
        fromfile=f"a/{rel}", tofile=f"b/{rel}", n=1))
    if len(diff) > DIFF_MAX_CHARS:
        diff = diff[:DIFF_MAX_CHARS] + "\n[... diff truncated ...]\n"
    return f"CHANGED {rel} ({what}). Actual diff:\n{diff}"


# --------------------------------------------------------------------------- MCP


TOOLS = [
    {
        "name": "search",
        "description": "Find notes and passages by meaning. Returns note paths, headings and snippets.",
        "inputSchema": {"type": "object", "properties": {
            "query": {"type": "string", "description": "What to look for, in plain words."},
            "folder": {"type": "string", "description": "Optional: only search in this folder."},
            "limit": {"type": "integer", "description": "Optional: most results to return (default 5)."},
        }, "required": ["query"]},
    },
    {
        "name": "list_notes",
        "description": "List the notes in a folder and its subfolders, grouped by folder, one line each, "
                       "optionally showing some of their fields. query keeps only notes whose path or shown "
                       "fields contain all its words.",
        "inputSchema": {"type": "object", "properties": {
            "folder": {"type": "string", "description": "Folder to list, e.g. loras or loras/Krea2."},
            "query": {"type": "string", "description": "Optional: words to match in the path or shown fields."},
            "fields": {"type": "array", "items": {"type": "string"},
                       "description": "Optional: fields to show for each note, e.g. [\"activation\"]."},
        }, "required": ["folder"]},
    },
    {
        "name": "read",
        "description": "Read a note: its fields, and its lines with line numbers. Read before you change a note.",
        "inputSchema": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Note path, e.g. prompts/harbor.md"},
            "heading": {"type": "string", "description": "Optional: read only this section (heading text without #)."},
            "outline": {"type": "boolean", "description": "Optional: true = list the note's headings only."},
        }, "required": ["path"]},
    },
    {
        "name": "add_item",
        "description": "Add one item to the list or table under a heading: a log entry, a variation, a table row. "
                       "The tool puts it in the right place for you: in date order if the items have dates "
                       "(it sees whether the list runs newest first or oldest first), otherwise at the end. "
                       "It formats the item like the others. Do not count lines or work out the order yourself.",
        "inputSchema": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Note path, e.g. prompts/harbor.md"},
            "heading": {"type": "string", "description": "The section the list or table is in (heading text without #)."},
            "item": {"type": "string", "description": "The new item, written like the existing ones, including its date "
                                                       "if they have dates. For a table row: cells separated by |."},
            "position": {"type": "string", "enum": ["auto", "first", "last"],
                         "description": "Optional. auto (default) = where it belongs. first or last only if the user said so."},
        }, "required": ["path", "heading", "item"]},
    },
    {
        "name": "insert",
        "description": "Add new text that is not a list item (a sentence, paragraph or new section), never removing "
                       "anything. Place it after an existing line (after), at the start or end of a section (heading), "
                       "or with neither at the end of the note. Creates the note if it does not exist.",
        "inputSchema": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Note path, e.g. prompts/harbor.md"},
            "text": {"type": "string", "description": "The new text only."},
            "after": {"type": "string", "description": "Optional: copy of the existing line the text should follow."},
            "heading": {"type": "string", "description": "Optional: the section to add to (heading text without #)."},
            "position": {"type": "string", "enum": ["start", "end"],
                         "description": "Optional, with heading: start = right under the heading; end (default)."},
        }, "required": ["path", "text"]},
    },
    {
        "name": "edit_lines",
        "description": "Replace or delete lines by number, using the numbers from your last read. "
                       "text replaces lines start to end (it may have more or fewer lines); empty text deletes them.",
        "inputSchema": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Note path, e.g. prompts/harbor.md"},
            "start": {"type": "integer", "description": "First line number to change."},
            "end": {"type": "integer", "description": "Optional: last line number to change (default: start)."},
            "text": {"type": "string", "description": "The new text for those lines, without line numbers. Empty = delete."},
        }, "required": ["path", "start", "text"]},
    },
    {
        "name": "replace_text",
        "description": "Replace exact wording everywhere it occurs in a note, or only within one section. "
                       "For renames and phrase fixes.",
        "inputSchema": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Note path, e.g. prompts/harbor.md"},
            "find": {"type": "string", "description": "Exact text to find."},
            "replace": {"type": "string", "description": "Replacement text."},
            "heading": {"type": "string", "description": "Optional: only within this section (heading text without #)."},
            "ignore_case": {"type": "boolean", "description": "Optional: true = also match other capitalizations."},
        }, "required": ["path", "find", "replace"]},
    },
    {
        "name": "rewrite_section",
        "description": "Replace the whole body of one section. The heading line stays. Read the section first.",
        "inputSchema": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Note path, e.g. prompts/harbor.md"},
            "heading": {"type": "string", "description": "The section (heading text without #)."},
            "text": {"type": "string", "description": "The complete new body for that section, without the heading line."},
        }, "required": ["path", "heading", "text"]},
    },
    {
        "name": "set_field",
        "description": "Change one of a note's fields (frontmatter), such as tags or status. "
                       "action set (default) replaces the value; add puts value into a list field and keeps "
                       "what is there; remove deletes the field.",
        "inputSchema": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Note path, e.g. prompts/harbor.md"},
            "field": {"type": "string", "description": "Field name, e.g. tags or status."},
            "value": {"description": "Text, number, true/false, or a list such as [\"a\", \"b\"]. Not needed for remove."},
            "action": {"type": "string", "enum": ["set", "add", "remove"],
                       "description": "Optional: set (default), add (to a list, e.g. one tag), or remove."},
        }, "required": ["path", "field"]},
    },
]

INSTRUCTIONS = (
    "Notes tools for one vault. Find notes with search (by meaning) or list_notes (a folder); "
    "read a note before changing it. "
    "To add to a list or table (a log, variations, rows) use add_item: it finds the right place, "
    "including date order. Other new text: insert. Change one or a few lines: edit_lines. "
    "Same wording everywhere: replace_text. A whole section: rewrite_section. A field: set_field. "
    "Each change returns the actual diff: report only what it shows, and if a tool says NO CHANGE "
    "or returns an error, say so."
)


def dispatch(ops: Ops, name: str, a: dict) -> str:
    if name == "search":
        return ops.search(a["query"], a.get("folder"), a.get("limit", 5))
    if name == "list_notes":
        flds = a.get("fields")
        if isinstance(flds, str):
            flds = [x.strip() for x in flds.split(",")]
        return ops.list_notes(a["folder"], a.get("query"), flds)
    if name == "read":
        return ops.read(a["path"], a.get("heading"), bool(a.get("outline", False)), numbered=True)
    if name == "replace_text":
        return ops.replace_text(a["path"], a["find"], a["replace"], a.get("heading"),
                                ignore_case=bool(a.get("ignore_case", False)))
    if name == "add_item":
        return ops.add_item(a["path"], a["heading"], a["item"], a.get("position") or "auto")
    if name == "insert":
        if a.get("after"):
            if a.get("heading"):
                raise ApoError("give after or heading, not both")
            return ops.insert_after(a["path"], a["after"], a["text"])
        if a.get("position") and not a.get("heading"):
            raise ApoError("position needs a heading. To put an item first in a list use add_item with "
                           "position first; to add text at the top of a section give its heading")
        ops.check_not_a_list_item(a["path"], a.get("heading"), a["text"])
        return ops.insert(a["path"], a["text"], a.get("heading"), a.get("position") or "end")
    if name == "rewrite_section":
        return ops.rewrite_section(a["path"], a["heading"], a["text"])
    if name == "edit_lines":
        return ops.edit_lines(a["path"], a["start"], a.get("end"), a["text"])
    if name == "set_field":
        return ops.set_field(a["path"], a["field"], a.get("value"), a.get("action") or "set")
    raise ApoError(f"unknown tool '{name}'")


def mcp_handle(ops: Ops, msg: dict) -> dict | None:
    method, mid = msg.get("method"), msg.get("id")
    if mid is None:  # notification
        return None
    if method == "initialize":
        pv = (msg.get("params") or {}).get("protocolVersion", "2025-06-18")
        result = {"protocolVersion": pv, "capabilities": {"tools": {}},
                  "serverInfo": {"name": "apo", "version": VERSION},
                  "instructions": INSTRUCTIONS + f" Vault: {ops.s.vault}; writable: {Scope.describe(ops.s.write_prefixes)}."}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        p = msg.get("params") or {}
        try:
            text, err = dispatch(ops, p.get("name", ""), p.get("arguments") or {}), False
        except KeyError as e:
            text, err = f"missing argument: {e.args[0]}", True
        except ApoError as e:
            text, err = f"ERROR: {e}", True
        result = {"content": [{"type": "text", "text": text}], "isError": err}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def serve_mcp(ops: Ops) -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        reply = mcp_handle(ops, msg)
        if reply is not None:
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()


# --------------------------------------------------------------------------- CLI


def _inside(path: str, root: str) -> bool:
    p, r = os.path.realpath(path), os.path.realpath(root)
    return p == r or p.startswith(r + os.sep)


def vault_for_dir(cwd: str, roots: dict[str, str]) -> tuple[str, str] | None:
    """(vault id, cwd relative to its root) for the deepest vault containing cwd, else None."""
    best = None
    for vid, root in roots.items():
        if _inside(cwd, root):
            r = os.path.realpath(root)
            if best is None or len(r) > len(best[1]):
                best = (vid, r)
    if best is None:
        return None
    return best[0], os.path.relpath(os.path.realpath(cwd), best[1])


@dataclass
class Resolved:
    vault: str
    root: str
    source: str     # "--vault" | "$APO_VAULT" | "current directory"
    base_dir: str   # what relative CLI paths resolve against


def resolve_vault(flag: str | None, env: str | None, cwd: str, roots: dict[str, str]) -> Resolved:
    """--vault, then $APO_VAULT, then the vault containing cwd; otherwise refuse.

    Never falls through to the engine's server-wide default vault: that default
    belongs to whichever agent the server was set up for, not to this shell.
    """
    for name, source in ((flag, "--vault"), (env, "$APO_VAULT")):
        if name:
            if name not in roots:
                raise ApoError(f"unknown vault '{name}' (from {source}); known: {', '.join(sorted(roots))}")
            root = roots[name]
            # Inside that vault, paths resolve from cwd like everywhere else; outside it, from its root.
            return Resolved(name, root, source, cwd if _inside(cwd, root) else root)
    found = vault_for_dir(cwd, roots)
    if found is None:
        raise ApoError(
            "not inside a vault — cd into one, pass --vault NAME, or set APO_VAULT. "
            f"Known vaults: {', '.join(sorted(roots))}"
        )
    return Resolved(found[0], roots[found[0]], "current directory", cwd)


def forward_remote(argv: list[str]) -> int:
    """`apo call|tools` moved to `apo-engine call|tools`; keep old callers working."""
    print(f"apo: `apo {argv[0]}` is deprecated, use `apo-engine {argv[0]}`", file=sys.stderr)
    try:
        os.execvp(APO_BIN, [APO_BIN, *argv])
    except FileNotFoundError:
        print(f"apo: {APO_BIN} not found — build it with `just client-install` in the Apo repo", file=sys.stderr)
        return 127
    return 0  # pragma: no cover


def cli_path(path: str, cwd_rel: str, root: str, cwd: str) -> str:
    """Resolve a CLI path from cwd, like git; result is vault-relative."""
    full = os.path.realpath(os.path.join(cwd, path))
    r = os.path.realpath(root)
    if not (full == r or full.startswith(r + os.sep)):
        raise ApoError(f"'{path}' is outside the vault")
    return os.path.relpath(full, r)


def read_text_arg(v: str | None) -> str:
    if v is None or v == "-":
        return sys.stdin.read()
    return v


# The MCP tool names work as CLI commands too, so a model that knows the tools can use the shell.
CLI_ALIASES = {"list_notes": "ls", "add_item": "add", "edit_lines": "lines", "set_field": "field",
               "replace_text": "replace", "rewrite_section": "rewrite"}


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="apo", description=__doc__.split("\n\n")[0],
        epilog="Vault: --vault, else $APO_VAULT, else the vault containing the current directory. "
               "Admin and raw MCP access: apo-engine (apo-engine call|tools).")
    ap.add_argument("--vault", help="vault id (default: $APO_VAULT, else the vault containing the current directory)")
    ap.add_argument("--version", action="version", version=f"apo {VERSION}")
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="COMMAND")

    sub.add_parser("vault", help="show which vault apo would use here, and why")
    s = sub.add_parser("search", help="find passages by meaning")
    s.add_argument("query"); s.add_argument("--folder"); s.add_argument("--limit", type=int, default=5)
    ls_ = sub.add_parser("ls", aliases=["list_notes"], help="list the notes in a folder, grouped, with chosen fields")
    ls_.add_argument("folder"); ls_.add_argument("query", nargs="?")
    ls_.add_argument("-f", "--field", action="append", dest="fields", help="field to show (repeatable)")
    r = sub.add_parser("read", help="read a note, one section, or its outline")
    r.add_argument("path"); r.add_argument("--heading"); r.add_argument("--outline", action="store_true")
    r.add_argument("-n", "--lines", action="store_true", help="show fields and numbered lines")
    i = sub.add_parser("insert", help="add text after a line, at the start/end of a section, or at the end")
    i.add_argument("path"); i.add_argument("--text", help="text, or '-'/omitted for stdin")
    i.add_argument("--after", metavar="LINE", help="add after the existing line matching LINE")
    i.add_argument("--heading"); i.add_argument("--position", choices=["start", "end"], default="end")
    ad = sub.add_parser("add", aliases=["add_item"], help="add an item to the list/table under a heading, in date order when dated")
    ad.add_argument("path"); ad.add_argument("heading"); ad.add_argument("--text", help="item, or '-'/omitted for stdin")
    ad.add_argument("--position", choices=["auto", "first", "last"], default="auto")
    ln = sub.add_parser("lines", aliases=["edit_lines"], help="replace or delete body lines by number (see read -n)")
    ln.add_argument("path"); ln.add_argument("start", type=int); ln.add_argument("end", type=int, nargs="?")
    ln.add_argument("--text", help="new text, or '-'/omitted for stdin")
    ln.add_argument("--delete", action="store_true", help="delete the lines")
    fd = sub.add_parser("field", aliases=["set_field"], help="show fields, or set/remove one (VALUE is parsed as JSON when it can be)")
    fd.add_argument("path"); fd.add_argument("name", nargs="?"); fd.add_argument("value", nargs="?")
    fd.add_argument("--remove", action="store_true", help="remove the field")
    fd.add_argument("--add", action="store_true", help="add VALUE to the list in this field (e.g. one tag)")
    t = sub.add_parser("replace", aliases=["replace_text"], help="replace exact wording (all occurrences unless --first)")
    t.add_argument("path"); t.add_argument("find"); t.add_argument("replace")
    t.add_argument("--heading"); t.add_argument("--first", action="store_true", help="only the first occurrence")
    t.add_argument("-i", "--ignore-case", action="store_true")
    w = sub.add_parser("rewrite", aliases=["rewrite_section"], help="replace one section's body")
    w.add_argument("path"); w.add_argument("heading"); w.add_argument("--text", help="text, or '-'/omitted for stdin")
    m = sub.add_parser("mcp", help="run as a stdio MCP server pinned to one vault")
    m.add_argument("--write-prefix", action="append", required=True,
                   help="folder the model may change (repeatable; '.' = whole vault)")
    m.add_argument("--read-prefix", action="append", help="folder the model may read (repeatable; default whole vault)")
    m.add_argument("--lock-field", action="append", default=[],
                   help="field the model may not change, e.g. one another tool maintains (repeatable)")
    return ap


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv and argv[0] in REMOTE_VERBS:
        return forward_remote(argv)
    args = build_parser().parse_args(argv)
    args.cmd = CLI_ALIASES.get(args.cmd, args.cmd)

    try:
        if args.cmd == "mcp":
            vid = args.vault or os.environ.get("APO_VAULT")
            if not vid:
                raise ApoError("mcp mode needs --vault (or $APO_VAULT): an agent's vault is never guessed from cwd")
            scope = Scope(vid, args.write_prefix, args.read_prefix or [""], args.lock_field)
            serve_mcp(Ops(scope, guard_lines=True))
            return 0

        cwd = os.getcwd()
        res = resolve_vault(args.vault, os.environ.get("APO_VAULT"), cwd, vault_roots())
        if args.cmd == "vault":
            print(f"{res.vault}\t{res.root}\t(from {res.source})")
            return 0
        vid, root = res.vault, res.root
        ops = Ops(Scope(vid))
        P = lambda p: cli_path(p, "", root, res.base_dir)  # noqa: E731

        if args.cmd == "search":
            folder = P(args.folder) if args.folder else None
            out = ops.search(args.query, folder, args.limit)
        elif args.cmd == "ls":
            out = ops.list_notes(P(args.folder), args.query, args.fields)
        elif args.cmd == "read":
            out = ops.read(P(args.path), args.heading, args.outline, numbered=args.lines)
        elif args.cmd == "insert":
            if args.after:
                out = ops.insert_after(P(args.path), args.after, read_text_arg(args.text))
            else:
                out = ops.insert(P(args.path), read_text_arg(args.text), args.heading, args.position)
        elif args.cmd == "add":
            out = ops.add_item(P(args.path), args.heading, read_text_arg(args.text), args.position)
        elif args.cmd == "lines":
            text = "" if args.delete else read_text_arg(args.text)
            out = ops.edit_lines(P(args.path), args.start, args.end, text)
        elif args.cmd == "field":
            if not args.name:
                fields = ops._fields(ops.s.rel(P(args.path)))
                out = "\n".join(f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in fields.items()) or "(no fields)"
            elif args.remove:
                out = ops.set_field(P(args.path), args.name, action="remove")
            else:
                if args.value is None:
                    raise ApoError("give a VALUE, or --remove")
                try:
                    value = json.loads(args.value)
                except json.JSONDecodeError:
                    value = args.value
                out = ops.set_field(P(args.path), args.name, value, action="add" if args.add else "set")
        elif args.cmd == "replace":
            out = ops.replace_text(P(args.path), args.find, args.replace, args.heading,
                                   all=not args.first, ignore_case=args.ignore_case)
        elif args.cmd == "rewrite":
            out = ops.rewrite_section(P(args.path), args.heading, read_text_arg(args.text))
        else:  # pragma: no cover
            raise ApoError(f"unknown command {args.cmd}")
        print(out)
        return 0
    except ApoError as e:
        print(f"apo: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
