"""Read-through facade over the index engine's domain modules.

``core.<name>`` resolves at access time to the module that defines the name
(``indexing``, ``embeddings``, ``index_db``, ``retrieval``, ``link_index``,
``chunking``, ``content``, ``index_models``), so a patch on that module is what
every caller sees. There is no list to keep in sync: a new public function is
reachable through ``core`` as soon as its module defines it.

Assigning to ``core`` is refused. Patch the defining module instead, for
example ``mock.patch.object(embeddings, "embed", fake)``; the error names it.
"""

from __future__ import annotations

import sys
from types import ModuleType

from . import chunking, content, embeddings, index_db, index_models, indexing, link_index, retrieval

# Definers before importers, so a non-callable resolves to the module that owns it.
_MODULES = (index_models, content, chunking, embeddings, index_db, link_index, retrieval, indexing)
# Older private spellings some callers still use.
_ALIASES = {
    "_body_start_line": (content, "body_start_line"),
    "_has_nan": (embeddings, "has_nan"),
    "_normalize_query": (embeddings, "normalize_query"),
    "_escape_like": (retrieval, "escape_like"),
    "_fts_query": (retrieval, "fts_query"),
}
_MISSING = object()
_owner_cache: dict[str, ModuleType] = {}


def _owner(name: str) -> ModuleType | None:
    cached = _owner_cache.get(name)
    if cached is not None:
        return cached
    found = None
    for module in _MODULES:
        value = module.__dict__.get(name, _MISSING)
        if value is not _MISSING and getattr(value, "__module__", None) == module.__name__:
            found = module
            break
    if found is None:
        found = next((m for m in _MODULES if name in m.__dict__), None)
    if found is not None:
        _owner_cache[name] = found
    return found


class _CoreFacade(ModuleType):
    def __getattr__(self, name: str):
        if name.startswith("__"):
            raise AttributeError(name)
        if name in _ALIASES:
            module, real = _ALIASES[name]
            return getattr(module, real)
        module = _owner(name)
        if module is None:
            raise AttributeError(f"module 'apo_engine.core' has no attribute {name!r}")
        return getattr(module, name)

    def __setattr__(self, name: str, value: object) -> None:
        if name.startswith("__") or name in {"_owner_cache"}:
            super().__setattr__(name, value)
            return
        module = _owner(name) if name not in _ALIASES else _ALIASES[name][0]
        where = f"apo_engine.{module.__name__.rsplit('.', 1)[-1]}" if module else "the defining module"
        raise AttributeError(f"core is a read-through facade; patch {where}.{name} instead")

    def __dir__(self):
        names = set(_ALIASES)
        for module in _MODULES:
            names.update(n for n in module.__dict__ if not n.startswith("__"))
        return sorted(names)


sys.modules[__name__].__class__ = _CoreFacade


def _install_fast_paths() -> None:
    """One read-through property per known name.

    A plain module attribute miss goes through CPython's failed-lookup path
    (about 17 us) before ``__getattr__`` runs; a class property is found first
    (about 0.1 us) and still reads the owning module on every access, so
    patches stay visible. Names defined later fall back to ``__getattr__``.
    """
    own = set(globals())
    names = set()
    for module in _MODULES:
        names.update(n for n in module.__dict__ if not n.startswith("__"))
    for name in names - own:
        module = _owner(name)
        if module is not None:
            setattr(_CoreFacade, name, property(lambda _self, _m=module, _n=name: getattr(_m, _n)))


_install_fast_paths()
for _alias, (_module, _real) in _ALIASES.items():
    setattr(_CoreFacade, _alias, property(lambda _self, _m=_module, _r=_real: getattr(_m, _r)))
del _alias, _module, _real
