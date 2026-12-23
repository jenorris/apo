# Apo 1.0 release plan

Status: D1–D9, D11, D12, D14 and the SQL surface merged on `develop`; D15–D18 (history identity, `history_every`, cause, scoped personas; added 2026-12-16) shipped, D18 after a maintainer security review; scope cuts D19–D23 decided 2026-12-23; D24 extension seam (S0–S6) done 2026-12-23; D25 hints 2026-12-23; D10 (`release/1.0`, rc.1) pending. Owner: maintainer. Baseline: v0.44.0 (2026-12-06).

1.0 is a surface contract: one way to do each thing, safe write defaults, one
error channel, one key per concept in replies. It is run as **expand on `main`,
contract on `develop`**: 0.45 adds every new name and warns on every old one;
`develop` removes and flips, and also carries features built on the new surface
(history sidecars, `--toolset core`, large-note preview, paged toc). The
2026-12-11 decisions below remove some names with no 0.45 warning (D11, D12);
see **Soak coverage**.

## Decisions (2026-12-06)

| Decision | Choice |
|---|---|
| Version | **1.0.0**; pre-releases `v1.0.0-rc.N` (Python `1.0.0rcN`) |
| Refusals and MCP `isError` | `{ok:false}` sets `isError=true`, in rc.1, gated on an agent-success run |
| Move tool | `move_note(src, dst)` **in-vault only**; host import and cross-vault copy move to `apo_admin import_note` |
| Hosts' allow-lists | `vault` and `apo_admin` are not auto-allowed until `vault` is read-only (D4) |
| Lean surface | ~~Keep `apo mcp` as the scoped stdio front end; no server profile~~ Reversed 2026-12-08: `apo-mcp --toolset core` (`APO_MCP_TOOLSET`), default `full`, gated on the agent-success bench ([audit](audits/1.0-tool-surface.md)). `apo mcp` stays as the vault CLI's front end |
| Contract filenames | `system/contracts/<id>.yaml`, dual-read for all of 1.x; never a breaking flip |
| Reply renames | Flip without dual-emit; the vault CLI reads both forms from 0.45 for D6 keys. For D11 (`modified`) the 1.0 CLI refuses to write against a 0.45 engine rather than write unguarded |
| Soak | Cut `release/1.0` after 7 days of zero deprecation counts, launchd jobs under `APO_STRICT_DEPRECATIONS=1` |
| 0.45 after 1.0 | 30 days of critical fixes on `maint/0.45` |
| Reply keys (2026-12-11) | One name per concept: `bytes` (file size), `modified` (float epoch; the write guard is `expected_modified`), `tip` (all advice), `op_index` on result rows, `bad_request` for a malformed argument (specific codes such as `bad_path`, `bad_vault`, `bad_name` remain where they name the fix). No dual-emit |
| Duplicate surface (2026-12-11) | 1.0 ships with the new surface only, no deprecation: `backlinks` (use `graph_neighbors(direction="in")`), the `append`/`prepend`/`append_eof` patch ops (use `append_note`) and the `target` alias are removed. *Superseded 2026-12-16 by the SQL surface below: backlinks are `query` over the `links` view, and appends go through `edit_note`* |
| Error channel (2026-12-11) | Retired tool names, schema validation failures and the `call_more` guard stay protocol-level `ToolError`s (text), not `{ok:false}` replies |
| D14 Links follow moves (2026-12-15) | `move_note` rewrites every in-vault link a move would break or retarget, on by default (`rewrite_links=false` opts out); the reply lists each note changed. A link that still resolves to the moved note is left as written. If the move makes a name ambiguous, those links get the full path; `#heading`, `\|alias` and `!` embeds are kept. Referrers are re-read and re-parsed under the note locks, never edited from index line numbers alone. The note, its sidecar and every referrer change in **one transaction**: staged, journaled under `~/.apo`, then applied; a failure rolls every file back, and a crash is rolled back on the next move or watcher start. Cross-vault and cross-repo links are reported, not rewritten. `overwrite=true` keeps the replaced note's history, merged with the moved note's (P2.4) |
| 1.0 MCP surface: SQL reads, universal writes (2026-12-16) | 10 tools (11 with `edit_notes`, an all-or-nothing batch of `edit_note` changes, added the same day). `query` (read-only SQLite over views of the index) replaces `filter_notes`, `graph_neighbors`, `history` and `backlinks`; `edit_note` (JSON Merge Patch, `{old,new}` edits, append) and `edit_table` (one SQL statement on a note's table) replace `patch_note`, `append_note` and `patch_table`. Writes take `if_match` with the `etag` from `read_note`. Detail: [docs/mcp-1.0.md](mcp-1.0.md) |
| Bench gate (2026-12-16) | rc.1 needs a passing `just bench hard,family --repeat 4` on the bench model (`engine/benchmarks/sql_bakeoff/bench.py`; summary `results/bench-DATE-LABEL.md` attached to the rc). Thresholds: reads pass >= 95% of runs with crashes excluded; writes pass 100% (a crash counts as a failure); reads calls p90 no higher than the r3 numbers, **hard 29, family 27** (other suites: the p90 of their first run, kept in `results/bench-gates.json`). The recipe compares with the previous summary and exits non-zero when a gate fails. Each model is gated and reported separately: a second model (another llama-server port and alias) runs through the same recipe with `--model ALIAS@URL`. This is in addition to the agent-success run |
| D15 Milestone author is the caller (2026-12-16) | A history milestone's `author` names the client: the bearer-token client name or the OIDC persona and email, then `cli`, then `apo`. Today every MCP write stamps `mcp`, so two people or two agents on one vault are indistinguishable and their same-day edits coalesce into one milestone. Coalescing stays keyed on author, so distinct callers now get distinct milestones. Detail: [history plan §2 D6, S4a](plans/1.0-history-sidecar.md) |
| D16 Per-field no-coalesce (2026-12-16) | Type profiles gain `history_every: [fields]`. A change to a listed field always appends its own milestone instead of merging into the same-day one, so an itinerary such as A → B → C keeps B. Default empty: behaviour is unchanged for vaults that do not opt in. Detail: [history plan D7, S4b](plans/1.0-history-sidecar.md) |
| D17 Milestone `cause` and reserved `as_of` (2026-12-16) | Milestones gain optional `cause` (a vault-relative link to a record note, e.g. an event) and a reserved, free-text `as_of` that the 1.0 engine never writes. The mutating tools take an optional `cause=` (one optional parameter on the core `write_note` and `edit_note`, bounded by the schema-size budget; if it does not fit, only the more-tier tools take it and core writes use a `cause:` frontmatter link); coalescing keys on author + local day + cause, so one event's edits across many notes share a cause and never fold into unrelated same-day edits. The sidecar format moves to `"0.2"` (optional keys only); readers accept `"0.1"`. Settled before rc.1 because 1.0 freezes the sidecar format. Detail: [history plan D8, S4c](plans/1.0-history-sidecar.md) |
| D18 Scoped personas, read-only scope (2026-12-16) | An OIDC persona in `mcp-auth.json` may carry `vaults`, `default_vault` and `read_only_vaults`, enforced by `VaultScopeMiddleware` exactly like a scoped bearer token; a bearer token may carry `read_only_vaults` too. Today a persona-authenticated caller is unscoped and sees every vault on the instance, and read-only exists only per instance. Additive config: an unscoped persona behaves as today. Security review at maintainer tier before merge. Detail: [history plan D9, S4d](plans/1.0-history-sidecar.md) |
| Scope rule (2026-12-23) | Before 1.0, cut a feature that is on the 1.0 contract (MCP schema, config names, binaries) and has no live use; anything kept can only go in 2.0 or behind a 1.x deprecation. Evidence and the keep list: [audits/1.0-scope-cuts.md](audits/1.0-scope-cuts.md). Isolating what stays (write hooks, install extras, an import rule) is post-1.0 |
| D19 Cut query expansion (2026-12-23) | `search_notes` loses `expand=` and `intent=`; `APO_QUERY_EXPAND*` and `just setup-query-expand-model` go. Never enabled live and its model was not installed, yet both params cost schema chars on every host. No 0.45 deprecation |
| D20 Keep the Ollama backend (2026-12-23) | `llamacpp` (default), `ollama` and `fastembed` all stay supported through 1.x |
| D21 `APO_VAULTS` is supported (2026-12-23) | The JSON registry is no longer a "legacy shim": it is the supported way to register explicit and read-only vaults (`okf ingest` writes it) and stops warning. `APO_VAULTS_ROOT` / `APO_VAULT_PATHS` stay for discovery |
| D22 Remove the Go client (2026-12-23) | `apo-engine call` and `apo-engine tools` speak MCP over stdlib HTTP, as the vault CLI already does; `client/` (`apo-remote`), its CI job, `just client-install` and the setup build go. `APO_REMOTE_BIN` is no longer read |
| D23 Remove deprecated config (2026-12-23) | The git contract's `sync.on_block_command` (ignored and warned on 0.45; use `APO_GIT_SYNC_ON_BLOCK_ARGV`) and the `APO_SEARCH_EXCLUDE` fallback (use a search contract's `default_exclude`) are no longer read. Contract lint reports a leftover `on_block_command` as an unknown key, and the desk projection no longer shows it |
| D24 Extension seam (2026-12-23) | Optional features become extensions behind one registry (`apo_engine.extensions`, entry-point group `apo.extensions`, `APO_EXTENSIONS=all\|none\|list`), so core runs and demos alone. History sidecars are an extension: Apo does not impose companion files on a vault it did not create. Tools and parameters are frozen; an unloaded extension's parameter refuses with `extension_disabled`, and instructions and descriptions shrink with fewer extensions. Extensions move under `apo_engine/ext/`; a CI test forbids core → extension imports (ratchet allowlist). Steps S0–S6 land before rc.1. Detail: [extensions.md](extensions.md) |
| D25 Hints (2026-12-23) | Mission: Apo is the data plane for agent-tended knowledge vaults; it notices, the agent decides. One reply key, `hints[]`, replaces `tip`, `flaws[]`, `suggestions` and the query `hint` (no dual-emit; refusals carry hints too). Ranked by confidence and source, capped by `APO_HINTS_MAX` (default 3; applied fixes uncapped), `Extension.hints(ctx)` hook. Dismissal memory is out of scope. Detail: [hints.md](hints.md) |

## Soak coverage

The soak counts deprecation codes recorded by the live 0.45 server. 0.45.1 has
no code for the D11/D12 removals (`expected_mtime`, the `mtime` reply key,
`backlinks`, the `append`/`prepend`/`append_eof` ops, `target`), so zero counts
on 0.45.1 do not show those callers are gone. Live `vault stats` on 2026-12-15
showed `expected_mtime` on 130 of 232 `patch_note` calls in seven days.

Before the seven-day clock starts, deploy 0.45.2 (jenorris/apo#128, which
counts the 1.0 removals) to the live server. Until then, the gate does not
cover D11/D12.

## Branch model

- `main` — always releasable; carries 0.44.x and 0.45.x. Additive changes and
  warnings land here.
- `develop` — cut from `v0.44.0`, version `1.0.0.dev0`; removals and default flips
  only. After every `main` tag, merge `main` into `develop`
  (`chore/sync-main-into-develop`); never cherry-pick `develop` to `main`.
- `release/1.0` — cut from `develop` at the exit criterion; rc tags; merged to
  `main` at 1.0.0, when `maint/0.45` is cut.

## Triage

| # | Change | Verdict |
|---|---|---|
| 1 | `patch_note` strict by default; rolled-back rows say `rolled_back` | 0.45 adds `--no-strict` · 1.0 flips |
| 2 | Refuse blind `write_note` overwrite (incl. `.json`); `overwrite=true` | 0.45 adds `overwrite=` · 1.0 refuses with current mtime/hashes |
| 3 | `append_note` re-places list items | drop (0.44 tip stays) |
| 4 | Auto-fix opt-out | 0.45: contract `autofix_exclude: [globs]` |
| 5 | `move_note` tool; `place` op leaves MCP; `patch_note.path` required | 0.45 adds · 1.0 removes |
| 6 | `delete_note` tool; `lint fix`/`clone` move to `apo_admin`; `vault` read-only | 0.45 adds · 1.0 removes |
| 7 | `history` mixed browse/git params | 0.45 warns · 1.0 refuses; reply `source` → `mode` |
| 8 | Lean server profile | ~~drop~~ 1.0: `--toolset core` (additive, default `full`; reversed 2026-12-08 after the bench) |
| 9 | Hidden tool aliases (`read`, `search`, …) | 0.45 warns · 1.0 removes |
| 10 | `replace_text` `count:"all"`, `body_only` | 0.45 adds + frontmatter tip · 1.0 body-only default |
| 11 | `occurrence` on section ops | drop (breadcrumbs, `### level`, `chunk_hash`) |
| 12 | Collapse nullable optionals in published schemas | 0.45 (non-breaking; ~4,000 chars) |
| 13 | Enum hints for closed string params | 0.45 via `json_schema_extra`, not `Literal` |
| 14 | Omit default-valued reply keys | 1.0 |
| 15 | Hits drop `modified`, `heading_level` | 1.0 |
| 16 | `source`/`target` → `path`, `anchor` → `heading`, `size` → `file_bytes`, drop `total_flaws` | 1.0 |
| 17 | toc rows omit `chunk_kind: section` | 1.0 |
| 18 | Line-coordinate labels | drop (glossary line) |
| 19 | Delete dead `cli_apo.py` and the venv `apo` script | 1.0; module renames dropped |
| 20 | `memory_status` → `status`, `memory://` → `apo://`; contract filenames | 0.45 adds/dual-reads · 1.0 removes old names (not filenames) |
| 21 | Env-name aliases warn | 0.45 warns · 1.0 removes |
| 22 | Vault CLI stdlib HTTP transport; setup stops needing Go | 0.45 |
| N3 | Search-hit `content_hash` vs section hash domains | 0.45: distinct key or accept both |
| N4 | Two error channels | 1.0 (decision above) |
| N5 | Unscoped `replace_text` edits frontmatter | 0.45 tip · 1.0 body-only |

## PRs

To `main` (0.45): M2 golden reply-shape test + CLI tests in CI + `develop`/`release/**`
triggers · M3 deprecation plumbing (`deprecated:[codes]`, metrics, `vault stats`,
`APO_STRICT_DEPRECATIONS`) · M4 `overwrite=`, `--overwrite`, `--no-strict` · M5
`move_note`, `delete_note` tools (12 → 14) · M6 `apo_admin` `lint_fix`, `vault_clone`,
`import_note`, alias map with `status` · M7 `replace_text` additions, N3 · M8 schema
slimming, enum hints, lower ceilings · M9 contract resolver, dual-read, lint,
`apo-engine contracts migrate` · M10 vault CLI tolerant reader, strict everywhere,
stdlib HTTP · M11 env warnings, `apo://vaults`, alias deprecation, `history` warning ·
M12 `UPGRADING.md` skeleton, `VERSIONING.md` rewrite (git, branches, rc).

To `develop` (1.0), each with a golden-file update and an `UPGRADING.md` entry:
D0 setup · D1 strict default (M4) · D2 refuse blind overwrite (M4) · D3 remove `place`
from MCP (M5, M6) · D4 `vault` read-only, remove `apo_admin delete_note` (M5, M6) ·
D5 remove tool aliases (M11) · D6a reply renames (M2, M10) · D6b reply omissions ·
D7 `isError` on refusals · D8 body-only `replace_text`, `history` refusal (M7, M11) ·
D9 remove `memory_status`, `memory://`, env aliases, `cli_apo` (M6, M11) · D14
links follow moves (one transaction) · D15 milestone author is the caller · D16
`history_every` · D17 milestone `cause`, reserved `as_of`, sidecar format `"0.2"` · D18
scoped personas and `read_only_vaults` · D10 `release/1.0`, rc.1 (after D15–D17; D18
may follow in 1.0.x without a breaking change if review is not done by rc.1).

## Deprecation timeline

| 0.45 | 1.0 |
|---|---|
| Partial-patch warning (0.44); `--no-strict` | strict default |
| Blind-overwrite warning (0.44, incl. `.json`); `overwrite=` | refuse |
| `place` warns; `move_note` exists | `place` gone from MCP |
| `apo_admin delete_note`, `vault` lint-fix/clone warn; new routes exist | removed; `vault` read-only |
| alias tools, `memory_status`, `memory://`, old env names warn | removed |
| frontmatter-hit tip on unscoped `replace_text` | body-only default |
| vault CLI reads old and new reply keys | keys renamed, defaults omitted |

## Gates

Schema-size ceilings (lowered in M8) · golden reply shapes (a diff needs an
`UPGRADING.md` line) · tool-surface test (`test_apo_admin.py`; 11 tools in 1.0) ·
agent-success benchmark (`engine/benchmarks/agent_success/`, ~10 tasks on the local
model) at every rc and for D5/D7 · bench gate (`just bench`; thresholds in the decisions table) at every rc · CI runs `cli/tests`.

## Dogfooding `develop`

Own worktree and venv (`cd engine && uv sync --locked --extra mcp --extra dev`); never
`just setup`/`link-bins`/`watch-install` there. Run `apo-mcp` on port 8879 under a
separate `HOME`, against a vault clone or a live vault bound `read_only: true` with its
own index. Register it as `apo-dev`, outside every allow-list.

## Callers to migrate

Scripts calling `apo-local write` on existing notes (pass mtime or `--overwrite`; make any raw-write fallback loud) · MCP
allow-lists and permissions · mcp-apo skill (`place` → `move_note`, `delete_note`,
`memory_status`, strict/overwrite rules) · vault docs teaching `write_note` overwrite ·
Optima (`contract_path` after M9; pin `apo-engine>=0.45,<2`) · vault CLI on other
machines (deploy 0.45 CLI before any 1.0 engine). · git contracts that still set `sync.on_block_command`: move the command to `APO_GIT_SYNC_ON_BLOCK_ARGV` in the watcher's environment (D23) · scripts that call `apo-remote` directly: use `apo-engine call` (D22).
