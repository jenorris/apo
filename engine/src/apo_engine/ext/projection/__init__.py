"""Projection extension: desk merge (``~/.apo/desk.yaml``), host projection and grammars.

Owns ``vault(action=merge|project|grammar)``, ``apo-engine desk-project`` and the
watcher's desk re-projection when contracts or the desk file change.
"""

from __future__ import annotations

import hashlib
from typing import Any

from apo_engine import config, vault_contracts
from apo_engine.ext.projection import host_projection, vault_desk, vault_project
from apo_engine.extensions import Extension
from apo_engine.ops_common import OpsError, _binding, _err, _top_level_dirs
from apo_engine.ops_vault import scoped_bindings


class ProjectionExtension(Extension):
    name = "projection"
    summary = "Desk merge and host projection (vault merge|project|grammar, desk-project CLI, watcher re-projection)."

    def vault_actions(self) -> dict[str, Any]:
        return {"merge": _merge, "project": _project, "grammar": _grammar}

    def cli_commands(self, subparsers: Any) -> None:
        _add_desk_project_cli(subparsers)

    def watch_hooks(self, binding: Any, *, verbose: bool = False) -> list[tuple[str, Any]]:
        del binding
        from apo_engine import watch_health

        def desk_reproject(*, index_busy: bool):
            del index_busy
            return vault_project.maybe_reproject(reason="desk-poll", verbose=verbose)

        return [(watch_health.DESK_REPROJECT, desk_reproject)]

    def on_contracts_changed(self, reason: str, *, verbose: bool = False) -> None:
        vault_project.maybe_reproject(reason=reason, verbose=verbose)


def merge_payload(bindings: dict[str, Any], default_name: str, *, bodies: bool) -> dict[str, Any]:
    desk = vault_desk.load_desk()
    roles = desk.get("vault_roles") if isinstance(desk.get("vault_roles"), dict) else {}
    merged_vaults: dict[str, Any] = {}
    for name, b in sorted(bindings.items()):
        root = b.resolved().root
        found = vault_contracts.discover_contracts(root)
        row: dict[str, Any] = {
            "root": str(root),
            "collection": b.collection,
            "ingest_dir": config.INGEST_DIR,
            "default": name == default_name,
            "read_only": b.read_only,
            "top_level_dirs": _top_level_dirs(root),
            "contract_ids": vault_contracts.contract_ids(root),
            "contracts": vault_contracts.present_contracts(found, full=bodies),
        }
        if name in roles:
            row["role"] = roles[name]
        merged_vaults[name] = row
    desk_meta = {
        "source": desk.get("_source"),
        "path": desk.get("_path"),
    }
    if desk.get("_error"):
        desk_meta["error"] = desk["_error"]
    pub_desk = vault_project.scope_desk_overlay(
        vault_desk.public_desk(desk), merged_vaults
    )
    return {
        "ok": True,
        "action": "merge",
        "full": bodies,
        "default_vault": default_name,
        "desk": pub_desk,
        "desk_meta": desk_meta,
        "merge_rules": {
            "cross_pollinate_contracts": bool(
                desk.get("cross_pollinate_contracts", False)
            ),
            "desk_overlay_keys": [
                "dual_write",
                "citations",
                "vault_roles",
                "habits",
                "pointers",
                "role_notes",
                "workspace",
            ],
        },
        "vaults": merged_vaults,
    }



def _merge(*, vault: str = "", vaults: list[str] | None = None, full: bool = False, **_: Any) -> dict[str, Any]:
    scoped = scoped_bindings(vault, vaults)
    if isinstance(scoped, dict):
        return scoped
    default_name, bindings = scoped
    return merge_payload(bindings, default_name, bodies=bool(full))


def _project(*, vault: str = "", vaults: list[str] | None = None, mode: str = "full", **_: Any) -> dict[str, Any]:
    scoped = scoped_bindings(vault, vaults)
    if isinstance(scoped, dict):
        return scoped
    default_name, bindings = scoped
    # Full parsed bodies for every contract — render_desk_body() decides what to surface.
    merge = merge_payload(bindings, default_name, bodies=True)
    if not merge.get("ok"):
        return merge
    proj_mode = (mode or "full").strip().lower()
    if proj_mode not in ("full", "index"):
        return _err(error="bad_request", message="mode must be full|index")
    # Provenance rides on the same inputs maybe_reproject watches, so a placed
    # file's `sources` hash can be diffed against a fresh render.
    merge["provenance"] = vault_project.provenance(
        desk_mtime=vault_project._desk_mtime(),
        contracts_sig=vault_project._contracts_signature(),
    )
    projected = host_projection.project(merge, mode=proj_mode)
    if not projected.get("ok"):
        return projected
    projected["default_vault"] = merge.get("default_vault")
    projected["desk_meta"] = merge.get("desk_meta")
    return projected


def _grammar(*, vault: str = "", vaults: list[str] | None = None, op: str = "", **_: Any) -> dict[str, Any]:
    if vaults:
        return _err(
            error="bad_request",
            message="grammar accepts vault= (single vault), not vaults=",
        )
    op_s = (op or "").strip().lower()
    if op_s not in ("write", "query"):
        return _err(error="bad_request", message="grammar requires op=write|query")
    key = (vault or "").strip()
    try:
        b = _binding(key) if key else _binding("")
    except OpsError as e:
        return _err(error=e.code, message=e.message)
    root = b.resolved().root
    found = vault_contracts.discover_contracts(root)
    contracts = vault_contracts.present_contracts(found, full=True)
    row = {"contracts": contracts}
    compiled = host_projection.compile_vault_grammar(
        row, op_s, top_level_dirs=_top_level_dirs(root)
    )
    grammar_text = compiled["grammar"]
    grammar_hash = hashlib.blake2b(
        grammar_text.encode("utf-8", "replace"), digest_size=8
    ).hexdigest()
    return {
        "ok": True,
        "action": "grammar",
        "op": op_s,
        "vault": b.name,
        "grammar": grammar_text,
        "grammar_hash": grammar_hash,
        "folders": compiled["folders"],
        "okf_types": compiled["okf_types"],
    }


def _cmd_desk_project(args) -> int:
    import json
    import sys

    """Render desk policy body + guidance from live desk + vault contracts."""
    mode = (getattr(args, "mode", None) or "full").strip().lower()
    if mode not in ("full", "index"):
        print(f"error: --mode must be full|index, got {mode!r}", file=sys.stderr)
        return 1
    out = vault_project.project_live(vaults=args.vaults or None, mode=mode)
    print(json.dumps(out, indent=2))
    return 0 if out.get("ok") else 1


def _add_desk_project_cli(subparsers: Any) -> None:
    pd = subparsers.add_parser(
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
