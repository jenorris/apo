# Extensions

Apo core is the vault data plane: files, the index, the watcher, `query`, read, search and the write tools. Everything optional is an **extension** that plugs into core through one registry, `apo_engine.extensions` (D24). Core never names an extension; it asks the registry what is loaded and calls hooks.

Status: **D24 done (S0–S6).** All nine built-ins are extensions under `apo_engine/ext/`: `auth`, `git`, `history`, `lint`, `mermaid`, `okf`, `projection`, `rerank` and `telemetry`. Core imports none of them, and CI runs the suite with none loaded.

Try core alone: `APO_EXTENSIONS=none apo-mcp` (or `just test-core` for the tests). `apo_admin status` lists what is loaded.

| Extension | What it adds | With it off |
|---|---|---|
| `git` | Vault git sync (git contract), `read_note`/`search_notes` `ref=`, `apo_admin` `git_sync` and `list_refs`, git log in `apo-local history` | `ref=` reads and searches, `git_sync` and `list_refs` refuse with `extension_disabled`; no sync runs; history shows milestones only |
| `history` | Milestones in `<stem>.history.yaml` beside living notes (a note is living by its OKF type profile, so stamping also needs `okf`): stamped on write, moved and merged with the note, removed with it; the `milestones`/`fields_at` views; `cause=`; the `history_hint` read tip; `apo-engine history` | Nothing is written beside notes; `move_note`/`delete_note` touch only the note; `cause=` refuses with `extension_disabled`; `milestones`/`fields_at` are empty and left out of the `query` description. Core's default ignore list still hides `*.history.yaml`, so a vault's old sidecars do not become notes. Core asks through `apo_engine.note_history` |
| `lint` | The library scribe: write-time format auto-fixes (whitespace, block spacing, wikilink `.md`, table pipes) and `flaws[]`, OKF soft violations as flaws, archival suggestions after writes, `read_note(lint=true)`, `vault(action=lint)`, `apo_admin lint_fix`, skill-contract lint | Apo writes exactly the text it is given and reports no corpus flaws; `vault(action=lint)` and `lint_fix` refuse with `extension_disabled`; `lint=true` adds a `warning`. The frontmatter repair (quoting a value like `Re: budget`) and the write-argument shape check stay core |
| `mermaid` | Node and edge chunks for ```` ```mermaid ```` fences and `.mmd` notes, `read_note(format=node)`, mermaid-contract validation on write | Fences are plain section text; a `.mmd` note is indexed as plain text with an empty catalog; `format=node` returns a `format_warning`; no diagram validation |
| `auth` | Bearer tokens or OIDC personas for the HTTP server (`APO_MCP_AUTH`), `/admin/clients` | The server refuses to start if `APO_MCP_AUTH` is set |
| `rerank` | Cross-encoder reranking (`APO_RERANK=1`); `apo-engine search-eval`, `check-evals` | Plain hybrid ranking; the two subcommands are absent |
| `telemetry` | Tool-use metrics (SQLite / OTLP), telemetry contract, `vault(action=stats)` | Nothing is recorded; `stats` refuses with `extension_disabled`. Deprecation counts (the 1.0 soak) are core and still recorded |
| `okf` | Typed notes (Open Knowledge Format): stamp and validate on write, type profiles and computed fields, `link_fields` declarations, the `types`/`within`/`edges` views' data, `vault(action=types\|okf_dry_run)`, `apo_admin okf_types`, `apo-engine okf` | Notes are written as given (no stamping or type validation); links use the default link fields; the `types`/`within`/`edges` views are empty; the OKF actions refuse with `extension_disabled`; `apo-engine okf` is absent. Core asks through `apo_engine.concepts` |
| `projection` | Desk merge and host projection: `vault(action=merge\|project\|grammar)`, `apo-engine desk-project`, watcher re-projection | Those actions refuse with `extension_disabled`; the subcommand is absent |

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

## What agents read

The 11 tools and their parameters never change with the selection. What changes is the text: the server instructions, the descriptions of parameters an extension owns (`ref=`, `cause=`, `lint=`: a one-line stub when the owner is off) and the `query` description, which lists only views whose extension is loaded. Measured 2026-12-23: every built-in on, 14,778 schema chars and 505 instruction chars (unchanged); `APO_EXTENSIONS=none`, 13,663 and 466 (`query` 1,766 → 1,166). `tests/test_extensions_s5.py` pins both.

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

Every hook is optional. Hooks today:

| Hook | Called when |
|---|---|
| `instructions()` | MCP server start: a fragment appended to the server instructions (git adds its `ref=` sentence) |
| `services()` | whenever core needs the extension's functions: `{name: facade}`; core calls `extensions.service(name)` and takes its fallback when it is None (`git`, `mermaid`) |
| `auth_provider()` | MCP server start: the first non-None provider is used |
| `mcp_middleware(slot, **ctx)` | MCP server start; slot `observe` sits after caller identity, before argument coercion |
| `mcp_setup(mcp, vault_names=)` | after the server is built (extra HTTP routes) |
| `contract_checkers()` | contract lint: `{contract_id: check(data) -> findings}` |
| `write_prepare(text, path=, vault=, okf_result=, format_only=)` | before a write lands: `(text, flaws)`; runs in hook order |
| `write_review(root, path, content=)` | after a write lands: `(flaws, tip)` |
| `hints(ctx)` | every reply, at the boundary: extra `hints[]` (`ctx`: `tool`, `reply`, `path`, `vault`); no new file walks ([hints.md](hints.md)) |
| `read_flaws(text, path=, vault_root=, vault=, vault_roots=)` | `read_note(lint=true)`: flaws, or None when this extension does not lint |
| `vault_actions()` | `vault(action=...)` for actions core does not handle |
| `admin_handlers()` | `apo_admin` capabilities the extension owns (`okf_types`) |
| `cli_commands(subparsers)` | `apo-engine` argument parsing |
| `on_event(name, payload)` | core events; today `tool_call` from `apo-local` |
| `reranks()`, `rerank(query, texts)` | hybrid search, when the reranker is on |
| `watch_hooks(binding, verbose=)` | watcher start, per vault: `(name, hook(*, index_busy))` |
| `on_contracts_changed(reason, verbose=)` | the watcher saw `system/contracts/` change |

The write, read, index and query hooks arrive with the families that use them (plan table below).

What an extension may not do: add top-level MCP tools or parameters. The 11 tools and their parameters are frozen for 1.0. An extension adds admin capabilities, vault actions, reply fields, query views and text.

## The boundary rule

`engine/tests/test_extension_boundary.py` fails when a core module imports anything under `apo_engine.ext`, including a lazy import inside a function. Core reaches an extension only through a hook or a service (`apo_engine.concepts`, `apo_engine.note_history`, `extensions.service(...)`).

Extensions may import core freely, and some import each other (lint reads OKF frontmatter helpers and Mermaid validation). Such imports are library use: they load the code, not the extension, so with OKF off lint's OKF-derived checks find nothing to report.

## Testing core alone

`just test-core` (CI: "Run core tests with no extensions loaded") runs the suite with `APO_TEST_EXTENSIONS=none`. A test that needs an extension says so, and is skipped when that extension is off:

```python
@pytest.mark.extensions("okf", "history")
def test_living_note_is_stamped(): ...
```

`engine/tests/extension_requirements.txt` lists the tests written before the marker existed (generated by running the suite once per left-out extension); the boundary test fails if a listed test no longer exists. On 2026-12-23: 2,246 pass with none loaded, 222 skip.

## Plan

| Step | Family | Hooks it brings |
|---|---|---|
| S1 ✓ | auth, rerank + search eval, telemetry, projection | `auth_provider`, `mcp_middleware`, `mcp_setup`, `contract_checkers`, `vault_actions`, `cli_commands`, `on_event`, `rerank`, `watch_hooks`, `on_contracts_changed` |
| S2 ✓ | Mermaid, git | `services` (`git`, `mermaid` facades), `watch_hooks`, `on_event("apo_writes")`, `contract_checkers` |
| S3 ✓ | lint + archival + skill contract | `write_prepare`, `write_review`, `read_flaws`, `vault_actions`, `contract_checkers` |
| S4 ✓ | OKF + types | `services` (`okf`, through `apo_engine.concepts`), `write_prepare`, `vault_actions`, `admin_handlers`, `cli_commands`, `contract_checkers` |
| S5 ✓ | history sidecars | `services` (`history`, through `apo_engine.note_history`), `cli_commands`; parameter texts via `extensions.param_doc` |
| S6 ✓ | allowlist removed (empty since S5); core-only CI job; `just test-core`; requirements map | — |

Design: [release-1.0.md](release-1.0.md) (D24).
