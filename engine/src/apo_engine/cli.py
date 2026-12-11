"""Command-line interface: index | search-eval | check-evals | stats | doctor | watch | desk-project."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from . import __version__, core, deferred, ops as apo_ops, vaults
from .atomic_io import atomic_write_text
from .watch import run_watch


def _bind_cli_vault(name: str | None = None):
    default, bindings = vaults.load_bindings()
    key = (name or "").strip() or default
    if key not in bindings:
        raise SystemExit(f"unknown vault {key!r}; available: {sorted(bindings)}")
    return vaults.bind(bindings[key]), bindings[key]


def _cmd_index(args) -> int:
    vault_arg = getattr(args, "vault", None) or ""

    if getattr(args, "vacuum", False):
        cm, b = _bind_cli_vault(vault_arg)
        with cm:
            return _vacuum_index(b)

    if getattr(args, "links_only", False):
        return _links_only_index(vault_arg, force_inline=bool(args.force_inline))

    inline_requested = bool(args.inline or args.force_inline) or (args.limit is not None)

    if inline_requested and not args.force_inline:
        watcher = apo_ops.watcher_status()
        if watcher.get("running"):
            print(
                "error: watcher is running — an in-process index here would be a second "
                "concurrent index.db writer (docs/index-concurrency.md). Pass --force-inline "
                "to override (or stop the watcher first), or drop --inline/--limit so index "
                "signals the watcher instead.",
                file=sys.stderr,
            )
            return 1

    if inline_requested:
        cm, b = _bind_cli_vault(vault_arg)
        with cm:
            print(f"[{b.name}] Indexing {vaults.notes_root()}  →  {vaults.index_path()} (inline)")
            s = core.index_vault(rebuild=args.rebuild, limit=args.limit)
            print(
                f"done in {s.seconds:.1f}s — "
                f"+{s.added} new, ~{s.changed} changed, -{s.removed} removed, {s.chunks} chunks embedded"
            )
        return 0

    result = apo_ops.reindex(
        vault=vault_arg,
        mode="rebuild",
        force=bool(args.rebuild),
        wait=args.wait,
        timeout=args.timeout,
    )
    print(json.dumps(result, indent=2))
    return 0 if result.get("ok") else 1


def _links_only_index(vault_arg: str, *, force_inline: bool) -> int:
    """Re-extract typed links for every indexed note (no re-embed).

    The watcher does this on its own when the link schema version changes; this is
    the manual path, so it refuses a live watcher (second writer) unless forced.
    """
    if not force_inline and apo_ops.watcher_status().get("running"):
        print(
            "error: watcher is running — it backfills links itself on its next scan. "
            "Pass --force-inline to run here anyway (second concurrent index.db writer).",
            file=sys.stderr,
        )
        return 1
    cm, b = _bind_cli_vault(vault_arg)
    with cm:
        n = core.backfill_links(verbose=True)
        print(f"[{b.name}] links re-extracted for {n} note(s)")
    return 0


def _vacuum_index(b) -> int:
    """VACUUM the bound vault's index db.

    Known limitation: there is no watcher pause/resume coordination in
    deferred.py/watch.py, so this refuses outright rather than risk a lock
    conflict (or worse, vacuuming out from under an in-flight watcher write)
    — stop the watcher first.
    """
    status = apo_ops.watcher_status()
    if status.get("running"):
        print(
            f"[{b.name}] refusing --vacuum: watcher is running (pid {status.get('pid')}). "
            "Stop it first (`just watch-stop`), then retry. No pause/resume coordination "
            "exists yet, so vacuuming under a live watcher is unsafe.",
            file=sys.stderr,
        )
        return 1
    db = core.writer_connect()
    t0 = time.monotonic()
    db.execute("VACUUM")
    db.commit()
    print(f"[{b.name}] VACUUM complete in {time.monotonic() - t0:.1f}s — {vaults.index_path()}")
    return 0


def _cmd_search_eval(args) -> int:
    from . import search_eval

    report = search_eval.run_eval(
        args.file,
        k=args.k,
        vault=getattr(args, "vault", "") or "",
        exclude=args.exclude or None,
    )
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(search_eval.format_report(report, verbose=args.verbose))
    # Distinct, non-zero exit when the fixture itself is stale (expect paths gone
    # missing) — separate signal from an ordinary ranking miss, which stays exit 0
    # here (the routine `check-evals` gate is what fails a build on those).
    return 2 if report.get("stale_expect_count") else 0


def _cmd_check_evals(args) -> int:
    from . import search_eval

    files = search_eval.discover_eval_files(args.dir)
    if not files:
        print("check-evals: no fixture files found (docs/examples/ + ~/.apo/)", file=sys.stderr)
        return 1
    results = [
        search_eval.check_eval_file(
            f,
            regress_threshold=args.regress_threshold,
            save_new_baseline=args.write_baseline,
        )
        for f in files
    ]
    if args.json:
        print(json.dumps(results, indent=2))
    else:
        print(search_eval.format_check_evals_report(results))
    if args.write_baseline:
        return 0
    return search_eval.check_evals_exit_code(results)


def _cmd_stats(args) -> int:
    vault_arg = getattr(args, "vault", None) or ""
    result = apo_ops.stats(vault=vault_arg)
    print(json.dumps(result, indent=2))
    return 0 if result.get("ok") else 1


def _fmt_bytes(n: int | None) -> str:
    if n is None:
        return "-"
    val = float(n)
    for unit in ("B", "K", "M", "G"):
        if val < 1024 or unit == "G":
            return f"{val:.0f}{unit}" if unit == "B" else f"{val:.1f}{unit}"
        val /= 1024
    return f"{val:.1f}G"


def _fmt_hook_age(iso_ts: str | None) -> str:
    """``"12s ago"`` from an ISO-8601 ``last_tick_at`` stamp, or ``"n/a"``."""
    if not iso_ts:
        return "n/a"
    import datetime as _dt

    try:
        at = _dt.datetime.fromisoformat(str(iso_ts))
    except ValueError:
        return "n/a"
    if at.tzinfo is None:
        at = at.replace(tzinfo=_dt.timezone.utc)
    age = (_dt.datetime.now(_dt.timezone.utc) - at).total_seconds()
    return f"{max(0.0, age):.0f}s ago"


def _file_bytes(path: Path) -> int:
    """Size of ``path`` plus its sqlite ``-wal``/``-shm``/``-journal`` companions."""
    total = 0
    for p in (path, *(path.with_name(path.name + sfx) for sfx in ("-wal", "-shm", "-journal"))):
        try:
            total += p.stat().st_size
        except OSError:
            pass
    return total


def _queue_is_empty(path: Path) -> bool:
    try:
        raw = path.read_text(encoding="utf-8")
        return not raw.strip() or not json.loads(raw)
    except (OSError, ValueError):
        return False


def gc_report(
    *,
    runtime_dir: Path,
    queue_dir: Path,
    id_store: Path,
    bindings: dict[str, vaults.VaultBinding],
    apply: bool = False,
) -> dict:
    """Unreferenced runtime artifacts. Read-only unless ``apply``.

    ``apply`` removes only stale temp-root entries from ``id_store`` and unreferenced
    *empty* queue files. Index DBs are never deleted.
    """
    index_keep: set[Path] = set()
    for b in bindings.values():
        idx = Path(b.index).expanduser().resolve()
        index_keep.update((idx, idx.with_name(f"{idx.stem}-refs{idx.suffix}")))
    collections = {b.collection for b in bindings.values()}

    index_dbs = [
        {"path": str(p), "bytes": _file_bytes(p)}
        for p in sorted(runtime_dir.glob("index-*.db"))
        if p.resolve() not in index_keep
    ]
    queues = []
    for kind in ("deferred", "purge"):
        for p in sorted(queue_dir.glob(f"{kind}-*.json")):
            if p.name[len(kind) + 1 : -len(".json")] in collections:
                continue
            queues.append({"path": str(p), "bytes": _file_bytes(p), "empty": _queue_is_empty(p)})
    try:
        ids = json.loads(id_store.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        ids = {}
    stale_ids = sorted(k for k in ids if vaults.is_ephemeral_root(k)) if isinstance(ids, dict) else []

    removed: dict[str, list[str]] = {"queues": [], "vault_ids": []}
    if apply:
        for q in queues:
            if q["empty"]:
                try:
                    Path(q["path"]).unlink()
                    removed["queues"].append(q["path"])
                except OSError:
                    pass
        if stale_ids:
            kept = {k: v for k, v in ids.items() if k not in set(stale_ids)}
            atomic_write_text(id_store, json.dumps(kept, indent=2, sort_keys=True) + "\n")
            removed["vault_ids"] = stale_ids
    return {
        "ok": True,
        "index_dbs": index_dbs,
        "queues": queues,
        "stale_vault_ids": {"count": len(stale_ids), "paths": stale_ids},
        "applied": apply,
        "removed": removed,
    }


def _cmd_gc_report(args) -> int:
    _default, bindings = vaults.load_bindings()
    out = gc_report(
        runtime_dir=vaults._FALLBACK_ID_STORE.parent,
        queue_dir=deferred.DEFERRED_DIR,
        id_store=vaults._FALLBACK_ID_STORE,
        bindings=bindings,
        apply=args.apply,
    )
    if args.json:
        print(json.dumps(out, indent=2))
        return 0
    print("Unreferenced index DBs (report only — never deleted):")
    for e in out["index_dbs"]:
        print(f"  {_fmt_bytes(e['bytes']):>8}  {e['path']}")
    print("Unreferenced queue files (--apply deletes the empty ones):")
    for e in out["queues"]:
        print(f"  {_fmt_bytes(e['bytes']):>8}  {'empty' if e['empty'] else 'non-empty':<9} {e['path']}")
    stale = out["stale_vault_ids"]
    print(f"Stale temp-root entries in {vaults._FALLBACK_ID_STORE}: {stale['count']}")
    for k in stale["paths"]:
        print(f"  {k}")
    if args.apply:
        r = out["removed"]
        print(f"applied: removed {len(r['queues'])} queue file(s), {len(r['vault_ids'])} vault-id entr(ies)")
    return 0


def _cmd_doctor(args) -> int:
    if args.apply and not args.gc_report:
        print("error: --apply only applies to --gc-report", file=sys.stderr)
        return 2
    if args.gc_report:
        return _cmd_gc_report(args)
    vault = (getattr(args, "vault", None) or "").strip()
    data = apo_ops.index_health(vault=vault)
    if not data.get("ok"):
        print(json.dumps(data, indent=2))
        return 1
    if args.json:
        print(json.dumps(data, indent=2))
        return 0

    watcher = data.get("watcher", {})
    vis = data.get("index_visibility", {})
    running = watcher.get("running")
    print(f"watcher: {'running (pid ' + str(watcher.get('pid')) + ')' if running else 'NOT RUNNING'}")
    if watcher.get("warning"):
        print(f"  warning: {watcher['warning']}")
    print(
        f"index visibility: {vis.get('path', 'n/a')}"
        + (f" (bound {vis['bound_seconds']}s)" if vis.get("bound_seconds") is not None else "")
    )
    print()

    cols = [
        ("vault", 14),
        ("db", 8),
        ("wal", 8),
        ("files", 6),
        ("chunks", 7),
        ("vec", 7),
        ("fts", 7),
        ("links", 8),
        ("lmax", 6),
        ("vorph", 6),
        ("forph", 6),
        ("quar", 5),
    ]
    header = "  ".join(f"{label:<{w}}" for label, w in cols) + "  flags"
    print(header)
    print("-" * len(header))
    exit_code = 0
    hook_lines: list[str] = []
    for name, v in data.get("vaults", {}).items():
        flags = v.get("flags") or []
        if flags:
            exit_code = 1
        row_vals = [
            name,
            _fmt_bytes(v.get("db_bytes")),
            _fmt_bytes(v.get("wal_bytes")),
            str(v.get("files", 0)),
            str(v.get("chunks", 0)),
            str(v.get("vec_chunks", 0)),
            str(v.get("fts_rows", 0)),
            str(v.get("backlinks_rows", 0)),
            str(v.get("backlinks_per_file_max", 0)),
            str(v.get("vec_chunks_orphans", 0)),
            str(v.get("fts_orphans", 0)),
            str(v.get("quarantined", 0)),
        ]
        row = "  ".join(f"{val:<{w}}" for val, (_, w) in zip(row_vals, cols))
        print(f"{row}  {','.join(flags) or '-'}")
        hooks = v.get("hooks") or {}
        if hooks:
            bits = []
            for hook_name in sorted(hooks):
                h = hooks[hook_name]
                if not isinstance(h, dict):
                    continue
                marker = "" if h.get("ok", True) else " ERROR"
                bits.append(f"{hook_name}={_fmt_hook_age(h.get('last_tick_at'))}{marker}")
            if bits:
                hook_lines.append(f"  [{name}] hooks: " + ", ".join(bits))
    for line in hook_lines:
        print(line)
    return exit_code


def _cmd_watch(args) -> int:
    run_watch(
        interval=args.interval,
        use_events=not args.poll_only,
        verbose=True,
    )
    return 0


def _cmd_desk_project(args) -> int:
    """Render desk policy body + guidance from live desk + vault contracts."""
    from . import vault_project

    mode = (getattr(args, "mode", None) or "full").strip().lower()
    if mode not in ("full", "index"):
        print(f"error: --mode must be full|index, got {mode!r}", file=sys.stderr)
        return 1
    out = vault_project.project_live(vaults=args.vaults or None, mode=mode)
    print(json.dumps(out, indent=2))
    return 0 if out.get("ok") else 1


# Raw MCP access lives with the admin CLI, not the vault CLI: `apo-engine call
# <tool> --args '<json>'` / `apo-engine tools` hand off to the Go MCP client
# (`apo-remote`, built by `just client-install`). `apo` itself is the
# vault-scoped prose CLI (cli/apo.py) and only forwards these with a
# deprecation notice.
REMOTE_VERBS = frozenset({"call", "tools"})


def _exec_remote(argv: list[str]) -> int:
    binary = os.environ.get("APO_REMOTE_BIN", "apo-remote")
    try:
        os.execvp(binary, [binary, *argv])
    except FileNotFoundError:
        print(
            f"apo-engine: {binary} not found — build it with `just client-install` in the Apo repo",
            file=sys.stderr,
        )
        return 127
    return 0  # pragma: no cover - execvp does not return on success


def _cmd_contracts(args) -> int:
    """Rename system/contracts/<id>.schema.yaml to <id>.yaml (old names stay readable)."""
    from pathlib import Path as _P

    from apo_engine.vault_contracts import migrate_contract_names

    out = migrate_contract_names(_P(args.vault_path).expanduser(), apply=args.apply)
    print(json.dumps(out, indent=2))
    return 0 if out.get("ok") else 1


def _cmd_history(args) -> int:
    """Move body history from living notes into sidecars: dry-run bundle, then --apply."""
    from pathlib import Path as _P

    from apo_engine import history_migrate

    root = _P(args.vault_path).expanduser()
    if args.apply:
        out = history_migrate.apply_bundle(root, _P(args.bundle))
    else:
        out = history_migrate.write_bundle(root, args.folder, _P(args.bundle))
    print(json.dumps(out, indent=2))
    return 0 if out.get("ok") else 1


def main(argv: list[str] | None = None) -> int:
    args_in = sys.argv[1:] if argv is None else list(argv)
    if args_in and args_in[0] in REMOTE_VERBS:
        return _exec_remote(args_in)
    p = argparse.ArgumentParser(
        prog="apo-engine",
        description="Local semantic search over a markdown vault.",
        epilog="Raw MCP access: `apo-engine tools` lists the running server's tools; "
        "`apo-engine call <tool> --args '<json>'` calls one (via apo-remote).",
    )
    p.add_argument(
        "--version",
        action="version",
        version=f"apo-engine {__version__}",
    )
    vaults.add_discovery_arguments(p)
    sub = p.add_subparsers(dest="cmd", required=True)

    pi = sub.add_parser("index", help="build / update the index (watcher-aware — see --inline)")
    pi.add_argument("--rebuild", action="store_true", help="drop and rebuild from scratch")
    pi.add_argument("--limit", type=int, default=None, help="index only the first N notes (smoke test; forces --inline)")
    pi.add_argument(
        "--vacuum",
        action="store_true",
        help="VACUUM the bound vault's index db instead of indexing; refuses if the watcher is running",
    )
    pi.add_argument(
        "--vault",
        default=os.environ.get("APO_VAULT", ""),
        help="usage-contract vault_id (default vault if empty; $APO_VAULT)",
    )
    pi.add_argument(
        "--wait",
        dest="wait",
        action="store_true",
        default=True,
        help="block until a watcher-signaled rebuild completes (default: on)",
    )
    pi.add_argument(
        "--no-wait",
        dest="wait",
        action="store_false",
        help="signal the watcher and return immediately instead of blocking",
    )
    pi.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="max seconds to wait for a watcher-signaled rebuild (default 30)",
    )
    pi.add_argument(
        "--inline",
        action="store_true",
        help="run the index in this process (today's direct core.index_vault behavior); "
        "refused if a watcher is live unless --force-inline",
    )
    pi.add_argument(
        "--links-only",
        action="store_true",
        help="re-extract typed links for every indexed note without re-embedding",
    )
    pi.add_argument(
        "--force-inline",
        action="store_true",
        help="override the watcher-live refusal for --inline (races the watcher as a "
        "second concurrent index.db writer — see docs/index-concurrency.md)",
    )
    pi.set_defaults(func=_cmd_index)

    pe = sub.add_parser(
        "search-eval",
        help="labeled search-quality eval (hit@k / MRR) — file format in docs/examples/",
    )
    pe.add_argument("--file", required=True, help="YAML eval file (lives outside the repo)")
    pe.add_argument("-k", type=int, default=0, help="cutoff (default: file `k` or 5)")
    pe.add_argument("--vault", default=os.environ.get("APO_VAULT", ""), help="usage-contract vault_id ($APO_VAULT)")
    pe.add_argument("--exclude", nargs="*", default=[], help="glob(s) applied to every query")
    pe.add_argument("--json", action="store_true")
    pe.add_argument("--verbose", action="store_true", help="also list per-query passes")
    pe.set_defaults(func=_cmd_search_eval)

    pce = sub.add_parser(
        "check-evals",
        help="run every discovered search-eval fixture (docs/examples/ + ~/.apo/); "
        "fail on stale expect paths or hit@k regression vs a stored baseline",
    )
    pce.add_argument(
        "--dir",
        action="append",
        default=None,
        help="fixture directory to scan (repeatable; default: docs/examples + ~/.apo)",
    )
    pce.add_argument(
        "--regress-threshold",
        type=float,
        default=15.0,
        help="max allowed hit@k point drop vs stored baseline before failing (default 15)",
    )
    pce.add_argument(
        "--write-baseline",
        action="store_true",
        help="snapshot current hit@k/MRR/composition as each fixture's new baseline "
        "(<fixture>.baseline.json) instead of checking against one; always exits 0",
    )
    pce.add_argument("--json", action="store_true")
    pce.set_defaults(func=_cmd_check_evals)

    pt = sub.add_parser("stats", help="index stats")
    pt.add_argument("--vault", default=os.environ.get("APO_VAULT", ""), help="usage-contract vault_id ($APO_VAULT)")
    pt.set_defaults(func=_cmd_stats)

    pdoc = sub.add_parser(
        "doctor",
        help="index introspection: db/WAL sizes, row-count parity, orphans, backlinks blowup, quarantine",
    )
    pdoc.add_argument("--vault", default="", help="usage-contract vault_id (empty = every registered vault)")
    pdoc.add_argument("--json", action="store_true")
    pdoc.add_argument(
        "--gc-report",
        action="store_true",
        help="list unreferenced index DBs / queue files and stale temp-root vault-ids entries (read-only)",
    )
    pdoc.add_argument(
        "--apply",
        action="store_true",
        help="with --gc-report: delete stale vault-ids entries and unreferenced empty queue files (never index DBs)",
    )
    pdoc.set_defaults(func=_cmd_doctor)

    pw = sub.add_parser("watch", help="watch vault + consume deferred queues (sole index writer)")
    pw.add_argument("--interval", type=float, default=None, help="poll interval seconds (default from APO_WATCH_INTERVAL)")
    pw.add_argument("--poll-only", action="store_true", help="disable fsevents; poll on interval only")
    pw.set_defaults(func=_cmd_watch)

    pd = sub.add_parser(
        "desk-project",
        help=(
            "project desk policy body + guidance from ~/.apo/desk.yaml + vault contracts "
            "(same operation as the MCP tool's vault(request={action: 'project'}))"
        ),
    )
    pd.add_argument(
        "--vaults",
        nargs="*",
        default=[],
        help="scope projection to these vault names (default: all registered)",
    )
    pd.add_argument(
        "--mode",
        choices=["full", "index"],
        default="full",
        help=(
            "full (default): complete desk body. index: compact always-loaded "
            "pointer surface — bake into a static file, call full on demand per vault."
        ),
    )
    pd.set_defaults(func=_cmd_desk_project)

    pc = sub.add_parser("contracts", help="vault contract files: migrate to the 0.45 names")
    pc.add_argument("action", choices=["migrate"])
    pc.add_argument("--vault-path", required=True, help="vault root")
    pc.add_argument("--apply", action="store_true", help="rename (default: dry run)")
    pc.set_defaults(func=_cmd_contracts)

    ph = sub.add_parser("history", help="history sidecars: migrate body history (review bundle, then --apply)")
    ph.add_argument("action", choices=["migrate"])
    ph.add_argument("--vault-path", required=True, help="vault root")
    ph.add_argument("--folder", default="", help="vault-relative folder to scan (dry run)")
    ph.add_argument("--bundle", required=True, help="review bundle directory, outside the vault")
    ph.add_argument("--apply", action="store_true",
                    help="write the reviewed bundle (default: dry run that writes the bundle)")
    ph.set_defaults(func=_cmd_history)

    from . import okf_cli

    okf_cli.add_parser(sub)

    args = p.parse_args(argv)
    vaults.apply_discovery_namespace(args)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
