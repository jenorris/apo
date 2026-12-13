"""``apo-local`` — vault-facing CLI mirroring the FastMCP note/vault tools.

Calls straight into :mod:`apo_engine.ops` (shared index.db, no daemon) — the
same backend ``engine/mcp/server.py``'s ``@mcp.tool`` functions call, so
behavior (concurrency guards, OKF validation, region hashes) matches the MCP
surface exactly. This is the human/shell-facing sibling of ``apo-engine``
(index/watch/serve/admin) — it exposes the 10 vault-facing tools:
read_note, search_notes, write_note, append_note, patch_note, patch_table,
graph_neighbors, filter_notes, backlinks, history — plus graph-export (the
``vault(action=export)`` link graph). It does NOT expose
apo_admin, vault (registry/desk-project), index, serve, watch,
okf, search-eval, or desk-project — those stay on apo-engine
or the MCP apo_admin tool.

Output default is JSON on stdout (one dict, matching the MCP tool's return
shape) so this composes in shell pipelines. ``--text``/``--oneline`` switch
to a human-readable rendering instead. Mutations (write/append/patch/
patch-table) always print a unified diff to stderr on success, independent
of output mode, so stdout stays parseable while a human still sees the
change.
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter, ValidationError

from . import __version__
from . import ops as apo_ops
from . import tool_metrics
from . import vaults
from .patch_ops import PatchNoteOp, PatchNotesItem, TablePatchOp
from .validation_hints import format_tool_validation_error


# --------------------------------------------------------------------------- #
# Input helpers
# --------------------------------------------------------------------------- #


def _read_stdin() -> str:
    return sys.stdin.read()


def _resolve_text_arg(value: str | None) -> str | None:
    """Resolve a body/text CLI value: '-' or omitted (piped stdin) reads stdin."""
    if value == "-":
        return _read_stdin()
    if value is not None:
        return value
    if not sys.stdin.isatty():
        data = _read_stdin()
        return data if data else None
    return None


def _load_json_arg(value: str | None) -> Any:
    """Parse a JSON CLI value: literal JSON, '-' for stdin, or @path for a file."""
    if value is None:
        raw = _read_stdin()
    elif value == "-":
        raw = _read_stdin()
    elif value.startswith("@"):
        with open(value[1:], encoding="utf-8") as f:
            raw = f.read()
    else:
        raw = value
    try:
        return json.loads(raw)
    except json.JSONDecodeError as e:
        raise SystemExit(f"error: invalid JSON: {e}")


def _validate(adapter: TypeAdapter, raw: Any, *, tool_name: str) -> Any:
    """Validate raw JSON through the same pydantic model MCP validates against.

    Raises SystemExit with the same agent-actionable hint text
    ``AgentValidationMiddleware`` gives MCP callers on a schema mismatch, so
    CLI and MCP error quality match instead of the CLI falling through to
    whatever raw exception ``ops.py`` happens to raise deeper in the stack.
    """
    try:
        return adapter.validate_python(raw)
    except ValidationError as e:
        raise SystemExit(f"error: {format_tool_validation_error(tool_name, e)}")


def _parse_kv_where(pairs: list[str]) -> dict[str, Any]:
    where: dict[str, Any] = {}
    for pair in pairs:
        if "=" not in pair:
            raise SystemExit(f"error: expected key=value, got {pair!r}")
        key, _, raw = pair.partition("=")
        key = key.strip()
        try:
            where[key] = json.loads(raw)
        except json.JSONDecodeError:
            where[key] = raw
    return where


# --------------------------------------------------------------------------- #
# Output helpers
# --------------------------------------------------------------------------- #


def _exit_code(result: dict[str, Any]) -> int:
    if result.get("ok"):
        return 0
    if result.get("error") == "not_found":
        return 2
    return 1


def _print_json(result: dict[str, Any]) -> None:
    print(json.dumps(result, indent=2, default=str))
    # Deprecation codes reach stderr through the apo.deprecation logger (once per code).


def _raw_text(path: str, vault: str) -> str:
    if not path:
        return ""
    r = apo_ops.read_note(path, raw=True, vault=vault)
    return (r.get("content") or "") if r.get("ok") else ""


def _print_diff(path: str, before: str, after: str) -> None:
    if before == after:
        return
    diff = difflib.unified_diff(
        before.splitlines(keepends=True),
        after.splitlines(keepends=True),
        fromfile=f"a/{path}",
        tofile=f"b/{path}",
    )
    text = "".join(diff)
    if text:
        print(text, file=sys.stderr, end="" if text.endswith("\n") else "\n")


def _snippet(text: str, n: int = 280) -> str:
    flat = " ".join((text or "").split())
    return flat[:n] + ("…" if len(flat) > n else "")


def _render(cmd: str, result: dict[str, Any], args: argparse.Namespace) -> None:
    """Human-readable rendering for --text/--oneline. Errors always render plainly."""
    if not result.get("ok"):
        msg = result.get("message") or result.get("error") or "error"
        print(f"error: {result.get('error', 'error')}: {msg}", file=sys.stderr)
        return

    oneline = getattr(args, "oneline", False)

    if cmd == "search":
        rows = result.get("results", [])
        if oneline:
            for r in rows:
                print(f"{r.get('score', 0):.3f}\t{r.get('source', '')}\t{r.get('heading') or ''}")
        else:
            if not rows:
                print("(no results)")
            for i, r in enumerate(rows, 1):
                crumb = f"  ⟩ {r['heading']}" if r.get("heading") else ""
                print(f"\n{i}. [{r.get('score', 0):.3f}] {r.get('source', '')}{crumb}")
                print(f"   {_snippet(r.get('content') or '')}")
            if result.get("has_more"):
                print("\n(more results — pass --offset)")

    elif cmd == "filter":
        notes = result.get("notes", [])
        if oneline:
            for n in notes:
                print(f"{n.get('path', '')}\t{n.get('modified', '')}")
        else:
            if not notes:
                print("(no notes)")
            for n in notes:
                print(f"{n.get('path', '')}  ({n.get('modified', '')})")
                for k, v in (n.get("frontmatter") or {}).items():
                    print(f"    {k}: {v}")
            if result.get("has_more"):
                print("\n(more — pass --offset)")

    elif cmd == "backlinks":
        rows = result.get("backlinks", [])
        if oneline:
            for r in rows:
                print(f"{r.get('path', '')}:{r.get('line', '')}")
        else:
            if not rows:
                print("(no backlinks)")
            for r in rows:
                print(f"{r.get('path', '')}:{r.get('line', '')}  {_snippet(r.get('text') or '')}")

    elif cmd == "graph-neighbors":
        nodes = result.get("nodes", [])
        edges = result.get("edges", [])
        if oneline:
            for n in nodes:
                print(n)
        else:
            print(f"nodes ({len(nodes)}):")
            for n in nodes:
                print(f"  {n}")
            print(f"edges ({len(edges)}):")
            for e in edges:
                print(
                    f"  {e.get('from', '')} -> {e.get('to', '')} "
                    f"[{e.get('direction', '')} {e.get('kind', '')} {e.get('status', '')}]"
                )

    elif cmd == "history":
        commits = result.get("commits")
        if commits is not None:
            if oneline:
                for c in commits:
                    print(f"{c.get('hash', '')[:10]}\t{c.get('date', '')}\t{c.get('subject', '')}")
            else:
                if not commits:
                    print("(no commits)")
                for c in commits:
                    print(f"{c.get('hash', '')[:10]}  {c.get('date', '')}  {c.get('author', '')}")
                    print(f"    {c.get('subject', '')}")
        else:
            notes = result.get("notes") or []
            if oneline:
                for n in notes:
                    print(f"{n.get('path', '')}\t{n.get('modified', '')}")
            else:
                if not notes:
                    print("(no notes)")
                for n in notes:
                    print(f"{n.get('path', '')}  ({n.get('modified', '')})")

    elif cmd == "read":
        content = result.get("content")
        if content is not None:
            print(content, end="" if content.endswith("\n") else "\n")
        elif "sections" in result:
            for s in result.get("sections") or []:
                print(f"# {s.get('title', '')}")
        else:
            _print_json(result)

    elif cmd in ("write", "append", "patch", "patch-table"):
        bits = [f"ok {result.get('path', '')}"]
        if result.get("action"):
            bits.append(str(result["action"]))
        if result.get("applied") is not None:
            bits.append(f"applied={result['applied']}")
        if result.get("failed"):
            bits.append(f"failed={result['failed']}")
        if result.get("dry_run"):
            bits.append("(dry-run)")
        print(" ".join(bits))
        if result.get("warning"):
            print(f"warning: {result['warning']}", file=sys.stderr)

    else:
        _print_json(result)


_INVOKED_AT: float | None = None


def _record_cli_metrics(cmd: str, args: argparse.Namespace, result: dict[str, Any]) -> None:
    """Best-effort tool-metrics event for a CLI invocation, tagged surface="cli".

    Mirrors what ``ToolMetricsMiddleware`` records for MCP calls so `apo-local`
    usage isn't invisible to whatever habit-KPI reads that table. Never raises —
    a metrics-recording failure must not affect the command's own exit code.
    """
    try:
        duration_ms = (time.perf_counter() - _INVOKED_AT) * 1000.0 if _INVOKED_AT else 0.0
        default, bindings = vaults.load_bindings()
        key = (getattr(args, "vault", "") or "").strip() or default
        binding = bindings.get(key)
        vault_root = binding.root if binding else None
        vault_id = binding.name if binding else key
        collection = binding.collection if binding else ""
        ok = bool(result.get("ok"))
        tool_metrics.record_call(
            collection=collection,
            tool=cmd.replace("-", "_"),
            ok=ok,
            error=None if ok else str(result.get("error") or "unknown"),
            duration_ms=duration_ms,
            vault_id=vault_id,
            vault_root=vault_root,
            surface="cli",
        )
    except Exception:
        pass


def _guard(args: argparse.Namespace) -> float | None:
    """--expected-modified, or its 0.45 name --expected-mtime (forward_compat)."""
    from apo_engine import forward_compat

    value, refused, old = forward_compat.resolve_guard(
        args.expected_mtime, getattr(args, "expected_modified", None)
    )
    if refused is not None:
        _print_json(refused)
        raise SystemExit(1)
    args.old_guard_name = old
    return value


def _emit(cmd: str, result: dict[str, Any], args: argparse.Namespace) -> int:
    from apo_engine import deprecations, forward_compat

    forward_compat.add_reply_twins(result)
    if getattr(args, "old_guard_name", False) and isinstance(result, dict):
        deprecations.mark(result, "write_guard.expected_mtime", tool=cmd, surface="cli")
    if getattr(args, "text", False) or getattr(args, "oneline", False):
        _render(cmd, result, args)
    else:
        _print_json(result)
    _record_cli_metrics(cmd, args, result)
    return _exit_code(result)


def _diffed_mutation(
    path: str, vault: str, dry_run: bool, result: dict[str, Any], before: str, no_diff: bool = False
) -> None:
    if no_diff:
        return
    if result.get("ok") and not dry_run:
        after = _raw_text(path, vault)
        _print_diff(path, before, after)


# --------------------------------------------------------------------------- #
# Commands
# --------------------------------------------------------------------------- #


def _cmd_read(args: argparse.Namespace) -> int:
    result = apo_ops.read_note(
        args.path,
        chunk_hash=args.chunk_hash,
        heading=args.heading,
        vault=args.vault,
        start_line=args.start_line,
        end_line=args.end_line,
        max_chars=args.max_chars,
        raw=args.raw,
        force=args.force,
        fields=args.fields,
        format=args.format,
        mode=args.mode,
        sibling=args.sibling,
        siblings=args.siblings,
        lint=args.lint,
        ref=args.ref,
    )
    return _emit("read", result, args)


def _cmd_search(args: argparse.Namespace) -> int:
    result = apo_ops.search(
        args.query,
        folder=args.folder,
        folders=args.folders or None,
        vault=args.vault,
        vaults=args.vaults or None,
        snippet_chars=args.snippet_chars,
        exclude=args.exclude or None,
        hybrid=not args.no_hybrid,
        limit=args.limit,
        offset=args.offset,
        ref=args.ref,
        expand=args.expand,
        intent=args.intent,
        explain=args.explain,
    )
    return _emit("search", result, args)


def _cmd_write(args: argparse.Namespace) -> int:
    content = _resolve_text_arg(args.content)
    sections = _load_json_arg(args.sections) if args.sections is not None else None
    frontmatter = _load_json_arg(args.frontmatter) if args.frontmatter is not None else None
    if content is None and sections is None and frontmatter is None:
        raise SystemExit("error: write requires --content (or stdin), --sections, or --frontmatter")
    before = "" if args.no_diff else _raw_text(args.path, args.vault)
    result = apo_ops.write_note(
        args.path,
        content,
        sections=sections,
        frontmatter=frontmatter,
        expected_mtime=_guard(args),
        expected_frontmatter_hash=args.expected_frontmatter_hash,
        expected_body_hash=args.expected_body_hash,
        expected_content_hash=args.expected_content_hash,
        vault=args.vault,
        overwrite=args.overwrite,
    )
    _diffed_mutation(args.path, args.vault, False, result, before, no_diff=args.no_diff)
    return _emit("write", result, args)


def _cmd_append(args: argparse.Namespace) -> int:
    text = _resolve_text_arg(args.body if args.body is not None else args.text_pos)
    if text is None:
        raise SystemExit("error: append requires text (positional, --text, or stdin)")
    before = "" if args.no_diff else _raw_text(args.path, args.vault)
    result = apo_ops.append_note(
        args.path,
        text,
        heading=args.heading,
        chunk_hash=args.chunk_hash,
        position=args.position,
        create=args.create,
        expected_mtime=_guard(args),
        expected_frontmatter_hash=args.expected_frontmatter_hash,
        expected_body_hash=args.expected_body_hash,
        expected_content_hash=args.expected_content_hash,
        vault=args.vault,
    )
    _diffed_mutation(args.path, args.vault, False, result, before, no_diff=args.no_diff)
    return _emit("append", result, args)


_PATCH_ITEMS_ADAPTER = TypeAdapter(list[PatchNotesItem])
_PATCH_OPS_ADAPTER = TypeAdapter(list[PatchNoteOp])
_TABLE_OPS_ADAPTER = TypeAdapter(list[TablePatchOp])
_WHERE_ADAPTER: TypeAdapter = TypeAdapter(dict[str, Any] | None)


def _cmd_patch(args: argparse.Namespace) -> int:
    if args.items is not None:
        if args.path or args.ops is not None:
            raise SystemExit("error: --items is XOR with path+ops")
        raw_items = _load_json_arg(args.items)
        if not isinstance(raw_items, list):
            raise SystemExit("error: --items must be a JSON array of {path, ops, expected_mtime?} objects")
        validated_items = _validate(_PATCH_ITEMS_ADAPTER, raw_items, tool_name="patch_note")
        # patch_notes() (unlike patch_note()) expects plain dicts, not model
        # instances — round-trip through model_dump so validation still runs
        # first without changing the ops-layer contract.
        items = [it.model_dump(mode="python", exclude_none=True) for it in validated_items]
        result = apo_ops.patch_entry(
            items=items,
            strict=args.strict,
            dry_run=args.dry_run,
            verbose=args.verbose,
            vault=args.vault,
        )
        return _emit("patch", result, args)

    if not args.path:
        raise SystemExit("error: patch requires path+ops, or --items @file.json for a batch")
    raw_ops = _load_json_arg(args.ops)
    if not isinstance(raw_ops, list):
        raise SystemExit("error: ops-json must be a JSON array of op objects")
    ops = _validate(_PATCH_OPS_ADAPTER, raw_ops, tool_name="patch_note")
    before = "" if args.no_diff else _raw_text(args.path, args.vault)
    result = apo_ops.patch_entry(
        path=args.path,
        ops=ops,
        strict=args.strict,
        dry_run=args.dry_run,
        verbose=args.verbose,
        expected_mtime=_guard(args),
        expected_frontmatter_hash=args.expected_frontmatter_hash,
        expected_body_hash=args.expected_body_hash,
        expected_content_hash=args.expected_content_hash,
        vault=args.vault,
    )
    _diffed_mutation(args.path, args.vault, args.dry_run, result, before, no_diff=args.no_diff)
    return _emit("patch", result, args)


def _cmd_patch_table(args: argparse.Namespace) -> int:
    raw_ops = _load_json_arg(args.ops)
    if not isinstance(raw_ops, list):
        raise SystemExit("error: ops-json must be a JSON array of op objects")
    ops = _validate(_TABLE_OPS_ADAPTER, raw_ops, tool_name="patch_table")
    before = "" if args.no_diff else _raw_text(args.path, args.vault)
    result = apo_ops.patch_note(
        args.path,
        ops,
        strict=args.strict,
        dry_run=args.dry_run,
        verbose=args.verbose,
        expected_mtime=_guard(args),
        expected_content_hash=args.expected_content_hash,
        vault=args.vault,
    )
    _diffed_mutation(args.path, args.vault, args.dry_run, result, before, no_diff=args.no_diff)
    return _emit("patch-table", result, args)


def _cmd_graph_neighbors(args: argparse.Namespace) -> int:
    result = apo_ops.graph_neighbors(
        args.path,
        depth=args.depth,
        direction=args.direction,
        limit=args.limit,
        offset=args.offset,
        vault=args.vault,
        kinds=args.kind,
    )
    return _emit("graph-neighbors", result, args)


def _cmd_graph_export(args: argparse.Namespace) -> int:
    result = apo_ops.graph_export(
        vault=args.vault,
        folder=args.folder,
        path=args.path or "",
        depth=args.depth,
        kinds=args.kind,
        include_unresolved=args.include_unresolved,
        limit=args.max_nodes,
    )
    if args.output and result.get("ok"):
        Path(args.output).expanduser().write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {result['node_count']} nodes, {result['link_count']} links → {args.output}")
        return 0
    return _emit("graph-export", result, args)


def _cmd_filter(args: argparse.Namespace) -> int:
    if args.where is not None:
        where = _load_json_arg(args.where)
    elif args.kv:
        where = _parse_kv_where(args.kv)
    else:
        where = None
    where = _validate(_WHERE_ADAPTER, where, tool_name="filter_notes")
    result = apo_ops.filter_notes(
        where,
        folder=args.folder,
        limit=args.limit,
        offset=args.offset,
        vault=args.vault,
        fields=args.fields,
        sort=args.sort,
        order=args.order,
        ref=args.ref,
    )
    return _emit("filter", result, args)


def _cmd_backlinks(args: argparse.Namespace) -> int:
    result = apo_ops.backlinks(args.path, limit=args.limit, offset=args.offset, vault=args.vault)
    return _emit("backlinks", result, args)


def _cmd_history(args: argparse.Namespace) -> int:
    result = apo_ops.history(
        limit=args.limit,
        offset=args.offset,
        folder=args.folder,
        path=args.path,
        vault=args.vault,
        since=args.since,
        until=args.until,
        preview=args.preview,
        heading=args.heading,
        exclude=args.exclude or None,
        fields=args.fields,
    )
    return _emit("history", result, args)


# --------------------------------------------------------------------------- #
# argparse wiring
# --------------------------------------------------------------------------- #


def main(argv: list[str] | None = None) -> int:
    global _INVOKED_AT
    os.environ.setdefault("APO_SURFACE", "cli")  # deprecation counts by surface
    _INVOKED_AT = time.perf_counter()
    p = argparse.ArgumentParser(
        prog="apo-local",
        description=(
            "Vault-facing CLI over apo_engine.ops — same backend as the Apo MCP "
            "server's note/search tools. Admin/index/watch/serve stay on apo-engine."
        ),
    )
    p.add_argument(
        "--version",
        action="version",
        version=f"apo-local {__version__}",
    )
    vaults.add_discovery_arguments(p)
    sub = p.add_subparsers(dest="cmd", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--vault",
        default=os.environ.get("APO_VAULT", ""),
        help="registered vault_id (default: registry default, or $APO_VAULT)",
    )
    common.add_argument("--text", action="store_true", help="human-readable output instead of JSON")
    common.add_argument("--oneline", action="store_true", help="compact one-line-per-item output")

    pr = sub.add_parser("read", parents=[common], help="read a note by path or chunk_hash")
    pr.add_argument("path", nargs="?", default="", help="vault-relative path (XOR --chunk-hash)")
    pr.add_argument("--chunk-hash", default=None, help="section anchor from search hits")
    pr.add_argument("--heading", default=None, help="path mode: read only this heading's section")
    pr.add_argument("--start-line", type=int, default=None)
    pr.add_argument("--end-line", type=int, default=None)
    pr.add_argument("--max-chars", type=int, default=None)
    pr.add_argument("--raw", action="store_true", help="byte-exact file text (path mode only)")
    pr.add_argument("--force", action="store_true", help="chunk_hash mode: full section past preview threshold")
    pr.add_argument("--fields", nargs="*", default=None, help="frontmatter key projection")
    pr.add_argument("--format", default="markdown", choices=["markdown", "json", "row", "node"])
    pr.add_argument("--mode", default="auto", choices=["auto", "toc", "section"])
    pr.add_argument("--sibling", default=None, choices=["prev", "next"])
    pr.add_argument("--siblings", action="store_true")
    pr.add_argument("--lint", action="store_true")
    pr.add_argument("--ref", default="", help="git ref/branch/OID at the vault root (read-only)")
    pr.set_defaults(func=_cmd_read)

    ps = sub.add_parser("search", parents=[common], help="hybrid search (lex+vec)")
    ps.add_argument("query")
    ps.add_argument("--folder", default="")
    ps.add_argument("--folders", nargs="*", default=None, help="XOR --folder")
    ps.add_argument("--vaults", nargs="*", default=None, help="fan out across vaults; XOR --vault")
    ps.add_argument("--snippet-chars", type=int, default=240)
    ps.add_argument("--limit", type=int, default=None)
    ps.add_argument("--offset", type=int, default=0)
    ps.add_argument("--exclude", nargs="*", default=None, help="path globs to drop")
    ps.add_argument(
        "--no-hybrid",
        action="store_true",
        help="keyword-only (BM25) — skip vector fusion and query embed",
    )
    ps.add_argument("--ref", default="", help="FTS-only search at a git tip (no embeddings)")
    ps.add_argument("--expand", action="store_true", help="RRF-fuse lex+vec sub-queries")
    ps.add_argument("--intent", default="", help="disambiguation context for --expand")
    ps.add_argument("--explain", action="store_true", help="per-hit fusion breakdown")
    ps.set_defaults(func=_cmd_search)

    pw = sub.add_parser("write", parents=[common], help="create or overwrite a note")
    pw.add_argument("path")
    pw.add_argument("--content", default=None, help="note body ('-' or omitted with piped stdin reads stdin)")
    pw.add_argument("--sections", default=None, help="JSON [{heading,content,content_type}] (XOR --content)")
    pw.add_argument("--frontmatter", default=None, help="JSON object (XOR --content)")
    pw.add_argument("--expected-modified", type=float, default=None, help="modified from your last read (write guard)")
    pw.add_argument("--expected-mtime", type=float, default=None, help="0.45 name of --expected-modified")
    pw.add_argument("--expected-frontmatter-hash", default=None)
    pw.add_argument("--expected-body-hash", default=None)
    pw.add_argument("--expected-content-hash", default=None)
    pw.add_argument("--no-diff", action="store_true", help="skip the before/after read used to print a diff")
    pw.add_argument("--overwrite", action="store_true",
                    help="replace an existing note without --expected-modified (1.0 requires one of the two)")
    pw.set_defaults(func=_cmd_write)

    pa = sub.add_parser("append", parents=[common], help="append text to a note (session log / History)")
    pa.add_argument("path")
    pa.add_argument("text_pos", nargs="?", default=None, metavar="text")
    pa.add_argument("--body", dest="body", default=None, help="body to append ('-' or piped stdin reads stdin); alternative to the positional text")
    pa.add_argument("--heading", default=None)
    pa.add_argument("--chunk-hash", default=None)
    pa.add_argument("--position", default="end", choices=["end", "start"])
    pa.add_argument("--create", action="store_true", help="create the note if missing")
    pa.add_argument("--expected-modified", type=float, default=None, help="modified from your last read (write guard)")
    pa.add_argument("--expected-mtime", type=float, default=None, help="0.45 name of --expected-modified")
    pa.add_argument("--expected-frontmatter-hash", default=None)
    pa.add_argument("--expected-body-hash", default=None)
    pa.add_argument("--expected-content-hash", default=None)
    pa.add_argument("--no-diff", action="store_true", help="skip the before/after read used to print a diff")
    pa.set_defaults(func=_cmd_append)

    pp = sub.add_parser("patch", parents=[common], help="mutate frontmatter/sections (patch_note ops)")
    pp.add_argument("path", nargs="?", default="", help="omit when using --items")
    pp.add_argument("ops", nargs="?", default=None, help="JSON array of ops ('-' for stdin, '@file' for a file); omit when using --items")
    pp.add_argument(
        "--items",
        default=None,
        help="batch mode: JSON array of {path, ops, expected_mtime?} ('-' for stdin, '@file' for a file); XOR path+ops",
    )
    pp.add_argument("--strict", dest="strict", action="store_const", const=True, default=None,
                    help="apply all ops or none (the 1.0 default)")
    pp.add_argument("--no-strict", dest="strict", action="store_const", const=False,
                    help="best-effort: apply the ops that succeed (today's default)")
    pp.add_argument("--dry-run", action="store_true")
    pp.add_argument("--verbose", action="store_true")
    pp.add_argument("--expected-modified", type=float, default=None, help="modified from your last read (write guard)")
    pp.add_argument("--expected-mtime", type=float, default=None, help="0.45 name of --expected-modified")
    pp.add_argument("--expected-frontmatter-hash", default=None)
    pp.add_argument("--expected-body-hash", default=None)
    pp.add_argument("--expected-content-hash", default=None)
    pp.add_argument("--no-diff", action="store_true", help="skip the before/after read used to print a diff")
    pp.set_defaults(func=_cmd_patch)

    pt = sub.add_parser("patch-table", parents=[common], help="GFM table row/cell mutators")
    pt.add_argument("path")
    pt.add_argument("ops", help="JSON array of table ops ('-' for stdin, '@file' for a file)")
    pt.add_argument("--strict", action="store_true")
    pt.add_argument("--dry-run", action="store_true")
    pt.add_argument("--verbose", action="store_true")
    pt.add_argument("--expected-modified", type=float, default=None, help="modified from your last read (write guard)")
    pt.add_argument("--expected-mtime", type=float, default=None, help="0.45 name of --expected-modified")
    pt.add_argument("--expected-content-hash", default=None)
    pt.add_argument("--no-diff", action="store_true", help="skip the before/after read used to print a diff")
    pt.set_defaults(func=_cmd_patch_table)

    pg = sub.add_parser("graph-neighbors", parents=[common], help="typed link graph traversal")
    pg.add_argument("path")
    pg.add_argument("--depth", type=int, default=1)
    pg.add_argument("--direction", default="both", choices=["in", "out", "both"])
    pg.add_argument("--limit", type=int, default=50)
    pg.add_argument("--offset", type=int, default=0)
    pg.add_argument(
        "--kind", action="append", default=None, help="edge kind filter (repeatable): wikilink, md_link, related, …"
    )
    pg.set_defaults(func=_cmd_graph_neighbors)

    px = sub.add_parser("graph-export", parents=[common], help="typed link graph as node-link JSON")
    px.add_argument("--folder", default="", help="only notes under this folder")
    px.add_argument("--path", default="", help="ego graph around this note")
    px.add_argument("--depth", type=int, default=1, help="ego graph hops (1-3)")
    px.add_argument("--kind", action="append", default=None, help="edge kind filter (repeatable)")
    px.add_argument("--include-unresolved", action="store_true", help="add dangling/external/foreign nodes")
    px.add_argument("--max-nodes", type=int, default=None, help="cap nodes (sets truncated)")
    px.add_argument("-o", "--output", default="", help="write JSON here instead of stdout")
    px.set_defaults(func=_cmd_graph_export)

    pf = sub.add_parser("filter", parents=[common], help="frontmatter catalog (no embeddings)")
    pf.add_argument("kv", nargs="*", help="key=value predicates (equality; JSON-decoded values)")
    pf.add_argument("--where", default=None, help="full JSON predicate object (overrides key=value args)")
    pf.add_argument("--folder", default="")
    pf.add_argument("--limit", type=int, default=20)
    pf.add_argument("--offset", type=int, default=0)
    pf.add_argument("--fields", nargs="*", default=None)
    pf.add_argument("--sort", default="mtime")
    pf.add_argument("--order", default="desc", choices=["asc", "desc"])
    pf.add_argument("--ref", default="")
    pf.set_defaults(func=_cmd_filter)

    pb = sub.add_parser("backlinks", parents=[common], help="inbound [[wiki-links]] to a path")
    pb.add_argument("path")
    pb.add_argument("--limit", type=int, default=100)
    pb.add_argument("--offset", type=int, default=0)
    pb.set_defaults(func=_cmd_backlinks)

    ph = sub.add_parser("history", parents=[common], help="browse recent notes, or git log for --path")
    ph.add_argument("--path", default="", help="file-level git history (needs an active git contract)")
    ph.add_argument("--folder", default="")
    ph.add_argument("--limit", type=int, default=10)
    ph.add_argument("--offset", type=int, default=0)
    ph.add_argument("--since", default="")
    ph.add_argument("--until", default="")
    ph.add_argument("--preview", default="first", choices=["first", "last"])
    ph.add_argument("--heading", default="")
    ph.add_argument("--exclude", nargs="*", default=None)
    ph.add_argument("--fields", nargs="*", default=None)
    ph.set_defaults(func=_cmd_history)

    args = p.parse_args(argv)
    vaults.apply_discovery_namespace(args)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
