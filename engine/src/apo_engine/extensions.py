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


def _discover() -> tuple[list[Extension], list[Skipped]]:
    found: list[Extension] = []
    skipped: list[Skipped] = []
    seen: set[str] = set()
    for ep in metadata.entry_points(group=ENTRY_POINT_GROUP):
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


def instructions(core_text: str) -> str:
    """Core MCP instructions followed by each loaded extension's fragment."""
    parts = [core_text.strip()]
    for ext in registry():
        frag = (ext.instructions() or "").strip()
        if frag:
            parts.append(frag)
    return " ".join(parts)
