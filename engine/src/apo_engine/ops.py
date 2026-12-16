"""Shared vault operations: the import surface MCP and the CLIs use.

``ops.<name>`` resolves at access time to the role module that defines the name,
so a patch on that module is what every caller sees. There is no re-export list:
a new public function is reachable here as soon as its module defines it.

- ``ops_common``  OpsError, vault binding, path resolution, tip helpers
- ``ops_admin``   watcher/index status, reindex, stats, index health, git sync
- ``ops_guard``   freshness checks, touch tracking, index enqueue, write finalization
- ``ops_search``  search fan-out, filter_notes
- ``ops_read``    read_note, expand_chunk, graph, history
- ``ops_mutate``  write_note, append_note, patch_note/patch_entry/patch_notes, table ops
- ``ops_place``   place_note, send_note, delete_note
- ``ops_move``    move_note (D14: links follow moves)
- ``ops_vault``   vault_op and its lint sweep cache

Private names (``_x``) are not part of this surface: import them from their role
module. Assigning to ``ops`` is refused; patch the role module (the error names it).
"""

from __future__ import annotations

import sys
from types import ModuleType

from apo_engine import (
    ops_admin,
    ops_common,
    ops_guard,
    ops_move,
    ops_mutate,
    ops_place,
    ops_read,
    ops_search,
    ops_vault,
)

_ROLE_MODULES = (ops_common, ops_admin, ops_guard, ops_search, ops_read, ops_mutate, ops_place, ops_move, ops_vault)
_MISSING = object()
_owner_cache: dict[str, ModuleType] = {}


def _owner(name: str) -> ModuleType | None:
    cached = _owner_cache.get(name)
    if cached is not None:
        return cached
    found = None
    for module in _ROLE_MODULES:
        value = module.__dict__.get(name, _MISSING)
        if value is not _MISSING and getattr(value, "__module__", None) == module.__name__:
            found = module
            break
    if found is None:
        found = next((m for m in _ROLE_MODULES if name in m.__dict__), None)
    if found is not None:
        _owner_cache[name] = found
    return found


class _OpsFacade(ModuleType):
    def __getattr__(self, name: str):
        if name.startswith("__"):
            raise AttributeError(name)
        module = _owner(name)
        if name.startswith("_"):
            where = f"apo_engine.{module.__name__.rsplit('.', 1)[-1]}" if module else "its role module"
            raise AttributeError(f"{name!r} is private to {where}; import it from there")
        if module is None:
            raise AttributeError(f"module 'apo_engine.ops' has no attribute {name!r}")
        return getattr(module, name)

    def __setattr__(self, name: str, value: object) -> None:
        if name.startswith("__") or name == "_owner_cache":
            super().__setattr__(name, value)
            return
        module = _owner(name)
        where = f"apo_engine.{module.__name__.rsplit('.', 1)[-1]}" if module else "the role module"
        raise AttributeError(f"ops is a read-through facade; patch {where}.{name} instead")

    def __dir__(self):
        names: set[str] = set()
        for module in _ROLE_MODULES:
            names.update(n for n in module.__dict__ if not n.startswith("_"))
        return sorted(names)


sys.modules[__name__].__class__ = _OpsFacade


def _install_fast_paths() -> None:
    """One read-through property per known name.

    A plain module attribute miss goes through CPython's failed-lookup path
    (about 17 us) before ``__getattr__`` runs; a class property is found first
    (about 0.1 us) and still reads the owning module on every access, so
    patches stay visible. Names defined later fall back to ``__getattr__``.
    """
    own = set(globals())
    names = set()
    for module in _ROLE_MODULES:
        names.update(n for n in module.__dict__ if not n.startswith("__") and not n.startswith("_"))
    for name in names - own:
        module = _owner(name)
        if module is not None:
            setattr(_OpsFacade, name, property(lambda _self, _m=module, _n=name: getattr(_m, _n)))


_install_fast_paths()
