"""History extension: milestones in ``<stem>.history.yaml`` beside living notes (D15–D17).

A vault opts in per type through its OKF contract (``type_profiles.<type>.class:
living``), so stamping also needs the OKF extension's type profiles; without them
no note is living and nothing is stamped. Provides the ``milestones`` and
``fields_at`` query views, ``cause=``, the ``history_hint`` read tip and
``apo-engine history`` (migrate body history into sidecars).
"""

from __future__ import annotations

from typing import Any

from apo_engine.extensions import Extension


class HistoryExtension(Extension):
    name = "history"
    summary = "History sidecars: milestones beside living notes, the milestones/fields_at views, cause=, apo-engine history."

    def services(self) -> dict[str, Any]:
        from apo_engine.ext.history import api

        return {"history": api}

    def hints(self, ctx: dict[str, Any]) -> list[dict[str, Any]]:
        reply = ctx["reply"]
        # Not on mode=toc: the outline is a step before reading, and 1.0-rc0 never tipped there.
        if ctx.get("tool") != "read_note" or not ctx.get("path") or reply.get("ok") is False \
                or reply.get("scope") == "toc":
            return []
        from apo_engine.ext.history.hints import history_hint
        from apo_engine.ops_common import OpsError, _binding

        vault = str(ctx.get("vault") or "")
        path = str(ctx["path"])
        try:
            root = _binding(vault).resolved().root
        except OpsError:
            return []
        why = history_hint(root, path, vault=vault)
        if not why:
            return []
        return [{"code": "history.recorded", "why": why, "confidence": "medium", "source": "history",
                 "suggested_op": _milestones_call(path, vault)}]

    def cli_commands(self, subparsers: Any) -> None:
        ph = subparsers.add_parser("history", help="history sidecars: migrate body history (review bundle, then --apply)")
        _history_cli_args(ph)
        ph.set_defaults(func=_cmd_history)


def _history_cli_args(ph: Any) -> None:
    ph.add_argument("action", choices=["migrate"])
    ph.add_argument("--vault-path", required=True, help="vault root")
    ph.add_argument("--folder", default="", help="vault-relative folder to scan (dry run)")
    ph.add_argument("--bundle", required=True, help="review bundle directory, outside the vault")
    ph.add_argument("--apply", action="store_true",
                    help="write the reviewed bundle (default: dry run that writes the bundle)")


def _cmd_history(args) -> int:
    """Move body history from living notes into sidecars: dry-run bundle, then --apply."""
    import json
    from pathlib import Path

    from apo_engine.ext.history import history_migrate

    root = Path(args.vault_path).expanduser()
    if args.apply:
        out = history_migrate.apply_bundle(root, Path(args.bundle))
    else:
        out = history_migrate.write_bundle(root, args.folder, Path(args.bundle))
    print(json.dumps(out, indent=2))
    return 0 if out.get("ok") else 1


def _milestones_call(path: str, vault: str) -> dict[str, Any]:
    quoted = path.replace("'", "''")
    op: dict[str, Any] = {"tool": "query", "sql": f"SELECT date, field, old_value, new_value FROM milestones WHERE path='{quoted}'"}
    try:
        from apo_engine import vaults

        if vault and vault != vaults.load_bindings()[0]:
            op["vaults"] = [vault]
    except Exception:  # noqa: BLE001 - the default vault is the fallback
        pass
    return op
