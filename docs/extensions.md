# Extensions

Apo core is the vault data plane: files, the index, the watcher, `query`, read, search and the write tools. Everything optional is an **extension** that plugs into core through one registry, `apo_engine.extensions` (D24). Core never names an extension; it asks the registry what is loaded and calls hooks.

Status: **S0 of the D24 plan.** The registry, selection and boundary check exist; the built-in features still live in core modules and move to extensions one family at a time (S1–S6). Until then `APO_EXTENSIONS` has nothing to turn off.

## Loading

Extensions are found through the Python entry-point group **`apo.extensions`**. Each entry point loads to an `Extension` subclass, or to a zero-argument factory that returns an instance. apo-engine registers its built-ins in the same group, so built-in and third-party extensions load the same way.

```toml
# pyproject.toml of a package that ships an extension
[project.entry-points."apo.extensions"]
myext = "my_package.apo_ext:MyExtension"
```

`APO_EXTENSIONS` selects what loads: `all` (default), `none`, or a comma list of names. An extension whose `requires` are not all loaded is skipped. Loaded extensions run in dependency order (each after what it requires; ties by name).

`apo_admin(action="invoke", name="status")` reports them:

```json
"extensions": {
  "selection": "all",
  "loaded": [{"name": "okf", "version": "1.0.0", "summary": "…"}],
  "skipped": [{"name": "lint", "reason": "requires okf"}]
}
```

A loaded extension still acts only where a vault's contract turns it on.

## Writing one

```python
from apo_engine.extensions import Extension

class MyExtension(Extension):
    name = "myext"
    requires = ()           # e.g. ("okf",)
    summary = "One line for apo_admin status."

    def instructions(self) -> str:
        return "Myext: one sentence agents need."   # appended to the MCP instructions
```

Every hook is optional. Today's hook is `instructions()`; the write, read, index, query, watcher and admin hooks arrive with the families that use them (plan table below).

What an extension may not do: add top-level MCP tools or parameters. The 11 tools and their parameters are frozen for 1.0. An extension adds admin capabilities, vault actions, reply fields, query views and text.

## The boundary rule

`engine/tests/test_extension_boundary.py` fails when a core module imports an extension module, including a lazy import inside a function. `engine/tests/extension_boundary_allowlist.txt` lists the imports that exist today; it only shrinks. A new coupling goes through a hook instead.

## Plan

| Step | Family | Hooks it brings |
|---|---|---|
| S1 | auth, rerank + search eval, telemetry, projection | `auth_provider`, `rerank`, `mcp_middleware`, `vault_actions`, `watch_hooks` |
| S2 | Mermaid, git | `index_note`, `write_prepare`, `read_ref`, `search_ref`, `admin_capabilities` |
| S3 | lint + archival | `write_review`, `read_extras` |
| S4 | OKF + types | `write_prepare`, `index_note`, `query_views` |
| S5 | history sidecars | `owned_files`, `stage`, `caller`, `query_views` |
| S6 | allowlist empty; core-only CI job with `APO_EXTENSIONS=none` | — |

Design: [release-1.0.md](release-1.0.md) (D24).
