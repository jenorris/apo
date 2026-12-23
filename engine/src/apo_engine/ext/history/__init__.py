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
