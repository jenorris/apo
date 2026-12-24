"""Extension registry: the one seam between Apo core and optional features (D24).

Core never names an extension. It asks this registry for the loaded extensions
and calls their hooks; an extension that is not loaded contributes nothing.

Discovery: every entry point in the ``apo.extensions`` group loads to an
:class:`Extension` subclass (or a zero-argument factory returning an instance).
apo-engine registers its built-ins in that group too, so built-in and
third-party extensions load the same way.

Selection: ``APO_EXTENSIONS`` is ``all`` (default), ``none``, or a comma list of
extension names. An extension whose ``requires`` are not all loaded is skipped
with a warning. Loaded extensions are ordered so each comes after what it
requires (ties keep name order), which is the order hooks run in.

Per-vault activation is separate: a loaded extension still acts only where the
vault's contract turns it on. That decision belongs to the extension.
"""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Iterable
from dataclasses import dataclass
from importlib import metadata
from typing import Any, ClassVar

logger = logging.getLogger("apo.extensions")

ENTRY_POINT_GROUP = "apo.extensions"
ENV = "APO_EXTENSIONS"


class Extension:
    """Base class for an Apo extension. Every hook is optional.

    Subclasses set ``name`` (short, lowercase; what ``APO_EXTENSIONS`` lists) and
    may set ``requires`` (names of extensions that must load first). Hook
    methods are added to this class as core grows each call site; the defaults
    here contribute nothing, so an extension overrides only what it uses.
    """

    name: ClassVar[str] = ""
    requires: ClassVar[tuple[str, ...]] = ()
    summary: ClassVar[str] = ""

    @property
    def version(self) -> str:
        """Version of the distribution that ships this extension, if known."""
        module = type(self).__module__.split(".", 1)[0]
        try:
            dist = metadata.packages_distributions().get(module, [module])[0]
            return metadata.version(dist)
        except Exception:  # noqa: BLE001 - informational only
            return "unknown"

    # --- MCP text (assembled: core text + each loaded extension's fragment) ---

    def instructions(self) -> str:
        """A fragment appended to the MCP server instructions. Empty adds nothing."""
        return ""

    # --- MCP server ---

    def auth_provider(self) -> Any | None:
        """A FastMCP auth provider when this extension's env asks for one, else None."""
        return None

    def mcp_middleware(self, slot: str, **ctx: Any) -> list[Any]:
        """Middleware for one slot of the server's stack.

        ``observe``: after caller identity, before argument coercion and
        validation (sees what the agent sent; records validation rejects).
        ``ctx`` carries server helpers: ``vault_resolver(args) -> (vault_id, root, collection)``.
        """
        del slot, ctx
        return []

    def mcp_setup(self, mcp: Any, *, vault_names: Any) -> None:
        """Called once after the server is built (extra HTTP routes and the like)."""

    # --- Engine ---

    def services(self) -> dict[str, Any]:
        """``{service_name: facade}``: the functions core calls, behind a name.

        Core asks :func:`service` for a facade instead of importing the
        extension's modules; with the extension off the service is absent and
        core takes its fallback (or refuses with ``extension_disabled``).
        """
        return {}

    def contract_checkers(self) -> dict[str, Any]:
        """``{contract_id: check_contract(data) -> findings}`` for contracts this extension reads."""
        return {}

    def write_prepare(
        self, text: str, *, path: str, vault: str, okf_result: Any = None, format_only: bool = False
    ) -> tuple[str, list[dict[str, Any]]]:
        """Before a write lands: return the (possibly fixed) text and any ``flaws[]`` to report."""
        del path, vault, okf_result, format_only
        return text, []

    def write_review(self, root: Any, path: str, *, content: str | None = None) -> tuple[list[Any], str | None]:
        """After a write lands: ``(flaws, tip)`` about the written note."""
        del root, path, content
        return [], None

    def hints(self, ctx: dict[str, Any]) -> list[dict[str, Any]]:
        """``hints[]`` for one reply (D25). ``ctx``: ``tool``, ``reply``, ``path``, ``vault``.

        Use what is in hand (the reply, the index); no new file walks. About 5 ms.
        """
        del ctx
        return []

    def read_flaws(self, text: str, *, path: str, vault_root: Any, vault: str, vault_roots: Any) -> list[Any] | None:
        """``read_note(lint=true)``: corpus flaws for one note, or None if this extension does not lint."""
        del text, path, vault_root, vault, vault_roots
        return None

    def vault_actions(self) -> dict[str, Any]:
        """``{action: handler(**vault_op kwargs) -> reply}`` for ``vault(action=...)``."""
        return {}

    def admin_handlers(self) -> dict[str, Any]:
        """``{capability: handler(params, *, vault) -> reply}`` for ``apo_admin`` capabilities it owns."""
        return {}

    def cli_commands(self, subparsers: Any) -> None:
        """Add ``apo-engine`` subcommands (argparse ``set_defaults(func=...)``)."""

    def on_event(self, name: str, payload: dict[str, Any]) -> None:
        """Core events: ``tool_call`` (a CLI or MCP tool call finished)."""

    def reranks(self) -> bool:
        """True when this extension will rerank search candidates (its switch is on)."""
        return False

    def rerank(self, query: str, texts: list[str]) -> tuple[list[float] | None, dict[str, Any]] | None:
        """``(scores aligned with texts or None, status)``; only called when :meth:`reranks`."""
        del query, texts
        return None

    def watch_hooks(self, binding: Any, *, verbose: bool = False) -> list[tuple[str, Any]]:
        """``[(hook_name, hook(*, index_busy))]`` run on the watcher's tick for one vault."""
        del binding, verbose
        return []

    def on_contracts_changed(self, reason: str, *, verbose: bool = False) -> None:
        """A vault's ``system/contracts`` (or ``system/config``) files changed."""


@dataclass(frozen=True)
class Skipped:
    """An extension that was found but not loaded, and why."""

    name: str
    reason: str


class Registry:
    """The loaded extensions, in hook order."""

    def __init__(self, loaded: Iterable[Extension] = (), skipped: Iterable[Skipped] = (), selection: str = "all"):
        self.loaded: tuple[Extension, ...] = tuple(loaded)
        self.skipped: tuple[Skipped, ...] = tuple(skipped)
        self.selection = selection
        self._by_name = {e.name: e for e in self.loaded}

    def __iter__(self):
        return iter(self.loaded)

    def __contains__(self, name: object) -> bool:
        return name in self._by_name

    def get(self, name: str) -> Extension | None:
        return self._by_name.get(name)

    def names(self) -> list[str]:
        return [e.name for e in self.loaded]

    def status(self) -> dict[str, Any]:
        """What ``apo_admin status`` reports under ``extensions``."""
        out: dict[str, Any] = {
            "selection": self.selection,
            "loaded": [{"name": e.name, "version": e.version, "summary": e.summary} for e in self.loaded],
        }
        if self.skipped:
            out["skipped"] = [{"name": s.name, "reason": s.reason} for s in self.skipped]
        return out


def parse_selection(raw: str | None) -> set[str] | None:
    """``None`` means all; an empty set means none; else the named extensions."""
    value = (raw or "").strip().lower()
    if value in ("", "all"):
        return None
    if value == "none":
        return set()
    return {part.strip() for part in value.split(",") if part.strip()}


def _instantiate(obj: Any) -> Extension:
    ext = obj() if callable(obj) else obj
    if not isinstance(ext, Extension):
        raise TypeError(f"{obj!r} did not produce an apo_engine.extensions.Extension")
    if not ext.name:
        raise TypeError(f"{type(ext).__name__} has no name")
    return ext


# The built-in extensions, as pyproject.toml registers them (a test keeps the two equal).
# Installed metadata can be older than the source tree (``git pull`` without ``uv sync``);
# without this list such an install would run with no extensions and say nothing.
BUILTINS: dict[str, str] = {
    "auth": "apo_engine.ext.auth:AuthExtension",
    "git": "apo_engine.ext.git:GitExtension",
    "history": "apo_engine.ext.history:HistoryExtension",
    "lint": "apo_engine.ext.lint:LintExtension",
    "mermaid": "apo_engine.ext.mermaid:MermaidExtension",
    "okf": "apo_engine.ext.okf.extension:OkfExtension",
    "rerank": "apo_engine.ext.rerank:RerankExtension",
    "projection": "apo_engine.ext.projection:ProjectionExtension",
    "telemetry": "apo_engine.ext.telemetry:TelemetryExtension",
}


def _entry_points() -> list[Any]:
    """Registered entry points, then the built-ins the installed metadata does not list."""
    eps = list(metadata.entry_points(group=ENTRY_POINT_GROUP))
    missing = [n for n in BUILTINS if n not in {ep.name for ep in eps}]
    if missing:
        logger.warning(
            "the installed apo-engine metadata does not list %s; loading from source. "
            "Reinstall to refresh it (uv sync, or just setup)", ", ".join(missing))
    return eps + [metadata.EntryPoint(n, BUILTINS[n], ENTRY_POINT_GROUP) for n in missing]


def _discover() -> tuple[list[Extension], list[Skipped]]:
    found: list[Extension] = []
    skipped: list[Skipped] = []
    seen: set[str] = set()
    for ep in _entry_points():
        try:
            ext = _instantiate(ep.load())
        except Exception as e:  # noqa: BLE001 - a broken extension must not stop core
            logger.exception("extension entry point %r failed to load; skipped", ep.name)
            skipped.append(Skipped(ep.name, f"load failed: {e}"))
            continue
        if ext.name in seen:
            skipped.append(Skipped(ext.name, f"duplicate name (entry point {ep.name!r})"))
            continue
        seen.add(ext.name)
        found.append(ext)
    return found, skipped


def resolve(
    candidates: Iterable[Extension],
    selection: set[str] | None,
) -> tuple[list[Extension], list[Skipped]]:
    """Apply the selection and ``requires``; return (loaded in hook order, skipped)."""
    by_name = {e.name: e for e in candidates}
    skipped: list[Skipped] = []
    wanted = set(by_name) if selection is None else set(selection)
    for name in sorted(wanted - set(by_name)):
        skipped.append(Skipped(name, "not installed"))
    wanted &= set(by_name)
    for name in sorted(set(by_name) - wanted):
        skipped.append(Skipped(name, f"not selected by {ENV}"))
    # Drop anything whose requirements are missing, until stable.
    changed = True
    while changed:
        changed = False
        for name in sorted(wanted):
            missing = [r for r in by_name[name].requires if r not in wanted]
            if missing:
                wanted.discard(name)
                skipped.append(Skipped(name, f"requires {', '.join(missing)}"))
                changed = True
    ordered: list[Extension] = []
    placed: set[str] = set()
    pending = sorted(wanted)
    while pending:
        progress = False
        for name in list(pending):
            if all(r in placed for r in by_name[name].requires):
                ordered.append(by_name[name])
                placed.add(name)
                pending.remove(name)
                progress = True
        if not progress:  # a requires cycle
            for name in pending:
                skipped.append(Skipped(name, "requires cycle"))
            break
    return ordered, skipped


_lock = threading.Lock()
_registry: Registry | None = None


def registry() -> Registry:
    """The process-wide registry, built on first use from entry points and ``APO_EXTENSIONS``."""
    global _registry
    with _lock:
        if _registry is None:
            raw = os.environ.get(ENV)
            found, broken = _discover()
            loaded, skipped = resolve(found, parse_selection(raw))
            for s in skipped:
                if not s.reason.startswith("not selected"):
                    logger.warning("extension %s skipped: %s", s.name, s.reason)
            _registry = Registry(loaded, [*broken, *skipped], selection=(raw or "all").strip() or "all")
        return _registry


def reset(registry_: Registry | None = None) -> None:
    """Drop the cached registry (tests), or install a prepared one."""
    global _registry
    with _lock:
        _registry = registry_


def service(name: str) -> Any | None:
    """The facade a loaded extension provides under ``name``, else None."""
    for ext in registry():
        svc = ext.services().get(name)
        if svc is not None:
            return svc
    return None


# Frozen 1.0 surface that belongs to a built-in extension: when that extension
# is not loaded, core refuses with ``extension_disabled`` naming it, instead of
# a generic "unknown". Keys are ``(kind, name)``.
OWNERS: dict[tuple[str, str], str] = {
    ("vault_action", "stats"): "telemetry",
    ("vault_action", "merge"): "projection",
    ("vault_action", "project"): "projection",
    ("vault_action", "grammar"): "projection",
    ("admin", "git_sync"): "git",
    ("admin", "list_refs"): "git",
    ("param", "ref"): "git",
    ("param", "format=node"): "mermaid",
    ("vault_action", "lint"): "lint",
    ("vault_action", "okf_dry_run"): "okf",
    ("vault_action", "types"): "okf",
    ("admin", "okf_types"): "okf",
    ("param", "lint"): "lint",
}


def disabled(kind: str, name: str) -> dict[str, Any] | None:
    """The ``extension_disabled`` refusal for surface owned by an unloaded extension, else None."""
    owner = OWNERS.get((kind, name))
    if owner is None or owner in registry():
        return None
    return {
        "ok": False,
        "error": "extension_disabled",
        "extension": owner,
        "message": (
            f"{name} needs the {owner} extension, which is not loaded "
            f"(APO_EXTENSIONS={registry().selection})"
        ),
    }


def vault_action(name: str) -> Any | None:
    """The handler a loaded extension registered for ``vault(action=name)``, else None."""
    for ext in registry():
        handler = ext.vault_actions().get(name)
        if handler is not None:
            return handler
    return None


def admin_handler(name: str) -> Any | None:
    """The handler a loaded extension registered for ``apo_admin`` capability ``name``, else None."""
    for ext in registry():
        handler = ext.admin_handlers().get(name)
        if handler is not None:
            return handler
    return None


def contract_checker(cid: str) -> Any | None:
    for ext in registry():
        fn = ext.contract_checkers().get(cid)
        if fn is not None:
            return fn
    return None


def auth_provider() -> Any | None:
    """The first auth provider a loaded extension builds from its env, else None."""
    for ext in registry():
        provider = ext.auth_provider()
        if provider is not None:
            return provider
    return None


def write_prepare(
    text: str, *, path: str, vault: str, okf_result: Any = None, format_only: bool = False
) -> tuple[str, list[dict[str, Any]]]:
    """Run every loaded extension's ``write_prepare`` in hook order."""
    flaws: list[dict[str, Any]] = []
    for ext in registry():
        text, more = ext.write_prepare(text, path=path, vault=vault, okf_result=okf_result, format_only=format_only)
        flaws.extend(more)
    return text, flaws


def write_review(root: Any, path: str, *, content: str | None = None) -> tuple[list[Any], list[str]]:
    flaws: list[Any] = []
    tips: list[str] = []
    for ext in registry():
        more, tip = ext.write_review(root, path, content=content)
        flaws.extend(more)
        if tip:
            tips.append(tip)
    return flaws, tips


def read_flaws(text: str, *, path: str, vault_root: Any, vault: str, vault_roots: Any) -> list[Any] | None:
    """Flaws from every loaded linter, or None when none is loaded (``lint=true`` then warns)."""
    out: list[Any] | None = None
    for ext in registry():
        more = ext.read_flaws(text, path=path, vault_root=vault_root, vault=vault, vault_roots=vault_roots)
        if more is not None:
            out = [*(out or []), *more]
    return out


def mcp_middleware(slot: str, **ctx: Any) -> list[Any]:
    return [m for ext in registry() for m in ext.mcp_middleware(slot, **ctx)]


def mcp_setup(mcp: Any, *, vault_names: Any) -> None:
    for ext in registry():
        ext.mcp_setup(mcp, vault_names=vault_names)


def cli_commands(subparsers: Any) -> None:
    for ext in registry():
        ext.cli_commands(subparsers)


def emit(name: str, payload: dict[str, Any]) -> None:
    """Send a core event to every loaded extension; a failing handler is logged, never raised."""
    for ext in registry():
        try:
            ext.on_event(name, payload)
        except Exception:  # noqa: BLE001 - observers must not break the call they observe
            logger.exception("extension %s failed on event %s", ext.name, name)


def reranker() -> Extension | None:
    """The first loaded extension whose reranker is switched on, else None."""
    for ext in registry():
        if ext.reranks():
            return ext
    return None


def watch_hooks(binding: Any, *, verbose: bool = False) -> list[tuple[str, Any]]:
    out: list[tuple[str, Any]] = []
    for ext in registry():
        try:
            out.extend(ext.watch_hooks(binding, verbose=verbose))
        except Exception:  # noqa: BLE001 - one extension's failure must not stop the watcher
            logger.exception("extension %s failed to build watch hooks", ext.name)
    return out


def contracts_changed(reason: str, *, verbose: bool = False) -> None:
    for ext in registry():
        try:
            ext.on_contracts_changed(reason, verbose=verbose)
        except Exception as e:  # noqa: BLE001 - one extension's failure must not stop indexing
            logger.warning("extension %s failed on contracts change (%s): %s", ext.name, reason, e)


def param_doc(owner: str, text: str) -> str:
    """A parameter's description when ``owner`` is loaded, else a one-line stub (D24 decision 3)."""
    return text if owner in registry() else f"Needs the {owner} extension (not loaded)."


def instructions(core_text: str) -> str:
    """Core MCP instructions followed by each loaded extension's fragment."""
    parts = [core_text.strip()]
    for ext in registry():
        frag = (ext.instructions() or "").strip()
        if frag:
            parts.append(frag)
    return " ".join(parts)
