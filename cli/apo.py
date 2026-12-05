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
    def __init__(self, scope: Scope):
        self.s = scope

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

    def read(self, path: str, heading: str | None = None, outline: bool = False) -> str:
        rel = self.s.rel(path)
        self.s.check_read(rel)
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
            "folder": {"type": "string", "description": "Optional folder to search in."},
            "limit": {"type": "integer", "description": "Max results (default 5)."},
        }, "required": ["query"]},
    },
    {
        "name": "read",
        "description": "Read a note, one section of it (heading), or just its list of headings (outline=true).",
        "inputSchema": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Note path, e.g. folder/note.md"},
            "heading": {"type": "string", "description": "Optional: read only this section (heading text without #)."},
            "outline": {"type": "boolean", "description": "true = list the note's headings only."},
        }, "required": ["path"]},
    },
    {
        "name": "replace_text",
        "description": "Replace exact wording in a note, everywhere it occurs (or only in one section). Use for renames and phrase fixes.",
        "inputSchema": {"type": "object", "properties": {
            "path": {"type": "string"},
            "find": {"type": "string", "description": "Exact text to find."},
            "replace": {"type": "string", "description": "Replacement text."},
            "heading": {"type": "string", "description": "Optional: only inside this section."},
            "ignore_case": {"type": "boolean", "description": "true = also match other capitalizations."},
        }, "required": ["path", "find", "replace"]},
    },
    {
        "name": "insert",
        "description": "Add new text to a note: at the start or end of a section (heading), or at the end of the note. Never removes anything.",
        "inputSchema": {"type": "object", "properties": {
            "path": {"type": "string"},
            "text": {"type": "string", "description": "The new text only."},
            "heading": {"type": "string", "description": "Section to add to (heading text without #). Omit for end of note."},
            "position": {"type": "string", "enum": ["start", "end"], "description": "start = right under the heading."},
        }, "required": ["path", "text"]},
    },
    {
        "name": "rewrite_section",
        "description": "Replace the body of ONE section with new text. The heading line stays. Read the section first.",
        "inputSchema": {"type": "object", "properties": {
            "path": {"type": "string"},
            "heading": {"type": "string", "description": "Section heading text without #."},
            "text": {"type": "string", "description": "The complete new body for that section, without the heading line."},
        }, "required": ["path", "heading", "text"]},
    },
]

INSTRUCTIONS = (
    "Notes tools for one vault. Find with search, look before editing with read "
    "(outline=true shows headings). Change wording with replace_text; add text with insert; "
    "rewrite_section only when a whole section must change. Each change returns the actual diff: "
    "report only what the diffs show, and if a tool says NO CHANGE or returns an error, say so."
)


def dispatch(ops: Ops, name: str, a: dict) -> str:
    if name == "search":
        return ops.search(a["query"], a.get("folder"), a.get("limit", 5))
    if name == "read":
        return ops.read(a["path"], a.get("heading"), bool(a.get("outline", False)))
    if name == "replace_text":
        return ops.replace_text(a["path"], a["find"], a["replace"], a.get("heading"),
                                ignore_case=bool(a.get("ignore_case", False)))
    if name == "insert":
        return ops.insert(a["path"], a["text"], a.get("heading"), a.get("position", "end"))
    if name == "rewrite_section":
        return ops.rewrite_section(a["path"], a["heading"], a["text"])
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
    r = sub.add_parser("read", help="read a note, one section, or its outline")
    r.add_argument("path"); r.add_argument("--heading"); r.add_argument("--outline", action="store_true")
    i = sub.add_parser("insert", help="add text at the start/end of a section, or end of the note")
    i.add_argument("path"); i.add_argument("--text", help="text, or '-'/omitted for stdin")
    i.add_argument("--heading"); i.add_argument("--position", choices=["start", "end"], default="end")
    t = sub.add_parser("replace", help="replace exact wording (all occurrences unless --first)")
    t.add_argument("path"); t.add_argument("find"); t.add_argument("replace")
    t.add_argument("--heading"); t.add_argument("--first", action="store_true", help="only the first occurrence")
    t.add_argument("-i", "--ignore-case", action="store_true")
    w = sub.add_parser("rewrite", help="replace one section's body")
    w.add_argument("path"); w.add_argument("heading"); w.add_argument("--text", help="text, or '-'/omitted for stdin")
    m = sub.add_parser("mcp", help="run as a stdio MCP server pinned to one vault")
    m.add_argument("--write-prefix", action="append", required=True,
                   help="folder the model may change (repeatable; '.' = whole vault)")
    m.add_argument("--read-prefix", action="append", help="folder the model may read (repeatable; default whole vault)")
    return ap


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv and argv[0] in REMOTE_VERBS:
        return forward_remote(argv)
    args = build_parser().parse_args(argv)

    try:
        if args.cmd == "mcp":
            vid = args.vault or os.environ.get("APO_VAULT")
            if not vid:
                raise ApoError("mcp mode needs --vault (or $APO_VAULT): an agent's vault is never guessed from cwd")
            scope = Scope(vid, args.write_prefix, args.read_prefix or [""])
            serve_mcp(Ops(scope))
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
        elif args.cmd == "read":
            out = ops.read(P(args.path), args.heading, args.outline)
        elif args.cmd == "insert":
            out = ops.insert(P(args.path), read_text_arg(args.text), args.heading, args.position)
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
