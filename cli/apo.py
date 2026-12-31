#!/usr/bin/env python3
"""apo: the vault CLI. A small, vault-scoped prose toolset over the Apo engine.

Prose operations (search, read, insert, replace, rewrite, plus add, lines,
field and ls) with flat arguments a person or a small local model can drive. There is no whole-note overwrite, no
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

Every write reads the note first, passes its etag as if_match (so a
concurrent edit fails instead of being clobbered), reads it again, and returns
the actual body diff, or says plainly that nothing changed.

Talks to the running apo-engine MCP server over HTTP ($APO_MCP_URL, or the
vault's .apo/engine.json, else the default). Stdlib only.

Naming: `apo` = this vault CLI; `apo-engine` = admin/index ops plus raw MCP
access (`apo-engine call|tools`); `apo-local` / `apo-mcp` unchanged.
"""
from __future__ import annotations

import argparse
import copy
import difflib
import json
import os
import posixpath
import re
import sys
from dataclasses import dataclass, field

# `apo call|tools` forward here (deprecated). Never "apo": that would recurse.
ENGINE_BIN = "apo-engine"
DIFF_MAX_CHARS = 4000
VERSION = "1.0.0.dev0"
REMOTE_VERBS = ("call", "tools")


class ApoError(Exception):
    """A failure to report back to the caller as a plain message."""


# --------------------------------------------------------------------------- engine


def format_types(rep: dict) -> str:
    """A person's summary of a types report: findings by kind, then the dry run."""
    titles = {"frontmatter.invalid_yaml": "Frontmatter that isn't valid YAML",
              "type.candidate": "Types forming (name them)",
              "type.spelling": "One type written several ways",
              "type.legacy_mismatch": "Legacy type field disagreeing with the type",
              "type.off_rule": "Type doesn't match its folder's rule",
              "field.synonym": "One concept under several keys",
              "type.computed_field": "Fields that are always built from others",
              "type.dated_lists": "Dated lists running against the default"}
    out = [f"{rep['vault']}: {rep['notes_scanned']} notes scanned"]
    by: dict = {}
    findings = rep.get("hints") or rep.get("flaws") or []  # hints[] since D25
    for f in findings:
        by.setdefault(f["code"], []).append(f)
    for code, title in titles.items():
        if code not in by:
            continue
        out.append(f"\n{title} ({len(by[code])})")
        for f in by[code]:
            op = f.get("suggested_op")
            hint = ""
            if op:
                sets = ", ".join(f"{k} = {v}" for k, v in (op.get("frontmatter_patch") or {}).items())
                hint = f"  -> set {sets}" if sets else f"  -> move to {op['dst']}"
            out.append(f"  {f['path']}: {f.get('why') or f.get('message')}{hint}")
    if not findings:
        out.append("No findings.")
    d = rep.get("dry_run") or {}
    if d.get("retyped") or d.get("newly_flawed") or d.get("shadowed_rules") or rep.get("rule_overlaps"):
        out.append("\nDraft contract (apo types --contract), simulated:")
        for r in d.get("retyped_by", []):
            out.append(f"  {r['notes']} notes retyped {r['from']} -> {r['to']}")
        if d.get("newly_flawed"):
            out.append(f"  {d['newly_flawed']} notes would gain a required-field flaw")
        for o in rep.get("rule_overlaps", []):
            out.append(f"  rule {o['proposed']} overlaps {o['existing']} ({o['existing_type']})")
        for o in d.get("shadowed_rules", []):
            out.append(f"  rule {o['match']} is shadowed by {o['shadowed_by']}")
    for m in rep.get("moves", []):
        out.append(f"  moving {m['src']} breaks {m['break']} link(s); {m['survive']} bare [[name]] link(s) survive")
    out.append("\nRecommendations only: nothing was changed.")
    return "\n".join(out)


for _old, _new in (("APO_SERVER_URL", "APO_MCP_URL"), ("APO_TOKEN", "APO_MCP_TOKEN")):
    if (os.environ.get(_old) or "").strip():
        raise SystemExit(f"{_old} was renamed {_new} in Apo 1.0; rename it in your environment")
DEFAULT_MCP_URL = "http://127.0.0.1:8878/mcp"
ENGINE_FILE = os.path.join(".apo", "engine.json")
_MCP_URL = os.environ.get("APO_MCP_URL") or DEFAULT_MCP_URL
_http_session: dict = {}
_UNTRUSTED_FROM: str | None = None  # the engine.json that named _MCP_URL, when it is not on this machine


def is_loopback_url(url: str) -> bool:
    """True when ``url`` can only reach this machine."""
    import ipaddress
    from urllib.parse import urlsplit

    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        if "@" in parts.netloc or "\\" in url:  # clients disagree on which part is the host
            return False
        return host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def engine_file_for_dir(cwd: str) -> tuple[str, str] | None:
    """(mcp_url, file) from the nearest `.apo/engine.json` at or above cwd, else None.

    A vault served by a second engine (another branch, another port) says so in
    this host-local file at its root: `{"mcp_url": "http://127.0.0.1:8890/mcp"}`.
    `~/.apo` is the engine's own state folder, never a vault's, so the home
    directory itself is skipped.
    """
    home = os.path.realpath(os.path.expanduser("~"))
    d = os.path.realpath(cwd)
    while True:
        path = os.path.join(d, ENGINE_FILE)
        if d != home and os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, ValueError) as e:
                raise ApoError(f"{path}: unreadable ({e})") from e
            url = data.get("mcp_url") if isinstance(data, dict) else None
            if not isinstance(url, str) or not url.strip():
                raise ApoError(f'{path}: needs a string "mcp_url"')
            return url.strip(), path
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def use_engine_for_dir(cwd: str) -> str:
    """Pick the engine: $APO_MCP_URL, else the vault's .apo/engine.json, else the default.

    The choice is exported as $APO_MCP_URL so a forwarded `apo-engine call|tools`
    talks to the same engine. Returns where the URL came from.

    engine.json comes with the folder, so anyone who wrote the folder wrote it. When it
    names another machine, that machine gets no $APO_MCP_TOKEN, and the URL is not
    exported (a child process could not tell it from one the user set).
    """
    global _MCP_URL, _UNTRUSTED_FROM
    _UNTRUSTED_FROM = None
    if os.environ.get("APO_MCP_URL"):
        _MCP_URL = os.environ["APO_MCP_URL"]
        return "$APO_MCP_URL"
    found = engine_file_for_dir(cwd)
    if found is None:
        _MCP_URL = DEFAULT_MCP_URL
        return "default"
    _MCP_URL = found[0]
    if is_loopback_url(found[0]):
        os.environ["APO_MCP_URL"] = found[0]
    else:
        _UNTRUSTED_FROM = found[1]
    _http_session.clear()
    return found[1]


def sse_payload(body: str) -> str:
    """The last event's data in an event stream ("" when there is none).

    Lines end only at LF, CRLF or CR. str.splitlines also breaks at U+2028, U+2029 and
    U+0085, which JSON may carry unescaped inside a string.
    """
    last = ""
    for event in body.replace("\r\n", "\n").replace("\r", "\n").split("\n\n"):
        data = "\n".join(ln[5:].strip(" ") for ln in event.split("\n") if ln.startswith("data:"))
        last = data or last
    return last


def _http_post(payload: dict, session: str | None) -> tuple[dict | None, str | None]:
    """One MCP message, POSTed as JSON to the engine's HTTP endpoint (stdlib only)."""
    import urllib.request

    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    token = os.environ.get("APO_MCP_TOKEN")
    if token and not _UNTRUSTED_FROM:
        headers["Authorization"] = f"Bearer {token}"
    if session:
        headers["Mcp-Session-Id"] = session
    req = urllib.request.Request(_MCP_URL, data=json.dumps(payload).encode(), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=120) as resp:
        sid = resp.headers.get("Mcp-Session-Id") or session
        body = resp.read().decode("utf-8", "replace")
        if "event-stream" in (resp.headers.get("Content-Type") or ""):
            body = sse_payload(body)
    return (json.loads(body) if body.strip() else None), sid


def _http_initialize() -> None:
    """Open an MCP session and keep its id for later calls in this process."""
    _, sid = _http_post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-03-26", "capabilities": {},
        "clientInfo": {"name": "apo-cli", "version": VERSION}}}, None)
    _http_post({"jsonrpc": "2.0", "method": "notifications/initialized"}, sid)
    _http_session["id"] = sid


def _http_tool_text(tool: str, args: dict) -> str:
    """The text a tools/call returns, over HTTP."""
    import urllib.error

    call = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": tool, "arguments": args}}
    try:
        cached = "id" in _http_session
        if not cached:
            _http_initialize()
        try:
            reply, _ = _http_post(call, _http_session["id"])
        except urllib.error.HTTPError as e:
            # A restarted engine does not know a session cached before it (404; 400 from
            # older servers). It refuses before running the tool, so a write is safe to resend.
            if not cached or e.code not in (400, 404):
                raise
            _http_session.clear()
            _http_initialize()
            reply, _ = _http_post(call, _http_session["id"])
    except (urllib.error.URLError, OSError) as e:
        if getattr(e, "code", None) in (401, 403) and _UNTRUSTED_FROM and os.environ.get("APO_MCP_TOKEN"):
            raise ApoError(f"{_MCP_URL} refused the request ({e}). $APO_MCP_TOKEN was not sent, because "
                           f"{_UNTRUSTED_FROM} chose that address and it is not on this machine. "
                           f"If you trust it: export APO_MCP_URL={_MCP_URL}") from e
        raise ApoError(f"cannot reach the Apo engine at {_MCP_URL}: {e}") from e
    if not reply:
        raise ApoError(f"apo {tool}: empty response")
    if "error" in reply:
        raise ApoError(str(reply["error"].get("message") or reply["error"]))
    content = (reply.get("result") or {}).get("content") or []
    return content[0].get("text", "") if content else ""


def apo_call(tool: str, args: dict) -> dict:
    """Call an engine tool over HTTP."""
    out = _http_tool_text(tool, args).strip()
    try:
        data = json.loads(out)
    except json.JSONDecodeError as e:
        if out and not out.startswith(("{", "[")):  # engine validation errors come back as text
            raise ApoError(out[:500]) from e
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
        self.last: dict = {}
        self.last_patch: dict = {}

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

    def _write_lines(self, rel: str, fm: str, lines: list[str], what: str, same_count: bool,
                     based_on: float | None = None) -> str:
        out = self._write(rel, "write_note", {"content": fm + "\n".join(lines) + "\n"}, what,
                          based_on=based_on)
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
        modified = d.get("modified")
        if modified is None and d.get("etag"):
            modified = float(d["etag"])  # 1.0 MCP replies carry etag (repr of the float mtime)
        if modified is None:
            # A 0.45 engine replies `mtime`. Without a freshness token every write
            # would go out unguarded, so refuse rather than write blind.
            raise ApoError(
                f"read of '{rel}' returned no 'modified' time: the engine and this CLI "
                "are different major versions; upgrade both together (see UPGRADING.md)"
            )
        return d["content"], modified

    def _write(self, rel: str, tool: str, args: dict, what: str, allow_create: bool = False,
               based_on: float | None = None) -> str:
        """Write and return the diff. ``based_on``: the mtime of the read the new content
        was computed from; the write is refused if the note changed since then."""
        self.s.check_write(rel)
        before, mtime = self._raw(rel)
        if before is None and not allow_create:
            raise ApoError(f"note '{rel}' does not exist")
        args = {"vault": self.s.vault, "path": rel, **args}
        if based_on is not None:
            mtime = based_on
        if mtime is not None:
            args["if_match"] = repr(float(mtime))
        try:
            self.last = apo_call(tool, args) or {}
        except ApoError as e:
            if "stale" in str(e).lower():
                raise ApoError(f"'{rel}' changed since it was read; read it again and retry") from e
            raise
        after, _ = self._raw(rel)
        return render_diff(rel, before or "", after or "", what)

    def _edit(self, rel: str, args: dict, what: str) -> tuple[str, str]:
        """One edit_note call; returns (diff, the engine's detail sentence)."""
        out = self._write(rel, "edit_note", args, what)
        rebuilt = [f.get("why") or f.get("message", "") for f in self.last.get("hints") or self.last.get("flaws") or []
                   if f.get("code") == "field.computed"]
        if rebuilt:
            out += "\n" + "; ".join(rebuilt) + "."
        return out, str(self.last.get("detail") or "")

    # -- the prose operations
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
            lines.append(f"- {h.get('path') or h.get('source')}{head}\n  {snip}")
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
        # force: the whole text. Without it the engine sends a preview of a large note.
        args = {"vault": self.s.vault, "path": rel, "fields": [], "force": True}
        if heading:
            args["heading"] = heading
        d = apo_call("read_note", args)
        body = d.get("content", "")
        if d.get("truncated") or d.get("preview_truncated"):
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

    def types(self) -> dict:
        """The engine's type-discovery report for this vault (read-only)."""
        # The whole report: the MCP reply is paged and omits the draft by default.
        d = apo_call("vault", {"request": {"action": "types", "vault": self.s.vault,
                                           "full": True, "limit": None}})
        if not d.get("ok"):
            raise ApoError(d.get("message") or d.get("error") or "types failed")
        return d

    def list_notes(self, folder: str, query: str | None = None, fields: list[str] | None = None,
                   max_lines: int = 400) -> str:
        f = self.s.rel(folder).rstrip("/")
        self.s.check_read(f + "/")
        fields = [x for x in (fields or []) if x]
        # Only the requested fields, as JSON. The engine cuts a text cell over 2,000
        # chars, and cut JSON cannot be parsed, so each note's JSON comes in pieces:
        # one row per piece, almost always one per note.
        # Any key is allowed, so keys go in as hex: `query` scans the SQL for ";" and view names.
        def lit(s: str) -> str:
            return f"CAST(X'{s.encode().hex()}' AS TEXT)"

        def value(k: str) -> str:
            exact = f"fm -> {lit('$.' + json.dumps(k, ensure_ascii=False))}"
            if re.fullmatch(r"[A-Za-z0-9_. -]+", k):
                return f"json({exact})"
            # SQLite before 3.50 or so may not match a path to a key stored with escapes
            # ("f\u00e4llig"). json_each does, but it rounds a number to 15 digits.
            return (f"json(coalesce({exact}, (SELECT CASE type WHEN 'text' THEN json_quote(value) WHEN 'true' THEN 'true' "
                    "WHEN 'false' THEN 'false' WHEN 'null' THEN 'null' ELSE value END "
                    f"FROM json_each(fm) WHERE key = {lit(k)})))")

        try:
            pick = "json_object(" + ", ".join(f"{lit(k)}, {value(k)}" for k in fields) + ")"
        except UnicodeEncodeError as e:
            raise ApoError(f"not a field name: {e.object!r}") from e
        size, pieces, offset = 2000, {}, 0
        like = (f + "/").replace("'", "''").replace("%", "\\%").replace("_", "\\_") + "%"
        while True:
            d = apo_call("query", {"vaults": [self.s.vault], "limit": 1000, "sql":
                         "WITH RECURSIVE picked(path, j) AS MATERIALIZED ("
                         f"SELECT path, {pick} FROM notes WHERE vault = '{self.s.vault.replace(chr(39), chr(39) * 2)}' "
                         f"AND path LIKE '{like}' ESCAPE '\\' AND path LIKE '%.md'), "
                         "cut(path, n, piece, rest) AS ("
                         f"SELECT path, 0, substr(j, 1, {size}), substr(j, {size + 1}) FROM picked UNION ALL "
                         f"SELECT path, n + 1, substr(rest, 1, {size}), substr(rest, {size + 1}) FROM cut WHERE rest <> '') "
                         "SELECT path, piece FROM cut ORDER BY path COLLATE BINARY, n "
                         f"LIMIT 1000 OFFSET {offset}"})
            if d.get("ok") is False:
                raise ApoError(d.get("message") or d.get("error") or "query failed")
            batch = d.get("rows") or []
            for path, piece in batch:
                pieces.setdefault(path, []).append(piece or "")
            offset += len(batch)
            if not d.get("truncated") and len(batch) < 1000 or not batch:
                break
        try:
            notes = [{"path": p, "frontmatter": json.loads("".join(parts) or "{}")} for p, parts in pieces.items()]
        except json.JSONDecodeError as e:  # a note was re-indexed between two pages
            raise ApoError(f"the notes in {f}/ changed while they were being listed; run it again") from e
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
        return self._write_lines(rel, fm, new_lines, what, same_count=len(new) == end - start + 1,
                                 based_on=mtime)

    def insert_after(self, path: str, anchor: str, text: str) -> str:
        """Insert text after the one line that matches anchor (its text, quoted by the caller)."""
        rel = self.s.rel(path)
        self.s.check_write(rel)
        out, detail = self._edit(rel, {"edits": [{"after": anchor, "new": text}]}, "inserted text")
        self.seen.pop(rel, None)
        return out + f"\n{detail[:1].upper() + detail[1:]}. Line numbers have changed: read the note again before another line edit."

    def check_not_a_list_item(self, path: str, heading: str | None, text: str, position: str | None = None) -> None:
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
                where = {"start": " with position first (it goes at the top, as asked)",
                         "end": " with position last (it goes at the bottom, as asked)"}.get(position or "", "")
                raise ApoError(f"section '{heading}' has a {blk[0]}: use add_item{where} to add this, so it lands "
                               "in the right place and format")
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
        """Add one item to the list or table under a heading; the engine decides where it goes."""
        rel = self.s.rel(path)
        self.s.check_write(rel)
        item = (item or "").strip("\n")
        if not re.match(r"^\s*(?:[-*+]\s|\d+[.)]\s|\|)", item):
            # edit_note routes a list item or table row under a heading to that list/table, in order
            item = ("| " if self._section_kind(rel, heading) == "table" else "- ") + item
        args = {"append": item, "heading": heading}
        if position in ("first", "last"):
            args["position"] = {"first": "start", "last": "end"}[position]
        out, detail = self._edit(rel, args, f"added an item under '{heading}'")
        if self.last.get("noop") or detail.startswith("NO CHANGE"):
            why = detail[len("NO CHANGE: "):] if detail.startswith("NO CHANGE: ") else detail
            return f"NO CHANGE to {rel}: {why}"
        self.seen.pop(rel, None)
        return out + "\nLine numbers have changed: read the note again before another line edit.\nPlacement: " + detail

    def _section_kind(self, rel: str, heading: str) -> str | None:
        try:
            _, lines, _ = self._body_lines(rel)
            lo, hi = find_heading_span(lines, heading)
        except ApoError:
            return None
        blk = find_list_block(lines, lo, hi)
        return blk[0] if blk else None

    def set_field(self, path: str, name: str, value=None, action: str = "set") -> str:
        if action not in ("set", "add", "remove"):
            raise ApoError("action must be set, add or remove")
        remove, add = action == "remove", action == "add"
        rel = self.s.rel(path)
        self.s.check_write(rel)
        name = (name or "").strip()
        if not name:
            raise ApoError("field name is required")
        raw, mtime = self._raw(rel)
        if raw is None:
            raise ApoError(f"note not found: {rel}")
        fields = self._fields(rel)
        ref = find_field(fields, name)
        found, old = ref.found, ref.value

        def check_locks(after: object = None) -> None:
            if lock := locked_by(fields, ref, self.s.locked_fields, after, remove=remove, adding=add):
                what = f"field '{name}'" if lock == name else f"field '{lock}', which this edit of '{name}' would change,"
                raise ApoError(f"{what} is locked here (another tool maintains it)")

        if remove:
            check_locks()
            if not found:
                return f"NO CHANGE to {rel}: it has no field '{name}'."
            patch = {ref.path: None}
        else:
            if value is None:
                raise ApoError("value is required (or action=remove)")
            if add:
                # Add to a list field, keeping what is there and skipping duplicates.
                cur = old
                if cur is not None and not isinstance(cur, list):
                    raise ApoError(f"field '{name}' is not a list ({json.dumps(cur, ensure_ascii=False)}); set it instead")
                items = value if isinstance(value, list) else [value]
                value = list(cur or []) + [v for v in items if not any(same_json(v, c) for c in cur or [])]
            check_locks(value)
            # frontmatter_patch merges objects; "set" replaces the value.
            patch = {ref.path: replacing_patch(old, value)}
        args = {"vault": self.s.vault, "path": rel, "frontmatter_patch": patch}
        if mtime is not None:
            args["if_match"] = repr(float(mtime))
        try:
            self.last_patch = apo_call("edit_note", args)
        except ApoError as e:
            if "stale" in str(e).lower():
                raise ApoError(f"'{rel}' changed since it was read; read it again and retry") from e
            raise
        now = find_field(self._fields(rel), name)
        new = now.value
        if not now.found and not remove:
            new = value  # todos[id=a] set to an object with another id: the path no longer finds it
        if found and not remove and same_json(old, new):
            return f"NO CHANGE to {rel}: field '{name}' was already {json.dumps(new, ensure_ascii=False)}."
        last = self.last_patch or {}
        rebuilt = [f.get("why") or f.get("message", "") for f in last.get("hints") or last.get("flaws") or []
                   if f.get("code") == "field.computed"]
        extra = ("\n" + "; ".join(rebuilt) + ".") if rebuilt else ""
        if self.seen.get(rel) == mtime:  # fields changed, body lines did not move
            self.seen[rel] = self._raw(rel)[1]
        fmt = lambda v: json.dumps(v, ensure_ascii=False)  # noqa: E731
        if remove:
            return f"CHANGED {rel}: removed field '{name}' (was {fmt(old)})." + extra
        if not found:
            return f"CHANGED {rel}: added field '{name}': {fmt(new)}." + extra
        return f"CHANGED {rel}: field '{name}': {fmt(old)} → {fmt(new)}." + extra

    def insert(self, path: str, text: str, heading: str | None = None, position: str = "end") -> str:
        rel = self.s.rel(path)
        if position not in ("start", "end"):
            raise ApoError("position must be 'start' or 'end'")
        body = tighten_list((text or "").strip("\n"))
        if not body.strip():
            raise ApoError("text is empty")
        if not heading and self._raw(rel)[0] is None:
            # New note: write_note gives a clean body. An append to a missing note
            # pads the top with blank lines (our separator plus the engine's).
            self.s.check_write(rel)
            return self._write(rel, "write_note", {"content": body + "\n"}, "new note", allow_create=True)
        args: dict = {"append": body, "position": position}  # the engine adds the blank lines between blocks
        where = f"{position} of note"
        if heading:
            args["heading"] = heading
            where = f"{position} of section '{heading}'"
        return self._write(rel, "edit_note", args, f"inserted at {where}")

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
        # The engine counts and scopes: "all" replaces every occurrence, and an
        # unscoped replace is body-only, so frontmatter is never edited here.
        if all:
            edits = [{"old": variant, "new": replace, "all": True} for variant in variants]
        else:  # the engine takes only an unambiguous match, so send the first one with its context
            first = next(iter(variants))
            old = first_match_with_context(scope_text, first)
            edits = [{"old": old, "new": replace + old[len(first):]}]
        args: dict = {"edits": edits}
        if heading:
            args["heading"] = heading
        return self._write(rel, "edit_note", args, what)

    def rewrite_section(self, path: str, heading: str, text: str) -> str:
        rel = self.s.rel(path)
        if not heading:
            raise ApoError("heading is required (rewrite_section only replaces one section's body)")
        body = tighten_list((text or "").strip("\n"))
        if not body.strip():
            raise ApoError("text is empty; refusing to blank a section")
        if re.match(r"^#{1,6}\s", body):
            raise ApoError("text must be the section body only, without the heading line")
        self.s.check_write(rel)
        fm, lines, mtime = self._body_lines(rel)
        lo, hi = find_heading_span(lines, heading)
        tail = [""] if hi < len(lines) else []
        new_lines = lines[:lo] + [""] + body.split("\n") + tail + lines[hi:]
        return self._write_lines(rel, fm, new_lines, f"rewrote section '{heading}'", same_count=False,
                                 based_on=mtime)

    def _scope_text(self, rel: str, heading: str | None) -> str:
        """The text a replace may change: the body, or a section without its heading line."""
        args = {"vault": self.s.vault, "path": rel, "fields": [], "force": True}
        if heading:
            args["heading"] = heading
        text = apo_call("read_note", args).get("content", "")
        if heading and re.match(r"#{1,6}\s", text):
            text = text.partition("\n")[2]
        return text


def first_match_with_context(text: str, find: str) -> str:
    """The first ``find`` in ``text``, plus as much of what follows as makes it unique.

    Terminates: everything from the first match to the end of ``text`` occurs once.
    """
    at, extra = text.index(find), 0
    while True:
        old = text[at:at + len(find) + extra]
        if text.count(old) == 1:
            return old
        extra = extra * 2 or 16


_FIELD_STEP_RE = re.compile(r'"(?:[^"\\]|\\.)*"|\[\w+=[^\]]+\]|[^.\[\]"]+')


@dataclass
class FieldRef:
    """Where a field name or path (``a.b``, ``a.0``, ``a[id=x].b``, ``a."b.c"``) points in one note."""

    path: str  # the name to send to the engine
    at: tuple  # the keys and list positions it goes through; an unmatched ``[id=x]`` stays as written
    found: bool = False
    value: object = None
    ambiguous: int = 0  # how many of ``at`` lead to a list where several items match an ``[id=x]``


def shown_name(key: object) -> object:
    """A key as ``read`` shows it. YAML reads a bare ``on`` as true and ``10:30`` as 630 (base 60)."""
    if not isinstance(key, str):
        return key
    word = key.lower()
    if key in (word, word.title(), word.upper()) and word in ("yes", "on", "true", "no", "off", "false"):
        return "true" if word in ("yes", "on", "true") else "false"
    m = re.fullmatch(r"([-+]?)(\d[\d_]*(?::[0-5]?\d)+)(\.[\d_]*)?", key)
    if not m or (m[2][0] == "0" and m[3] is None):
        return key
    total = 0
    for part in m[2].replace("_", "").split(":"):
        total = total * 60 + int(part)
    number = total + float("0" + m[3].replace("_", "") + "0") if m[3] else total
    return str(-number if m[1] == "-" else number)


def find_field(fields: dict, name: str) -> FieldRef:
    """Resolve ``name`` against the note. A field the note has under exactly this name wins."""
    for key in (name, shown_name(name)):
        if key in fields:
            return FieldRef(key, (key,), True, fields[key])
    steps = _FIELD_STEP_RE.findall(name)
    if "".join(s if s[0] == "[" else "." + s for s in steps)[1:] != name or any(s != s.strip() for s in steps):
        return FieldRef(name, (name,))  # not a path: the engine decides
    if steps[0].isdecimal() and steps[0] not in fields:
        return FieldRef(name, (name,))  # 3.11: a new key, not a path
    cur: object = fields
    found, path, at, ambiguous, stray_index = True, "", [], 0, False
    for i, step in enumerate(steps):
        hit, nxt = False, None
        if step[0] == "[":
            sel, want = step[1:-1].split("=", 1)
            hits = [i for i, x in enumerate(cur) if isinstance(x, dict) and same_id(x.get(sel), want)] if isinstance(cur, list) else []
            hit = len(hits) == 1
            ambiguous = ambiguous or (len(at) if len(hits) > 1 else 0)
            nxt = cur[hits[0]] if hit else None
            path += step
            at.append(hits[0] if hit else step)
        else:
            try:
                key = json.loads(step, strict=False) if step[0] == '"' else step
            except ValueError:
                return FieldRef(name, (name,))  # a bad quoted key: the engine refuses it
            if isinstance(cur, dict) and key not in cur and shown_name(key) in cur:
                key = shown_name(key)
            index = step.isdecimal() and bool(at) and not isinstance(cur, dict)
            if index and not found and steps[0].isdecimal():
                return FieldRef(name, (name,))  # 3.11.2, though the note has a field 3
            # meta.3.1 with no meta.3: the second number has no list to index
            stray_index = stray_index or (index and not found and steps[i - 1].isdecimal())
            bare = index or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key)
            path += ("." if path else "") + (key if bare else json.dumps(key, ensure_ascii=False))
            at.append(int(key) if index else key)
            if isinstance(cur, dict):
                hit, nxt = key in cur, cur.get(key)
            elif index and isinstance(cur, list) and int(key) < len(cur):
                hit, nxt = True, cur[int(key)]
        found, cur = found and hit, nxt
    if path in fields:  # the note also has a key written like this path: quote a step to mean the path
        path = json.dumps(at[0], ensure_ascii=False) + path[len(at[0]):]
    return FieldRef(name if stray_index else path, tuple(at), found, cur if found else None, ambiguous)


def same_id(value: object, want: str) -> bool:
    """The engine's rule for ``[id=x]``: text matches exactly, other values by how they read."""
    return value == want if isinstance(value, str) else str(value).strip().lower() == want.strip().lower()


def edited(fields: dict, ref: FieldRef, value: object, remove: bool) -> dict:
    """``fields`` as they will be once the edit lands: missing holders are made, short lists padded."""
    out = copy.deepcopy(fields)
    holder: object = out
    for i, key in enumerate(ref.at):
        last = i == len(ref.at) - 1
        if isinstance(holder, list) and isinstance(key, int):
            if key >= len(holder):
                if remove:
                    return fields
                holder += [None if last else {} for _ in range(key + 1 - len(holder))]
        elif not isinstance(holder, dict) or isinstance(key, int):
            return fields  # the engine refuses this path
        elif key not in holder:
            if remove:
                return fields
            holder[key] = None if last else [] if isinstance(ref.at[i + 1], int) else {}
        if not last:
            holder = holder[key]
        elif remove:
            del holder[key]
        else:
            holder[key] = value
    return out


def locked_by(fields: dict, target: FieldRef, locks: list[str], value: object, *, remove: bool = False,
              adding: bool = False) -> str | None:
    """The lock an edit would break, or None.

    A lock covers its field under any name, what is inside it and what holds it. It also stops
    an edit elsewhere that changes what the lock points at: removing an earlier list item, or
    adding a second item with a locked id. Adding to a list is otherwise fine when only
    something inside the list is locked.
    """
    if not locks:
        return None
    after = edited(fields, target, value, remove)
    aim = tuple(map(shown_name, target.at))
    for lock in locks:
        was, now = find_field(fields, lock), find_field(after, lock)
        if was.found != now.found or not same_json(was.value, now.value):
            return lock
        for at in (was.at, (lock,)):  # (lock,): the name as a key, even if the note lacks it
            at = tuple(map(shown_name, at))
            if was.ambiguous:  # it could be any item: the whole list is locked
                at = at[:was.ambiguous]
            n = min(len(at), len(aim))
            if at[:n] == aim[:n] and not (adding and len(at) > n and not was.ambiguous):
                return lock
    return None


def same_json(a: object, b: object) -> bool:
    """Equal as JSON: unlike ``==``, 1, 1.0 and true differ."""
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def replacing_patch(old: object, new: object) -> object:
    """The JSON Merge Patch value that turns ``old`` into exactly ``new``."""
    if not isinstance(new, dict):
        return new
    if any(v is None for v in new.values()):
        raise ApoError("an object value cannot hold null: leave the key out")
    was = old if isinstance(old, dict) else {}
    return {**{k: None for k in was if k not in new}, **{k: replacing_patch(was.get(k), v) for k, v in new.items()}}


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


def _squash(t: str) -> str:
    return " ".join(t.strip().lower().split())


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
                         "description": "Optional. auto (default) = where it belongs. first or last when the user names "
                                        "a spot: top, bottom, pin, first, last."},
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


_TRUE = {"true", "1", "yes", "on"}
_FALSE = {"false", "0", "no", "off", ""}


def check_args(name: str, a: dict) -> dict:
    """Small models send "false" for false and invent arguments. Booleans given as
    strings are parsed; an argument the tool doesn't take is refused with the valid ones."""
    tool = next((t for t in TOOLS if t["name"] == name), None)
    if tool is None:
        return a
    props = tool["inputSchema"].get("properties") or {}
    unknown = sorted(k for k in a if k not in props)
    if unknown:
        raise ApoError(f"{name} does not take {', '.join(unknown)}; its arguments are: {', '.join(props)}")
    out = dict(a)
    for k, v in a.items():
        if props[k].get("type") == "boolean" and isinstance(v, str):
            low = v.strip().lower()
            if low in _TRUE:
                out[k] = True
            elif low in _FALSE:
                out[k] = False
            else:
                raise ApoError(f"{k} must be true or false (got {v!r})")
        elif props[k].get("type") == "integer" and isinstance(v, str):
            if not re.fullmatch(r"-?\d+", v.strip()):
                raise ApoError(f"{k} must be a whole number (got {v!r})")
            out[k] = int(v)
    return out


def dispatch(ops: Ops, name: str, a: dict) -> str:
    a = check_args(name, a)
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
        ops.s.check_write(ops.s.rel(a["path"]))  # scope first: the guard below reads the note
        ops.check_not_a_list_item(a["path"], a.get("heading"), a["text"], a.get("position"))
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
        except Exception as e:  # never let one bad call take the stdio server down
            text, err = f"ERROR: {type(e).__name__}: {e}", True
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
            f"Known vaults: {', '.join(sorted(roots))} (at {_MCP_URL}; a vault served by another "
            f"engine names it in {ENGINE_FILE} at its root, or set APO_MCP_URL)"
        )
    return Resolved(found[0], roots[found[0]], "current directory", cwd)


def forward_remote(argv: list[str]) -> int:
    """`apo call|tools` moved to `apo-engine call|tools`; keep old callers working."""
    print(f"apo: `apo {argv[0]}` is deprecated, use `apo-engine {argv[0]}`", file=sys.stderr)
    try:
        os.execvp(ENGINE_BIN, [ENGINE_BIN, *argv])
    except FileNotFoundError:
        print(f"apo: {ENGINE_BIN} not found — run `just setup` in the Apo repo", file=sys.stderr)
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
    ty = sub.add_parser("types", help="find types forming in the notes and drift from them (recommends only)")
    ty.add_argument("--json", action="store_true", help="print the full report as JSON")
    ty.add_argument("--contract", action="store_true", help="print only the draft contract")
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
        engine_source = use_engine_for_dir(cwd)
        res = resolve_vault(args.vault, os.environ.get("APO_VAULT"), cwd, vault_roots())
        if args.cmd == "vault":
            print(f"{res.vault}\t{res.root}\t(from {res.source})\tengine {_MCP_URL} (from {engine_source})")
            return 0
        vid, root = res.vault, res.root
        ops = Ops(Scope(vid))
        P = lambda p: cli_path(p, "", root, res.base_dir)  # noqa: E731

        if args.cmd == "search":
            folder = P(args.folder) if args.folder else None
            out = ops.search(args.query, folder, args.limit)
        elif args.cmd == "ls":
            out = ops.list_notes(P(args.folder), args.query, args.fields)
        elif args.cmd == "types":
            rep = ops.types()
            out = (json.dumps(rep, indent=2, ensure_ascii=False) if args.json
                   else rep["draft_contract"] if args.contract else format_types(rep))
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
