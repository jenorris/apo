# Changelog

All notable changes to Apo (`jenorris/apo`) are documented here. Semver tags start with **v0.1.0**.

## [Unreleased]

Development toward 1.0.0 on `develop`: removals, default flips and the
features built on them. Most removals sit behind a 0.45 deprecation; D11 and
D12 do not (see the release plan's soak coverage). Plan:
[docs/release-1.0.md](docs/release-1.0.md).
Each change is listed in [UPGRADING.md](UPGRADING.md).

### Fixed

- Near headings and table columns in a refusal are `heading.did_you_mean` /
  `column.did_you_mean` hints with the candidates in `matches`. They were turned into
  `read_note` calls on paths that do not exist.
- `apo mcp` opens a new session when the engine has restarted, instead of failing every
  later call.
- A git self-heal probe that raises (a local git step timed out, the status file cannot be
  written) backs off like one that fails. It ran again on every watcher trigger.
- Near matches for a missing note read each index once, without walking the vaults, and
  `edit_notes` looks them up after releasing its note locks.
- Tool metrics count flaws again (`flaws_emitted`, `flaws_auto_fixed`) for MCP calls.
- `apo ls --field` takes any frontmatter key again, such as `Due Date` or `fällig`.
- UPGRADING: stop every Apo process before starting a new version (the note-lock count changed).

### Changed (breaking)

- **`hints[]` replaces `tip`, `flaws[]`, `suggestions` and the query `hint`**
  (D25). One ranked, capped list (`APO_HINTS_MAX`, default 3; applied fixes
  uncapped) with evidence (`why`), `confidence`, `source` and a ready-to-run
  `suggested_op`; `confidence` and `source` are omitted at their defaults
  (`medium`, `core`) to keep replies within the 1.0 reply-byte budget. Refusals carry hints too. New `Extension.hints(ctx)` hook;
  the history extension's `history.recorded` read hint is built on it. README
  states the mission: Apo notices, the agent decides, the files stay the truth.
- **Go client removed** (D22). `apo-engine call` and `apo-engine tools` speak
  MCP over stdlib HTTP (`apo_engine.remote`) with the flags, env, output and
  `isError` exit code `apo-remote` had; the vault CLI always uses its own HTTP
  client. `client/` (`apo-remote`, its image), the `go-client` CI job,
  `just client-install`, the setup build and `APO_REMOTE_BIN` are gone. Setup
  no longer needs Go.
- **Deprecated config removed** (D23). A git contract's `sync.on_block_command`
  is not read (0.45 ignored it with a warning; use `APO_GIT_SYNC_ON_BLOCK_ARGV`);
  contract lint reports it as an unknown key, and `vault(action=project)` stops
  rendering it in Git safety. `APO_SEARCH_EXCLUDE` is not read: default excludes
  come only from a vault's search contract.
- **`APO_VAULTS` is a supported registry** (D21). Loading is unchanged; the
  one-shot stderr note is gone and the docs stop calling it a legacy shim. It
  remains the only way to register a read-only vault.
- **Query expansion removed** (D19). `search_notes` drops `expand` and
  `intent`; `apo-local search` drops `--expand` and `--intent`;
  `APO_QUERY_EXPAND*` and `just setup-query-expand-model` are gone, along with
  `core.expand_query` and `core.search_expanded`. It was never enabled on the
  maintainer's install, and the two parameters cost every host 224 schema chars
  (all tools: 15,002 → 14,778). `search_lex_only` and `search_vector_only` stay.
- **`patch_note` is strict by default** (D1). A failed op rolls back the call;
  the rows of ops that had applied say `rolled_back`. Pass `strict=false`
  (`--no-strict`) for best-effort. Reply shapes: new case
  `patch_note.rolled_back`; `patch_note.partial` loses `deprecated`.
- **Blind `write_note` overwrites are refused** (D2): `overwrite_unconfirmed`
  with `actual_mtime` and the current hashes. Pass `expected_mtime`, a region
  hash, or `overwrite=true`. Reply shapes: `write_note.blind_overwrite` →
  `write_note.overwrite_unconfirmed`; new `write_note.overwrite`.
- **`place` op removed from `patch_note`** (D3). Use `move_note` (in-vault) or
  `apo_admin invoke import_note` (host or cross-vault copy); a `place` op gets
  `place_removed`. `patch_note` now requires `path` and `ops`; `archive.eligible`
  and misfiled-type lint findings suggest `move_note`.
- **`vault` is read-only** (D4): lint `fix` and the `clone` action move to
  `apo_admin` `lint_fix` / `vault_clone` (`moved_to_admin` otherwise).
  `apo_admin delete_note` is removed (10 capabilities); the desk projection
  no longer teaches it.
- **Hidden tool aliases removed** (D5): `read`, `search`, `write`, `append`,
  `patch`, `filter` and `APO_MCP_LIST_ALIASES`. Old names get a `ToolError`
  naming the `*_note` tool. `check_public_facts` no longer counts aliases.
- **Reply keys renamed** (D6a): search hits `source` → `path`; backlinks
  `target` → `path`; `append_note` `anchor` → `heading`; `read_note` `size` →
  `file_bytes`; lint `total_flaws` → `flaws_total` (the duplicate key is gone).
  Link-graph edges keep `source`/`target`. Golden shapes regenerated.
- **Default-valued reply keys omitted** (D6b): `failed: 0`, `partial: false`,
  `enforcement: "off"`, single-vault `qualified_path`, hit `modified` and
  `heading_level`, toc `chunk_kind: "section"`.
- **`isError` on refusals** (D7): `RefusalFlagMiddleware` sets the MCP
  `isError` flag on any `{ok: false}` reply; the reply is unchanged.
- **Body-only `replace_text`; strict `history(path=)`** (D8). Unscoped
  `replace_text` skips frontmatter (`body_only=false` to include it; a
  frontmatter-only match points at `set_field`). `history(path=)` refuses
  browse params, and its `source` key is now `mode`.
- **Old names removed** (D9a): `apo_admin memory_status`, the `memory://vaults`
  resource, and the dead `apo_engine.cli_apo` dispatcher with its venv `apo`
  script.
- **Old environment names removed** (D9b). A still-set `APO_COLLECTION`,
  `APO_COLLECTION_ROOT`, `APO_OKF_PROFILE`, `APO_MAX_CHARS` or `APO_OVERLAP`
  stops the engine and the watch wrappers with the new name; `WATCH_INTERVAL`
  and `WATCH_RECONCILE_INTERVAL` are ignored. `config.env_alias` →
  `env_renamed`. `deprecations.CODES` is empty at 1.0.

### Added

- **Restraint bench suite** (D25 H3). `just bench restraint`: six write tasks
  whose replies carry a right high-confidence hint, a wrong low-confidence
  hint or noise; passing means acting on the first and leaving the others.
  Crafted hints come from a bench-only extension on the `hints(ctx)` hook.
  Scored on its own; gates on no regression from its first crash-free run.
- **Core runs alone in CI** (D24, S6). A CI step and `just test-core` run the
  suite with no extensions loaded (2,246 pass, 222 skip as needing one);
  `@pytest.mark.extensions(...)` and `tests/extension_requirements.txt` say
  which. The boundary test now checks `apo_engine.ext` directly; the allowlist
  is gone. Fixed on the way: with history off, core stopped refusing writes to
  `*.history.yaml`; it refuses them again whatever is loaded.
- **History sidecars are an extension** (D24, S5): Apo writes nothing beside a
  note unless `history` is loaded. Core asks through `apo_engine.note_history`.
  The core → extension allowlist is now empty. What agents read follows the
  selection: with `APO_EXTENSIONS=none` the tool schemas are 13,663 chars
  (14,778 with all) and the instructions 466 (505).
- **OKF is an extension** (D24, S4). Typed notes, type profiles, computed
  fields and link-field declarations load through the `okf` service (asked via
  the new core module `apo_engine.concepts`), `write_prepare`, `vault_actions`,
  a new `admin_handlers` hook and `cli_commands`. Core → extension allowlist:
  29 → 12; every remaining entry is a history-sidecar import (S5).
- **Lint is an extension** (D24, S3). The library scribe (format auto-fixes,
  `flaws[]`, archival hints, corpus lint, skill-contract lint) loads through
  `write_prepare`, `write_review`, `read_flaws`, `vault_actions` and
  `contract_checkers`. With it off, Apo writes exactly what it is given. The
  frontmatter repair and the `Flaw` vocabulary move to core modules
  (`frontmatter_repair`, `flaws`). Core → extension allowlist: 39 → 29.
- **Git and Mermaid are extensions** (D24, S2). Core reaches them through
  service facades (`extensions.service("git" | "mermaid")`), the watcher's
  extension hooks and a new `apo_writes` event that arms the git-sync debounce.
  With either off, core takes a plain fallback or refuses with
  `extension_disabled`. Core → extension allowlist: 55 → 39.
- **First built-in extensions** (D24, S1). `auth`, `rerank` (with search eval),
  `telemetry` and `projection` moved under `apo_engine/ext/` and load through
  the registry; core reaches them only through hooks (`auth_provider`,
  `mcp_middleware`, `mcp_setup`, `contract_checkers`, `vault_actions`,
  `cli_commands`, `on_event`, `rerank`, `watch_hooks`, `on_contracts_changed`).
  Turned off, their vault actions refuse with `extension_disabled`, and
  `APO_MCP_AUTH` without `auth` stops the server instead of serving open.
  The core → extension allowlist drops from 67 to 55.
- **Extension registry** (D24, S0). `apo_engine.extensions` loads extensions
  from the `apo.extensions` entry-point group, selected by `APO_EXTENSIONS`
  (`all`, `none`, or names) and ordered by `requires`; `apo_admin status` lists
  them, and MCP instructions append each loaded extension's fragment. A test
  forbids new core → extension imports, ratcheting today's 67 down to zero
  (`tests/extension_boundary_allowlist.txt`). See `docs/extensions.md`.
- **`edit_notes`: atomic batch edit (more tier).** Up to 500 `edit_note` changes in one call, all or nothing: every `if_match` is checked under the note locks first, every new text is computed in memory, then notes and history sidecars commit in one `NoteTxn`. Any failure writes nothing and the reply lists each failing item. The MCP surface is 11 tools (about 14.2k chars).
- **0.45.2 on the 1.0 surface (contracts overlay, folder-scoped link fields, cross-repo links).** Merged from `main`. Links from GitHub URLs to registered vaults are now read through `query`: a `links` row with `status='foreign'` has `target` resolved to the note's path in `target_vault` when that vault is part of the query (`vaults=[...]`), by exact path, else a unique stem or title; otherwise `target` stays the link key. Folder-scoped ids (`link_fields` `under:` / `folder_note:`) resolve in `links`, `within` and `edges` as the index resolves them, and `move_note` rewrites them: a renamed note gets its new id, and a move out of the field's folder refuses (`link_rewrite_failed`). The 0.45.2 forward-compatibility code is not carried: on 1.0 the new names are the only names.
- **Retitle warning.** When `edit_note` or a `write_note` overwrite changes `title`, the reply's `warning` counts the in-vault links that reached the note by the old title and now dangle, with a `tip` (no schema change).
- **Bench: `--resume`, 4xx as failures, model profiles.** `bench.py --resume` continues the newest run with the same label, even from an earlier day: finished rows stay, crash rows are dropped and retried, and only the missing repeats run (before, a rerun with a tag truncated its results and a pause split one gate across tags). A model-server HTTP 4xx (context overflow, a malformed request) now counts as a failed run, not a crash, so it stays in the read pass rate; connection errors and 5xx stay crashes. `models.json` beside `bench.py` (optional) holds per-model `thinking` and `effort`, so they no longer depend on remembered environment variables; an exported `BAKEOFF_*` still wins. `--write-tasks` alone now skips reads (before it needed a dummy `--tasks`). `ruff` covers `benchmarks/` in `just lint` and CI.
- **Bench: abstention twins and a long-note edit probe.** The hard suite adds `h_twin_session`, `h_twin_story_date` and `h_twin_between`: the same questions as the `h_abstain_*` tasks about a second ship (The Heron) whose facts are recorded, so a model that answers "not recorded" to everything fails them. It also adds `ledgers/Watch Log.md` (280 days, about 35 KB, two identical east-wall lines a day) with write tasks `wh_log_gate`, `wh_log_insert` and `wh_log_patrol`, each graded on the whole note so an edit to the wrong day or the wrong one of two identical lines fails. Read runs log every call's arguments (`sql` for `query`). The hard fixture is now 76 notes, so hard baselines from before this change are not directly comparable.
- **History: who, which route, and why (D15–D17).** Milestone `author` is the
  caller: the bearer-token client name, a persona's `history_name`, or
  `<persona>:<email>`; stdio and the CLI keep `mcp` / `cli`. Type profiles take
  `history_every: [fields]`: a change to a listed field always appends a
  milestone instead of coalescing (contract lint checks it). `write_note`,
  `edit_note`, `edit_table` and `move_note` take an optional `cause` (a record
  note); milestones store it, coalescing keys on author + day + cause, and
  `query` exposes `milestones.cause`. A bad cause is refused (`bad_cause`)
  before the write. Sidecar format `"0.2"` (adds optional `cause`, reserved
  `as_of`); `"0.1"` files are read and upgraded on the next stamp. Bench suite
  `history` (`engine/benchmarks/sql_bakeoff/fixture_history.py`). Schema: each
  of the four tools grows 72 chars; the full surface is 13,969 chars and core
  5,904.
- **Scoped personas and read-only vault scopes (D18).** An `mcp-auth.json`
  persona may carry `vaults`, `default_vault` and `read_only_vaults`, enforced
  exactly like a scoped bearer token; a tokens-file entry may carry
  `read_only_vaults` too (a subset of `vaults`).
  - `write_note`, `edit_note`, `edit_table`, `move_note`, `delete_note` and
    `apo_admin` on a read-only vault fail with `read_only_vault` before any
    ops code runs; reads still work.
  - When every in-scope vault is read-only, the mutating tools are hidden
    from `tools/list`.
  - `read_only_vaults` outside `vaults` is a config error.
  - Persona scope comes only from `mcp-auth.json`: `apo_*` claims in the
    identity token are dropped.
  - Scoped clients (tokens too) can no longer pass `ref=` to `read_note` or
    `search_notes`: a git read resolves paths from the repository top, so
    vault roots that share one repository leaked each other's files.
  - Unscoped personas and tokens behave as before. See
    [docs/multi-vault.md](docs/multi-vault.md#vault-scoped-clients-tokens-and-personas).
- **Agents can register and rename OKF types, with the host's OK.**
  `apo_admin invoke okf_types`: `list`, `add_type` (class, history_fields,
  field_types, dated_lists), `rename_type` (contract keys and every note's type
  in one transaction) and `add_rule` (soft folder rules only). Each change is
  validated and dry-run first, keeps the contract's comments, and needs
  `confirm=true`; hard rules, computed fields and other contracts stay
  host-only. The contract refusal and the `vault types` tip name the route.
  Writes get `type.unregistered` (or `type.spelling` for a case-only variant).
  `vault types` reports spelling drift once, not again for the mirrored `type`.
- **Links follow moves (D14).** `move_note` rewrites every in-vault link the
  move would break or retarget, including the moved note's own relative links
  and frontmatter link fields, and leaves links that still resolve as written.
  The note, its sidecar and all rewritten notes change in one journaled
  transaction (`note_txn`): a failure restores every file, and a crash is rolled
  back on the next move or watcher start. A link it cannot rewrite safely
  refuses the move (`link_rewrite_failed`). `rewrite_links=false` opts out. On a
  3,200-note vault, a move that rewrites 640 links takes about one second.
- **History milestones link to git.** In git mode `history(path)` adds
  `commit_after` to each milestone: the note's first commit at or after its date,
  for `read_note(path, ref=…)`. `history migrate` sets `git_anchor` on imported
  milestones to the commit that added the line, and dates undated lines from it.
  It also parses table history one row per milestone, moves leading dates into
  `date`, and keeps struck IDs and struck whole cells as status markers.
- **Search ranks a log's newer dated sections first.** In an append-only
  thread, a fact is restated as it changes ("retention set to 90 days" …
  "changed from 90 to 400 days"). Hybrid search scored those sections alike and
  often ranked the oldest first, so agents answered "what is the current …" with
  the superseded value. On the long-notes benchmark, Apo arms failed that task
  6 of 6 times on a 5 KB thread. Without a date in the query, close-scoring hits
  from one note's dated sections now come newest first. See UPGRADING.md.
- **`read_note(path)` previews large notes.** Past 32 KB, a note with
  sections comes back as its intro plus the newest sections (about 8 KB), with
  `preview_truncated`, `sections_shown`, `sections_total` and a `tip`. Before,
  a 200 KB thread came back whole (211 KB), and the host's cap kept the *oldest*
  part, so agents reported stale owners and statuses. The preview is no write
  proof: no `mtime` or hashes. `force=true` returns the whole body. See
  UPGRADING.md.
- **History-sidecar benches B2–B4 and read hint** (history-sidecar plan, close-out).
  `read_note` adds `history_hint` when a note has milestones. The agent-success
  harness lands in `engine/benchmarks/agent_success/` with an `apo-core` arm and the
  `superseded` task family (`--styles inline,current`); `benchmarks/history_sidecar/`
  gains `replay.py` (B4, 26-week replay) and churn and index parts in `cost.py` (B3).
  Sidecar reads parse the engine's own format without YAML node construction
  (~5x faster stamps on long sidecars). Results: docs/plans/1.0-history-sidecar.md §8.
- **`read_note(mode=toc)` pages long outlines.** A 655-heading thread log
  returned a 56 KB outline, over a host's output cap; on the long-notes
  benchmark agents almost never used toc (15 of 672 reads). Past 60 headings the
  reply keeps the first 10 and last 20 entries, folds the rest into `toc_groups`
  line ranges, and adds `toc_total` and a `tip`; `start_line`/`end_line` with
  `mode=toc` return one range (existing parameters, no new ones). The 200 KB
  thread's outline drops from 56 KB to about 4 KB. See UPGRADING.md.
- **`apo-engine history migrate`** (history-sidecar plan, S2b). A dry run writes a
  review bundle for one folder (proposed note, proposed sidecar and diff per living
  note with body history, plus a flagged manifest) outside the vault; `--apply`
  writes the reviewed bundle and skips notes changed since the dry run.
- **`search_eval` scores superseded facts** (history-sidecar plan, S2a). A query
  with `stale: [old values]` (optional `current:`) adds a `superseded` block:
  `stale_snippet_rate` (expect-note snippets still holding an old value) and
  `contradiction_rate` (expect notes holding the old value, and the new one when
  `current` is set). Fixtures without `stale:` report nothing new.
- **History sidecars are stamped on writes to living notes** (history-sidecar plan,
  S1b). `write_note`, `append_note`, `patch_note`, `patch_notes` and table ops on a
  note whose class is `living` add or merge a milestone in `<stem>.history.yaml`
  with an op-derived summary (`owner: A → B`, `text changed in "Facts"`). Same
  author and local day merge into one milestone. `move_note` carries the sidecar,
  `delete_note` removes it, and the write tools refuse `*.history.yaml` paths
  (`engine_managed`). A stamp failure never fails the write; it adds a warning.
  Vaults without `class: living` see no change. Measured overhead (B3, temp vault):
  +0.3 ms p95 per living write with an empty sidecar, +1.9 ms with 100 milestones;
  record and unclassed notes unchanged.
- **History-sidecar class rules take `types` and never shadow** (fix to S0b).
  `path_rules[].types` limits a folder's `class` to listed okf_types (untyped notes
  count as `default_okf_type`). A record type is never made living by a path rule.
  A rule with only `match`/`class`/`types`/`notes` no longer takes part in the
  first-match lookup for enforcement and type, so it cannot shadow other rules.
- **History-sidecar lint** (history-sidecar plan, S0c). `history.in_body` (warn)
  flags a living note that keeps a History/Changes/Change log heading or a dated
  `**Correction YYYY-MM-DD` note in its body; records and unclassed notes are never
  flagged. `history.sidecar_invalid` and `history.sidecar_orphan` (error) check
  `<stem>.history.yaml` shape and its sibling note. Sidecars no longer get note
  detectors (OKF, format, links) in `vault(lint)` or `read_note(lint=true)`.
- **History-sidecar classes in the OKF contract** (history-sidecar plan, S0b).
  `type_profiles.<Type>.class` and `path_rules[].class` take `living` or `record`
  (precedence: see the class-rule `types` entry above). Living types may list
  `history_fields`. `vault(lint)` reports bad values as advisory `contract.*`
  findings. Nothing stamps yet (S1); a vault without `class` sees no change.
  Docs: [docs/contracts/history-sidecar.md](docs/contracts/history-sidecar.md).
- **Core toolset: `apo-mcp --toolset core` (or `APO_MCP_TOOLSET=core`).** On the 1.0 surface it
  lists six everyday tools (`search_notes`, `read_note`, `query`, `write_note`,
  `edit_note`, `delete_note`) and two on-demand tools: `more_tools` returns a
  specialized tool's schema, and `call_more` runs it (`move_note`, `edit_table`,
  `edit_notes`, `vault`). When it was benched on the 0.45 tools, the published surface dropped from
  6,670 to 2,241 tokens (−66%). Core schemas advertise fewer params, but calls
  still accept all of them. `apo_admin` is not reachable under `core`, and
  `call_more` refuses listed tools, so `delete_note` always reaches the host under its
  own name and its permission prompt applies. The default stays `full`, unchanged. On the
  agent-success bench (Qwen3.5-35B-A3B, 3 reps), core matched full on pass rate
  (36/36; lookup 117 vs 116 of 177) with 59% fewer prompt tokens per run. (The bench
  ran before `delete_note` joined core: +100 tokens, not re-benched.)
  Design and numbers: [docs/audits/1.0-tool-surface.md](docs/audits/1.0-tool-surface.md).

### Changed

- **`cause=` accepts a unique title.** `Snow Day 2026-12-17` or `[[Snow Day 2026-12-17]]` now resolves when exactly one note in the vault has that name (hidden folders are not searched; symlinks are checked as the file they point to). Two notes with the name still refuse with `bad_cause`, which lists them. Bench: Inkling 2 Mini `wf_snow_day` 7/12 → 5/5. It passed the title, got `bad_cause` and then edited the frontmatter field named `cause` instead of the parameter.
- **`query` stop rule covers "subject found, fact absent".** The rule now reads "if two different lookups return nothing, or rows find the subject but none states the fact, say it is not recorded." A/B on Qwen4 (abstention tasks plus `f_health`, `f_maple`, `h8_deep`, n=4): family passes 19/20 → 20/20, hard 16/16 both; runs with a repeated call 23/36 → 16/36; prompt tokens −21% family, −9% hard. Hard calls p90 31 → 43 from one long run.
- **`query` stop rule names an evidence budget.** The rule now ends "say it is not recorded; the note, its milestones and one fts query suffice." The description cap is 1,572 chars (was 1,520), so the added words do not push frontmatter columns out; the query tool ceiling is 1,980 chars and the MCP surface ceiling 15,500 (were 1,920 and 15,000). A/B on Qwen4 (three abstention tasks, three twin tasks with the fact recorded, `h8_deep`; n=8, run twice): passes 54/56 → 56/56 and 56/56; median calls on the abstention tasks 36/30/25 → 18/22/24 and 16/21/19; prompt tokens 59.5k → 38.2k and 39.4k. Four other candidates (an edit-day label on milestone dates, a coverage line on empty results, a louder repeat notice, a query tip after a run of reads) did not reach a 25% call cut and are not shipped.
- **Refusals say how to recover.** Mined from 26.5k bench calls (867 refusals). A missing note (`read_note`, `edit_note`, `edit_notes` items) now carries `suggestions`: the same path in another vault the client can see (as `vault:path`), else notes in the client's vaults whose title or file stem matches; with none, `tip` gives the `query` that finds the path. A vault-scoped client is never shown another vault's paths. `query`'s `sql_error` `hint` now names the fix: which view has the column (`from_name` → `edges`), `name` → `notes.title`, `content`/`text`/`body` → `chunks.text` or `fts`, `rowid` → order by path or date, `props` has no `title` (join `notes`), a close match for a typo, and for a bare `from`/`to` to write it in double quotes. `read_note(ref=)` with no such ref (or no git) gives a `tip` with the `milestones` query for that note's past values. Top refusals before: `read_note` not_found 196, `edit_note` not_found 95, `query` no such column about 90, `ref=` not found 29. `APO_UPDATE_REPLY_SHAPES=1` now reaches the reply-shape test (the test conftest cleared it with every `APO_*` name).
- **Smaller read replies.** `query` lists only lagging vaults in `index_lag`, and its names-only lag warning fires only when a lagging note appears in the rows or the SQL. `search_notes` hits drop `modified`, `content_hash`, `bytes` and `section_bytes` unless `explain=true` (`read_note` gives the etag). Probe: a search reply 1,415 → 971 chars, a `within` query 568 → 309. A/B on Qwen4 (same slice, n=4): family prompt tokens 90.1k → 59.7k with passes level (19/20); hard 16/16 → 15/16 (one `h8_deep` miss).
- **`query` hints at `within`.** When a containment field (contract kinds and `link_fields`, for example `location`, `part_of`) is compared by `=`, `LIKE` or `IN` and the query does not use `within`, the reply's `hint` says that field is one hop only and gives a `within` example. A/B on Qwen4 (five location tasks, n=4): 19/20 → 20/20, median calls 10 → 5, prompt tokens 39.8k → 31.7k.
- **`cause=` refusals teach, and a cause may be in another vault.** A bad cause still refuses the write (`bad_cause`, nothing written). The message now says a cause is the path of an existing record note, not a description of the change; offers "did you mean" when the text contains a real record path; and says to leave `cause` out when no record exists rather than create one to cite. `vault:path` names a record in another registered vault and is stored qualified in `milestones.cause`; a prefix naming the vault being written is stored as the plain path. The parameter description is now "Path of the note this change comes from (request, event); vault:path if elsewhere." Writes A/B on Qwen4 (all hard and family write tasks, n=4): rejected causes 46/418 write calls (15 of 40 runs) → 3/337 (3 runs, all a correct refusal where no record exists); passes 39/40 → 40/40; runs that record a cause 11/40. An "omit if none" wording reached 0 rejections only by omitting the cause (1/40 runs recorded one) and is not shipped.
- **`apo` CLI finds a vault's own engine.** Without `$APO_MCP_URL`, the CLI reads `mcp_url` from the nearest `.apo/engine.json` at or above the current directory and exports it so `apo-remote` uses it too; otherwise it uses `http://127.0.0.1:8878/mcp` as before. A vault registered only with a second engine (another branch or port) no longer reports "not inside a vault". `apo vault` now also prints the engine and where it came from, and the not-inside-a-vault error names the engine it asked and how to point at another.
- **`query` description:** adds one-line `within` and `edges` examples and "do not re-read notes to confirm a query"; link-field columns are listed first so compaction keeps them. The description budget is 1,800 chars (was 1,500). A/B on Qwen4 (8 costliest tasks, n=4): `h8_deep` 1/4 → 4/4 and median calls about halved.
- **`query` description: stop rule.** Adds "Answer once each claim is backed by a returned row; if two different lookups return nothing, say it is not recorded." The query tool budget is 1,920 chars (was 1,800); the description cap is 1,520. Sample A/B, 13 hard and family tasks: Inkling 2 Mini hard passes 15/20 → 19/20 (n=2); Qwen4 median calls 15 → 8 and abstention calls 24 → 10, with hard passes 40/40 → 36/40 (n=4). A no-progress reply tip was benched in the same A/B, added nothing on either model, and is not shipped.
- **`move_note(overwrite=true)` keeps the replaced note's history.** Its milestones stay first, the moved note's follow renumbered, and a milestone records the merge, in the same transaction. Before, the replaced note's sidecar was deleted.
- **1.0 MCP surface: SQL reads, universal writes.** The surface is now 10 tools and about 14k chars (was 13 tools and 24k; 11 tools with `edit_notes`, above).
  - `query` is read-only SQLite over the `notes`/`props`/`links`/`chunks`/`fts`/`milestones` views.
    - Its description is in DDL form, listing the live frontmatter columns.
    - Every reply reports index lag.
  - `edit_note` takes `if_match` plus a JSON Merge Patch, `{old,new}` edits and append.
  - `edit_table` runs one SQL `UPDATE`/`INSERT`/`DELETE` on a note's GFM table.
  - `read_note` and writes return `etag`.
  - Removed: `filter_notes`, `graph_neighbors`, `history`, `patch_note`, `append_note`, `patch_table`, and `expected_*` on MCP.
  - The `core` toolset is six tools.
  - Bake-off (Qwen4-35B-A3B):
    - reads: 52/52 vs 50/52 for the 0.45 tools, at about half the prompt tokens;
    - writes: 24/24 vs 20/24, at a quarter of the prompt tokens.
  - See [docs/mcp-1.0.md](docs/mcp-1.0.md).
- **`query` views for contracts, containment and routes.** New views: `types` (OKF type registry and the types notes use), `link_fields`, `within` (containment at any depth), `edges` (route notes). `milestones` now gives list-field changes as `added`/`removed` rows in a new `change` column; before, `fooled: −[[Garrick]]` produced no field row. Hard-suite bench (H1–H8 campaign fixture, `BAKEOFF_SUITE=hard`): see `engine/benchmarks/sql_bakeoff/results/qwen4-hard-summary.md`.
- **`query` replies:** a 0-row result that compares frontmatter columns carries `hint` with the values those columns hold. The stale-index `warning` now appears only when a returned path lags or the rows carry no paths; `index_lag` is still in every reply. `milestones` parses sidecars with libyaml (about 8x faster: 1,600 sidecars took 1.3 s per query before).
- **`query` surface.**
  - Repeat tip: a read-only call (`query`, `read_note`, `search_notes`) that repeats an earlier one in the session with an identical result, and no write since, gets `repeat_of` and a `tip`. Nothing else in the reply changes.
  - Contracts can mark containment (`contains: true` on a `link_fields` entry, or `containment_kinds:`) for `within`, and declare `edge_kinds: [{from, to}]` pairs for `edges`; `route_from`/`route_to` stay.
  - `fm` is cut at 600 characters (other text cells at 2,000); `cells_cut` says so.
  - New `fields_at(path, vault, field, value, as_of)`: a field's value on a past date, rebuilt from `milestones` (prototype; needs `as_of='YYYY-MM-DD'`; limits in docs/mcp-1.0.md).
  - Parsed history sidecars are cached in process by (path, mtime, size): on 3,200 notes with 1,600 sidecars, repeated `milestones` queries went from about 470 ms to about 240 ms.
  - The tool description drops `CREATE VIEW` and cuts the frontmatter column list to fit its budget (most-used keys first); `schema()` has them all.
- **1.0 reply keys and surface (operator decisions 2026-12-11).** One name per
  concept: `bytes`, `modified` (float; write guard `expected_modified`, old
  name refused), `tip`, `op_index` on patch result rows, `bad_request`.
  `filter_notes(sort="modified")`. Removed with no deprecation: the `backlinks`
  tool (use `graph_neighbors(direction="in")`), the `append` / `prepend` /
  `append_eof` patch ops (use `append_note`), the `target` alias. `apo-remote`
  refuses its pre-1.0 flags and environment names. The history-sidecar contract
  states Markdown notes only. See UPGRADING (D11–D13).
- **History sidecars (`<stem>.history.yaml`) are never indexed** (history-sidecar
  plan, S0a). The default ignore gains `*.history.yaml` at any depth, so the index
  walk, the watcher, the git catalog and `apo okf` skip them. Indexed, each sidecar
  was a title-match twin of its note: on the superseded-facts bench they took 67 of
  160 top-5 slots. `history(path)` will read them (S1). A note named
  `history.yaml` (no stem dot) is still a note. Plan:
  [docs/plans/1.0-history-sidecar.md](docs/plans/1.0-history-sidecar.md).
- **Reindexing a changed note rewrites only the chunks that changed** (audit
  P2). The index used to delete and reinsert every `chunks`, `vec_chunks` and
  `chunks_fts` row of a note on any edit, so an append to a long thread note
  cost O(note size). Apo now matches old and new chunks by
  `(content_hash, chunk_kind)` (in `ord` order for duplicates). A matched row
  keeps its id, vector and FTS row; its `ord`, lines, `chunk_hash`, heading and
  table columns update in place. Only removed chunks are deleted and only new
  ones inserted. A failed embed still keeps the note's previous chunks. The
  oversize check also skips the markdown clean for short sections without a
  table, and a long section's cleaned text is computed once per reindex.
  Thread-append reindex (synthetic benchmark, embedding excluded): 100 KB
  15.9 → 5.3 ms, 200 KB 39.7 → 9.5 ms. `chunk_hash` anchors behave as before:
  a chunk whose lines move gets a new hash. No schema change and no reindex
  needed.

### Security

- **`move_note` no longer shows a scoped token other vaults' text.** `links_not_rewritten` listed the linking notes of every registered vault, with their paths and lines. A scoped token now gets only the vaults it may read; links from others are neither listed nor counted.
- **Lint and recovery warnings no longer name notes in vaults a scoped token may not read.** `read_note(lint=true)` and `vault(action=lint)` suggested `[[secret:note]]` for a broken link when a hidden vault had that note, and a cached sweep could be served to a caller with another scope. A warning about notes kept after a crash gave their full paths; they are now `vault:path`, hidden ones are left out, and the server log keeps the full list.
- **`cause=` no longer reveals other vaults to a scoped token.** It resolved and suggested note paths in every registered vault. A vault outside the token's scope is now treated as not registered, so a real path and a made-up one get the same refusal.
- **`apo` does not send `APO_MCP_TOKEN` to an address a folder chose.** Running `apo` inside an untrusted folder sent the token to the `mcp_url` in its `.apo/engine.json`. It now goes only to this machine or to `$APO_MCP_URL`, and a refusal says how to trust the address.
- **`edit_table` statements have limits.** A recursive statement could hang the server or use up its memory. Statements now stop at 2 seconds, 4 MB per value, 64 MB in total and 10,000 rows, and nothing is written.
Security review of the P0–P3 integration (2026-12-16). Each item has a regression test.

- **Scope check sees every vault prefix (H1).** `VaultScopeMiddleware` spotted `<vault>:` prefixes
  only against the server's vault list, which changes at start and `reload_config`, while ops
  resolve prefixes through the auto-refreshing registry. After a vault was added on disk, a scoped
  client could search it with `folders=["<own>:x", "<new>:y"]`. Every prefix-shaped head now counts
  as a named vault, registered or not, and must be in scope; the middleware also reads the live
  registry. `search_notes` refuses a folder prefix outside an explicit `vault=` / `vaults=` instead
  of adding that vault.
- **Case aliases of protected files (H2).** On a case-insensitive filesystem (macOS APFS default),
  `write_note("n/a.HISTORY.yaml")` overwrote the history sidecar (forged authors) and
  `System/Contracts/…` overwrote contracts. The sidecar and contract checks now compare casefolded.
- **Scope keys fail closed (M1).** A tokens-file or persona entry with `default_vault` but no
  `vaults`, or a near-miss scope key (`vault`, `Vaults`, `readonly_vaults`, `read_only_vault`,
  `read_only`, `scope`), was loaded unscoped. It is now a config error. See UPGRADING.
- **`milestones` / `fields_at` walk (M2).** The query-time sidecar walk now applies
  `.indexignore` / `APO_IGNORE`, skips every dot directory and skips symlinked sidecars; before, it
  could read a sidecar-named symlink to any file the server could read.
- **Repeat tip per caller (L1).** The repeat-call memory was keyed by conversation id alone, so all
  clients of a shared HTTP server shared one bucket and saw each other's call numbers. It is keyed
  by caller identity, scope claims and conversation id; an anonymous HTTP call with no conversation
  id is never tagged.
- **`cause` checks the resolved file (L2).** A symlink such as `leak.md -> .env` passed the
  hidden-path and sidecar checks, which ran on the typed name. They now run on the resolved path,
  which must also be a Markdown, YAML or JSON note.
- **Milestone author names cannot collide (L4).** A token client named `mcp`, `cli` or `apo`, or a
  persona `history_name` equal to one of those or to a token client name, is refused at load. See
  UPGRADING.
- **Scoped `query` description (L6).** The `query` tool description built at start lists
  frontmatter keys from every vault. Scoped clients now get one built from their own vaults.
- **`query` time cap covers the fills (L7).** The `milestones` / `fields_at` fills ran before the
  time cap started; a fill past `timeout_ms` now returns the same `timeout` error.

### Fixed

- **Search pages no longer repeat or lose hits.** The ranking changes with the
  number of hits fetched, so each `offset` sliced a different list. Pages are now
  slices of one list. The first page keeps its hits and order, except that a hit
  found through two overlapping `folders` shows once, and a page an `exclude` glob
  left short is filled. A later or short page runs more searches (usually two for
  the second page), and reranks each time when the reranker is on. With an
  `exclude` glob, hits ranked behind about 1,000 excluded ones can still be missed.
- **A refused `write_note` gives no way to replace a note that a plain read shows
  only in part.** For a note over 32 KB (`APO_FILE_PREVIEW_BYTES`),
  `overwrite_unconfirmed` and `write_note`'s `stale_write` no longer return
  `actual_modified` and hashes. Read it with `force=true` first.
- **A `type` that is not text no longer stops lint.** One note with an unquoted
  `type: [[Meeting]]` made vault lint, `lint_fix` and `history migrate` fail with
  `TypeError`.
- **`apo-local patch-table` applies all ops or none by default**, like
  `apo-local patch`. `--no-strict` keeps best-effort.
- **Vault-scoped tokens can use the core toolset.** `more_tools` and `call_more` were
  refused for them. The tool `call_more` runs gets the same scope checks as a direct call.
- **`call_more` is published as destructive** and `more_tools` as read-only, so a host
  that prompts for destructive tools prompts for `call_more`.
- **`apo replace --first` works when the text occurs more than once.** `edit_note` refuses an ambiguous match, so `--first` failed in the case it is for. It now sends the first match with enough of the text after it to be unique.
- **`apo field` replaces an object instead of merging into it.** Setting `meta` to `{"a": 1}` kept the old keys. A null inside an object value is refused, because a merge patch cannot store it. Nested names (`meta.deep`, `meta.due-date`) report their old and new values, and a change of type alone (`1` to `true`) is no longer reported as `NO CHANGE`. `--lock-field` covers the field however it is named, what is inside it, and a change to an object that holds it. An edit elsewhere that would change what a lock points at, such as removing an earlier list item or adding a second item with a locked id, is refused too.
- **`frontmatter_patch` reaches every key a read shows.** A null for `b.c`, `2024` or `on` (shown as `true`) was skipped silently, and `due-date` was refused. Names inside an object are now plain keys, as in RFC 7386: `{"meta": {"b.c": 1}}` sets the key `b.c`, where it used to nest `c` under `b`. A top-level name the note does not have can still be a path (`meta.owner`), and a path can quote a key: `meta."b.c"`. See UPGRADING.
- **Editing one field no longer turns another's `yes`, `on` or `10:30` into text.** These words, when written without quotes, are a boolean or a number to YAML 1.1 readers. Every frontmatter write put quotes around them, so `published: yes` became the string `'yes'`. They are now written back as they were.
- **An edit under `heading` ignores its heading line.** Text that also occurs in the heading counted as a second match and was refused, though an edit never changes that line.
- **An etag from a partial read no longer lets `write_note` replace the whole note**
  (#171). A read with `heading=`, `mode=toc`, `max_chars=`, a line range, `chunk_hash=`
  or a `fields=` that hides keys returns an etag ending in `-partial`. `edit_note`,
  `edit_notes`, `edit_table`, `move_note` and `delete_note` take it as before, and the
  etag an edit or move returns stays partial. `write_note` refuses it on an existing note
  with `error: "partial_read"`: use `edit_note`, or `read_note(path, force=true)` first.
  A partial read that happens to show the whole note returns a normal etag.
  `apo-local read` replies carry `partial_read: true` instead; `apo-local write` does not check it.
- **Git sync recovers from a lost push race and from a block.** When another
  clone pushed first, the vault went to `blocked` and stopped committing,
  pulling and pushing until someone ran `clear_block`, even after the
  repository was fixed by hand. Sync now fetches, rebases its commits onto the
  branch's upstream and pushes again, and the watcher probes a blocked vault at
  120s × 2^n (capped at an hour). Conflicts, refused pushes and auth failures
  stay blocked, without repeating the block hook. `git_sync action=heal` probes
  now; `sync.self_heal: false` turns this off. `index_health` and `doctor` flag
  `git_sync_blocked`, and `git_sync_offline` after a day. Git-sync log lines
  name their vault.
- A refusal whose `suggestions` became `path.did_you_mean` hints no longer
  also carries a tip pointing at the retired `suggestions` key.

- **`query` warns when index lag can change the answer.** Since the reply diet, a reply with no note paths warned only when a lagging note's name was in the rows or the SQL, so `COUNT(*)` and other number-only replies silently used stale rows. Number-only replies now always carry the warning. Replies also warn when a lagging note is not in the rows but changed a field the query filters on, because it may now match on disk (it used to warn only when a lagging path was returned). With more than 5 notes behind, every query warns.
- **Crash recovery keeps later edits.** Rolling back an interrupted move or batch overwrote notes changed since the crash, without taking their locks. It now undoes a note only when it still holds what the interrupted change left there. Others are kept and named in `warning`, and their earlier text is saved in `txn/kept/`.
- **`edit_table` compares numbers as numbers.** `Qty > 1` matched every row and `Qty = 1` none, because cells are text. Deleting the last rows no longer removes the header.
- **`edit_note` / `edit_notes` refuse malformed edits.** A missing or misnamed `new` deleted text and a null wrote `None`. `heading` now applies to `{after, new}`, `position: "start"` works without a heading, and `frontmatter_patch` follows RFC 7386 for `{}` and for null on a missing key.
- **`move_note` changes only links to the moved note.** Moving `Harrow` also rewrote `Harrow Keep` and neighbouring frontmatter fields. Unquoted inline lists are rewritten, a symlink to a linking note no longer blocks the move, and the refusal no longer advises a parameter MCP does not have.
- **Folders starting with a dot are not indexed.** `.obsidian` and `.trash` notes could appear in search and block moves.
- **Links catch up with a contract saved during a link refresh.** A contract saved while a refresh or a full rebuild was reading notes was marked as applied, so its new `link_fields` had no effect until the contract changed again.
- **Table cells keep an escaped pipe.** Writing back a cell with `\|` split it in two.
- **`query` survives unindexed and many vaults.** One vault without an index broke every default query, and more than 10 vaults raised an error in `query`, `schema` and not-found suggestions.
- **The lag warning is accurate.** It named at most 5 notes and called all others current.
- **`milestones` and `fields_at` keep every change.** Changes cut from a long summary as `(+N more)` were lost. They are now stored in `summary_more`, and older cut history is reported as incomplete.
- **Search pages do not overlap.** Moving newer dated sections up depended on the page, so a result could repeat while the newest was never shown.
- **Built-in extensions load with stale install metadata.** After a pull without a reinstall the engine ran with none, silently.
- **Locking every note uses 64 files, not 256**, which exceeded launchd's default limit. Running out of files is now a lock failure (git sync reports `busy`).
- **`apo read` and `apo replace` see the whole note.** Notes over 32 KB were cut to a preview without saying so.
- **Event-stream replies with U+2028, U+2029 or U+0085 parse** in `apo` and `apo-engine call`.
- **`engine/scripts` run again.** `hygiene_batch.py` failed on a moved import and `lint_batch.py` on every run (`moved_to_admin`). Both are now linted and tested.
- **`suggested_op` names live tools.** Flaws from writes and lint suggested `patch_note`, which 1.0 removed. They now suggest `edit_note` with its `path`: known values are in `frontmatter_patch`, and keys the caller must write are listed under `needs` (`{"needs": {"frontmatter_patch": ["description"]}}`) instead of being sent as null, which a merge patch reads as delete. `skill.no_upstream` now names its tool, and the engine-fixed foreign-link flaw no longer carries an op (`evidence.suggested_target` has the target). `apo types` no longer fails on a suggested move.
- **No message or generated policy names a removed tool.** `vault(request={action: project})` still taught `append_note`, `patch_note`, `filter_notes`, `graph_neighbors` and `expected_modified`, and so did about 20 refusals and hints (`overwrite_unconfirmed`, `unsupported_format`, `stale_write`, history sidecars). They now name `edit_note`, `edit_table`, `query` and `if_match`; `apo-local` errors name its own verbs (`patch`, `patch-table`, `filter`). Habit ids in vault contracts (`patch_note_wire`, `prefer_append_patch`, …) keep their names. The docs follow, and `check_stale_vocabulary.py` now refuses the removed names there (it replaces `check-filter-notes-wire`).
- **`vault stats` `write_habits` counts 1.0 edits.** It counted only `patch_note`, so it was always 0. `patch_note_calls` is now `edit_calls` (`edit_note`, `edit_notes`, `edit_table`), and `expected_modified_set` counts calls that pass `if_match`.
- **`read_note` keeps its `tip` over MCP.** The 1.0 reply trimming removed it, so agents never saw that a note has recorded history, nor how to read the rest of a shortened long note, outline or section. The history tip is now the exact `query` on `milestones` to run (`apo-local history` on the CLI). Write tips are still trimmed.
- **`apo ls -f` works on notes with long frontmatter.** It read the whole `fm` cell, which `query` cuts at 600 characters, so one long note made the listing fail with a JSON error. It now asks only for the fields it shows, reads values over the 2,000-character cell limit in pieces, and refuses a field name with characters other than letters, digits, `_`, `.` and `-`. `apo mcp` returns an unexpected error as a tool error instead of exiting.
- **Repeat tagging works while a vault lags.** The repeat-call hash ignored only top-level `ms`, so `index_lag.<vault>.oldest_pending_s`, which grows with the clock, made every repeated `query` look new whenever a note waited for the indexer. Clock fields are now ignored at any depth. The bench missed this because its fixtures pin mtimes in the future.
- **`query` 0-row `hint` reads the view you queried.** It always listed `notes` frontmatter values, so a `milestones WHERE cause='Snow Day…'` miss said the value was "in use", and Qwen4 re-ran the query 10 times (`f_snow_cause`). The hint now takes values from the queried view (`milestones.cause: …`), or points at `notes.<col>` when that view lacks or leaves the column empty.
- **`query` refuses oversized values and renders blobs.** `SELECT randomblob(16)` broke reply serialization (an exception instead of `{ok:false}`), and `randomblob(1e9)` allocated 1 GB. Blob cells are now `<blob N bytes>`, and the caller's statement runs under `SQLITE_LIMIT_LENGTH` of 4 MB (`sql_error`: string or blob too big).
- **`edit_notes`: one note, two spellings (L3, security review).** Duplicate detection keyed on the
  typed path, so `n/a.md` and `./n/a.md` (or a case alias or symlink) both passed, both computed from
  the same text, and the later write dropped the earlier. Items are keyed on the resolved file
  (`duplicate_path`), and the reply and sidecar use the resolved path.
- **Token rescope reports dropped read-only vaults (L5).** A rescope already kept the
  `read_only_vaults` that stay in `vaults`; the reply now also lists the ones it dropped as
  `read_only_vaults_dropped`.
- **`set_field` no longer turns numbers into strings.**
  - A numeric or boolean string sent for a numeric or boolean field keeps that field's type.
  - `set_field.value` no longer defaults to `""`.
  - The 0.45 tools wrote `level: "6"` in 4 of 24 bench writes.
- **Engine internals: no re-export lists, one owner for reply keys (review
  findings 11, 12).** `apo_engine.core` and `apo_engine.ops` are read-through
  facades: `core.<name>`/`ops.<name>` resolve to the module that defines the
  name, assigning to them raises and names that module, and `ops` no longer
  exposes private `_x` names (import them from the role module). The
  `__owned__` lists and the "re-export every function" rule are gone, 173
  unused imports with them; `just check` runs everything CI does and `just lint`
  runs ruff's correctness rules (`[tool.ruff]` in `engine/pyproject.toml`).
  Plugins that patched `core.embed` patch `embeddings.embed`. The 1.0 reply key
  names live in `reply_keys`, and a test keeps retired keys out of every reply.
  `ref=` replies drop `source: "git_ref"`; `history` without git reports the
  file's own `modified`. The argument alias policy is written down in
  UPGRADING.
- **Smaller fixes from the 2026-12-15 review.** Watcher liveness comes from
  `watch.lock`, so a hand-started watcher no longer lets `reindex` run a second
  index writer, and the launchd wrapper runs in discovery mode without
  `APO_NOTES_ROOT`. A truncated section read (`heading=`, `chunk_hash=`) is no
  write proof, like a whole-note preview. `move_note` plans under the moved
  vault's own rules and backs files up by copy where hard links are missing.
  `apo_admin` reads `"false"` as false and reports bad values as
  `bad_parameters`. A read-only reader survives an index from an older engine.
  A failed index enqueue is reported in the reply. The Docker image documents
  its one reachable mode (0.0.0.0 with auth), ships `git`, and is built in CI;
  a missing `git` binary is a failed result, not a crash. A test keeps the
  version strings in sync. Employer ticket data left the public tree.
- **Every vault writer takes the note lock; git sync waits for writes.**
  `lint_fix`, hygiene, `okf fix`/`linkify` and contract migrate wrote with no
  lock and could overwrite an agent's edit. They now rewrite each note under its
  lock, re-fix from current text if it changed, and skip a note still busy after
  `APO_NOTE_LOCK_WAIT_S`. Git sync's merge, rebase and commit hold every note
  lock (`APO_SYNC_LOCK_WAIT_S`, then `busy` and a retry), roll back crashed
  move transactions first, and never commit engine staging files. This also
  serializes sync across the watcher and MCP processes (review finding 13).
- **1.0 surface fixes from the 2026-12-15 review.** The vault CLI refuses to
  write when a read reply has no `modified` (a 0.45 engine), instead of writing
  unguarded. `apo_admin lint_fix` refuses a `read_only` vault. `patch_table
  strict=false` returns `ok: true` with `partial` and `first_error` when some
  rows were written (it set `isError` for a call that changed the note); a
  strict failure marks earlier rows `rolled_back`. Vault-scoped tokens can call
  `move_note` and `delete_note`, with `src`/`dst`/`path` prefixes checked.
  `move_note` is annotated destructive (`overwrite=true` replaces `dst` unseen).
  `vault stats` reports `write_habits.expected_modified_set`. A stale
  `chunk_hash` on `read_note` says how to recover. Docs, the Dockerfile and the
  archival contract no longer teach removed names, and
  `check_stale_vocabulary.py` now rejects the 1.0 removals in docs.
- **Search keeps a short thread's newest restatement in view.** The per-note
  diversity cap could fill a thread's slots with older dated sections, so the
  section that changed a fact never reached the newest-first order (long-notes
  bench: 5 KB `superseded` 0/6, now 6/6). A capped note now also admits its newest
  in-band dated section when the query names no date. See UPGRADING.
- **Holistic review (2026-12-11).** Only Markdown notes own a history sidecar:
  `move_note`, `delete_note` and `history(path)` on `x.yaml` / `x.json` no longer
  touch `x.md`'s sidecar. An undecodable sidecar no longer breaks `move_note` or
  `history(path)`. `send_note` / `import_note` overwrites stamp living notes.
  Partial patches keep the "history not stamped" warning. `patch_table`'s
  `strict` default is `true` in the schema and `strict=false` is honored.
  `history migrate --apply` refuses manifest paths outside the vault.
  `lint_batch.py` reads `flaws_total`. Golden reply shapes cover `move_note`,
  `delete_note`, `history(path)` and `read_note` with `history_hint`. Stale docs
  (`WATCH_INTERVAL`, archival `place`, `vault` docstring, telemetry hook tool
  list, release-plan status) fixed; UPGRADING and the glossary describe sidecars.
- **A table edit stripped backslashes from rows it did not touch.** Any table
  op (`update_cell`, `update_row`, `append_row`, `delete_row`, `replace_table`,
  `alter_table_schema`) rewrote `C:\Users\jn` as `C:Usersjn` and `\d+` as `d+`
  in every row, and replied `ok: true`. The parser now unescapes only `\|`, as
  GFM does, and keeps every other backslash literally; writes escape pipes only.
- **Vault writes could create host-tool configuration.** The path guard refused
  only `.git`, `.env*` and `.apo`, so `write_note` could create
  `.claude/settings.json`, `.mcp.json`, `.github/workflows/*.yml` or
  `.pre-commit-config.yaml` inside a vault, which hosts, hooks and git sync then
  run or push. Reads, writes, deletes and the index now refuse every path
  segment that starts with a dot (`bad_path`).

## [0.45.2] — 2026-12-21

Forward compatibility with 1.0, plus multi-vault links. Callers can now use the
1.0 names on 0.45 (`expected_modified`, `modified`, `bytes`, `sort="modified"`),
and the deprecation counter sees the callers 1.0 would break. Mounted vaults gain
a contracts overlay and folder-scoped link fields, and GitHub URLs between
registered vaults resolve as cross-repo links. Link extraction re-runs once after
upgrading (no re-embed). Tool descriptions changed: quit Cursor/Claude fully
(Cmd+Q) after upgrading.

### Added

- **Contracts overlay for mounted vaults.** An `APO_VAULTS` entry takes an
  optional `contracts` directory. Its contract files win per id over the
  vault's own `system/contracts/`, so a read-only repo can get OKF
  `link_fields` (or any contract) without a commit to that repo.
  `vault(contracts)` reports them as `source: overlay`. See
  [multi-vault](docs/multi-vault.md#contracts-overlay).

- **Folder-scoped link fields.** A `link_fields` entry takes `under` (and
  optionally `folder_note`), so a bare id resolves only to the note with that
  stem under that folder, or to `<id>/<folder_note>`. On a pilot corpus that
  relates notes by per-folder ids, scoped fields resolve 642 of 643 relations,
  against 555 by vault-wide stem. See [links](docs/links.md#folder-scoped-ids).

- **Cross-repo links between vaults.** A GitHub `blob`/`tree` URL to a note in
  another registered vault, in a markdown link or a link field, is now a
  `foreign` link to that vault. Each vault's remote comes from its git
  `origin` (or a new `remote` field on its `APO_VAULTS` entry), and a vault
  rooted below the repo toplevel (`docs/`) matches only under that prefix.
  `graph_neighbors` resolves these links in the target vault's index and, for
  `direction="in"`, fans in links from every other registered index,
  read-only. Other vaults' notes are named `vault:path`. The remote map is part
  of `links_schema_version`, so a registry change re-extracts links without
  re-embedding. On a multi-repo pilot (about 1,600 notes), 407 of 412
  cross-repo links resolve; `graph_neighbors` p95 is about 1 ms. See
  [multi-vault](docs/multi-vault.md#cross-repo-links-github-urls).

- **The 1.0 names work on 0.45** (forward compatibility). 1.0 renames the write
  guard and reply keys with no dual-emit (D11) and removes `backlinks`, the
  `append`/`prepend`/`append_eof` patch ops, the `target` alias and
  `sort="mtime"` (D12), all decided after 0.45 shipped. 0.45 knew none of the
  new names, so a caller could not be written to work on both, and the
  deprecation counter could not see callers that would break: a script that
  passes `expected_mtime` and reads `mtime` fails every write on 1.0 while
  showing zero deprecations on 0.45. Now:
  - Every write tool (`write_note`, `append_note`, `patch_note`, `move_note`,
    `delete_note`, `patch_table`) takes `expected_modified`, and `apo-local`
    takes `--expected-modified`. `expected_mtime` still works but is no longer
    published in the tool schemas, and is counted as `write_guard.expected_mtime`.
    Both with different values is a `bad_request`.
  - Write and `read_note` replies carry the 1.0 key next to the 0.45 one:
    `modified` (float) beside `mtime`, `bytes` beside `size`/`file_bytes`,
    `actual_modified`/`expected_modified` in `stale_write`, `git_tip_modified`.
    Top-level keys only: nested hit and row keys are unchanged.
  - `filter_notes(sort="modified")` sorts by file mtime and is the default;
    `sort="mtime"` still works and is counted (`filter_notes.sort_mtime`). As on
    1.0, a frontmatter field named `modified` can no longer be a sort key.
  - New deprecation codes `mcp.backlinks`, `patch_note.append_ops` and
    `patch_note.target_alias`. `APO_STRICT_DEPRECATIONS=1` refuses all five, as
    1.0 does.
  See UPGRADING.md.

### Fixed

- **`append_note` said a new section went "under" the old one.** Appending
  text that opens its own heading (`## 2026-12-08 …`) after the last section,
  by `chunk_hash` or `heading`, put it in the right place but replied
  `appended 3 line(s) under ## 2026-12-05`. On the long-notes benchmark, agents
  read that as a nested section and appended again, then tried to clean up the
  duplicate (append passed 4 of 6, using up to 355k prompt tokens). The detail
  now says `added section ## 2026-12-08 after ## 2026-12-05 (3 line(s))`, or
  `… at EOF`. With `position=start` it names the split. Text without a heading
  at the anchor's level reads as before.

- **`read_note` size hints came after the body.** On a note over 8 KB, the
  `tip` pointing to `mode=toc` was the last key, after `content`. Hosts cap tool
  output, so an agent reading a 200 KB thread never saw it: on the long-notes
  benchmark, 266 of 272 whole-note reads of threads of 25 KB or more were cut,
  and the hint with them. `tip`, `truncated`, `preview_truncated`,
  `section_bytes` and the byte count (`size` / `file_bytes`) now come before
  `content` in path, `heading=`, `ref=` and `chunk_hash` reads. Same keys and
  values; only the order changed.

- **Search hit previews cut short sections mid-way.** A keyword hit's `content`
  was a 24-token FTS window. For a 352-byte dated log section that window was
  about 150 characters and ended in a bare `…`, so the section's last bullet was
  never shown. On the long-notes benchmark, agents answered "what was decided on
  <date>" from the fragment and made up a decision (2 of 6 passed at 200 KB). A
  section whose cleaned text fits within twice `snippet_chars` now comes back
  whole: up to 480 characters at the default 240. Longer sections are previewed
  as before. A `snippet_chars` below 240 stays a hard cap. Same reply keys.

- **`patch_table` row edits accept a prior `read_note` as proof.** An agent that
  read the note and then sent `update_cell` (or `update_row`, `delete_row`) without
  a hash or `expected_mtime` was refused with `precondition_required` and had to
  retry. On the agent-success benchmark every table edit spent that extra call
  (about 9k prompt tokens). If this server read the note and the note's body hasn't
  changed since, the read now counts as proof the agent saw the current rows. An edit
  made after the read is still refused, with the row's current cells. The proof
  is the same process-local read record that `write_note`/`patch_note` already use
  (5-minute window). On a shared HTTP server, any client's read counts.
  The `patch_table` ops description now says so. Tool descriptions changed:
  quit Cursor/Claude fully (Cmd+Q) after upgrading.

- **`graph_neighbors` by note name found nothing.** Like `backlinks` before
  this release, `graph_neighbors(path="billing-migration")` returned `ok: true`
  with no edges whenever the links had resolved to a note. It now resolves a
  name, title or wiki-link as written (`[[name]]`, `[[name|alias]]`) the same
  way, replies with that note as `path`, and refuses a name two notes share with
  `error: "ambiguous_target"` and `candidates`. Both tools share one lookup.
- **A note's title finds it even when no link uses the title.** `backlinks` and
  `graph_neighbors` fall back to a case-insensitive match on the note's
  frontmatter `title` when no resolved link carries the name.

- **`backlinks` by note name found nothing.** `backlinks(path="billing-migration")`,
  a bare name as the tool description invites, returned `ok: true` with no
  hits whenever the links had resolved to a note: resolved links match only by
  the target's path. Apo now resolves a name, a title, or a wiki-link as written
  (`[[name]]`, `[[name|alias]]`) to the note the links point to, and replies with
  that note as `target`. When the name fits two notes it refuses with
  `error: "ambiguous_target"` and `candidates`. Found by the agent-success
  benchmark: the backlinks task took 4–8 calls and now takes 1.
- **`backlinks` hits carry the linking note's `title`** (from the index; the key is omitted
  when the note has none), so an agent can name the notes without reading each one.
  Reply shape: `backlinks[].title` is new; nothing is renamed or removed.

- **Reindexing one note no longer scans the whole vector index.** sqlite-vec
  runs `MAX(rowid)` and `DELETE … WHERE rowid IN (…)` on a `vec0` table as full
  scans, so every watcher reindex cost grew with the total chunk count. A
  4-chunk note took 2.4 ms to reindex at 100 notes and 48 ms at 10k notes
  (synthetic benchmark, embedding excluded). Apo now allocates chunk ids from
  `chunks` and `chunks_fts` and checks `vec_chunks` with `rowid = ?` point
  probes, still skipping rollback debris. It deletes vector rows one id at a
  time. The same reindex now takes about 2.4 ms at 10k notes. No schema change
  and no reindex needed.

## [0.45.1] — 2026-12-08

Two write fixes found by the agent-success benchmark, for agents that edit
tables or create notes. `write_note` replies gain `frontmatter_keys` and, when
Apo repaired the input, `normalized`; three new refusal codes ask the agent to
retry with properties in `frontmatter=`. Tool descriptions changed: quit
Cursor/Claude fully (Cmd+Q) after upgrading.

### Fixed

- `patch_table` row edits (`update_cell`, …) ignored the note-level
  `expected_mtime` / `expected_content_hash` an agent passes after `read_note`,
  and refused with `precondition_required` until the op carried its own row hash.
  Agents looped on it (local agent benchmark: 3 of 6 runs failed). A fresh
  `expected_mtime`, or a whole-note `content_hash` that still matches, now covers
  every row op in the call. The `precondition_required` and `stale_write`
  refusals return the row's current cells (`row`) and `row_hash`.

- **`write_note` no longer stores misplaced properties as body text.** Seven
  common agent mistakes returned `ok: true` while the intended properties
  landed in the body. A soft OKF contract made it worse: its stamp wrote a
  fresh fence on top, titled from the filename. Now the unambiguous shapes are
  repaired and listed in `normalized`: a ```yaml block, literal `\n`
  escapes, blank lines before `---`, a `{properties: {...}}` wrapper, a YAML
  string in `frontmatter=`, and a `---` fence in `content=` beside
  `frontmatter=` (merged). The unclear shapes are refused with the args to
  retry: `frontmatter_unfenced` (`key: value` lines with no fence; returns
  `suggested_frontmatter` and `suggested_content`), `frontmatter_unclosed`,
  and `frontmatter_conflict`. Labels such as `Date:` at the top of a body are
  left alone. A plain value holding `: ` is quoted under an OKF contract too;
  it raised an exception before. Every markdown write reply carries
  `frontmatter_keys`. The schema no longer calls `frontmatter=` and `content=`
  exclusive: properties go in `frontmatter=`, the body in `content=`.

## [0.45.0] — 2026-12-06

The expand half of the road to 1.0 ([docs/release-1.0.md](docs/release-1.0.md),
[UPGRADING.md](UPGRADING.md)): every name 1.0 keeps is available now, every
behaviour 1.0 removes still works and says so with a `deprecated` code, counted
in `vault(action=stats)`. Rehearse 1.0 with `APO_STRICT_DEPRECATIONS=1`.
MCP schemas changed (two new tools, new params): quit Cursor/Claude fully
(Cmd+Q) after upgrading.

### Added

- **Golden reply shapes** (`engine/tests/test_reply_shapes.py`,
  `tests/fixtures/reply_shapes.json`): the key set and value types of every
  tool reply on a fixture vault. A shape change fails the test until it is
  regenerated with `APO_UPDATE_REPLY_SHAPES=1` and recorded here.
- CI runs the vault CLI tests, and runs on `develop` and `release/**` pushes.
- **Deprecation plumbing for 1.0** (`apo_engine.deprecations`). A call that
  relies on behaviour 1.0 removes gets `deprecated: [code]` in its reply (the
  `warning` text stays), one row in a `deprecations` table of the metrics DB,
  and in `apo-local` one stderr line. `vault(action=stats)` reports
  `deprecations: {total, by_code: {code: {surface: n}}}` for the window.
  `APO_STRICT_DEPRECATIONS=1` turns each into its 1.0 behaviour (refusal, or
  strict patches) to rehearse the upgrade. Codes so far:
  `write_note.blind_overwrite`, `patch_note.partial_default`.
- **`write_note overwrite=true`** (`apo-local write --overwrite`): replace an
  existing note on purpose without `expected_mtime`. No deprecation, and 1.0
  accepts it.
- **`patch_note strict` is three-state.** Omitted means the default
  (best-effort now, strict in 1.0 and under `APO_STRICT_DEPRECATIONS=1`); an
  explicit `strict=false` (`apo-local patch --no-strict`) stays best-effort in
  1.0 and is not flagged. Only partial patches that relied on the default carry
  `patch_note.partial_default`.
- **`replace_text` `count: "all"` and `body_only: true`.** `"all"` replaces
  every occurrence in scope (no read-and-count round trip); `body_only` leaves
  frontmatter alone on an unscoped replace. An unscoped replace that changes
  frontmatter says so in its detail and carries
  `replace_text.frontmatter_default` (1.0 makes body-only the default).
- **The vault CLI no longer needs Go.** Without `apo-remote` on PATH, `apo`
  calls the server's HTTP MCP endpoint itself (stdlib only;
  `APO_MCP_URL`, `APO_MCP_TOKEN`). `apo-engine call|tools` still use
  `apo-remote`.
- **`move_note` and `delete_note` tools** (12 → 14 top-level). `move_note(src,
  dst, overwrite?, expected_mtime?)` moves or renames inside a vault;
  `delete_note(path, expected_mtime?)` is annotated destructive so hosts prompt.
  The `patch_note` `place` op carries `patch_note.place_op` and `apo_admin
  delete_note` carries `apo_admin.delete_note`; both still work until 1.0. Hosts:
  add `move_note` to allow-lists if wanted, never `delete_note`.
- **`apo_admin` capabilities** (7 → 11): `status` (the 1.0 name of
  `memory_status`, which now carries `apo_admin.memory_status`), `lint_fix`
  (confirm always), `vault_clone` (confirm unless `dry_run`), and `import_note`
  (copy from a host file or another vault; refuses an in-vault src, which is
  `move_note`'s job). `vault(action=lint, fix=true)` and `vault(action=clone)`
  carry `vault.lint_fix` / `vault.clone`; 1.0 makes `vault` read-only. The
  unreachable `reindex_deferred` handler is removed.
- **More 1.0 deprecations, counted in `vault stats`.** Deprecated `APO_*`
  environment names warn once per process and are listed under
  `deprecated_env` in `apo_admin status` (`env.deprecated_name`); calls through
  the hidden tool aliases are counted (`mcp.tool_alias`); `history(path=)` with
  browse-only params says they were ignored
  (`history.path_with_browse_params`). The vaults resource is also served as
  `apo://vaults` (`memory://vaults` goes in 1.0).
- **Contract files get their own names: `system/contracts/<id>.yaml`.** They
  are contract instances, not schemas. Every loader reads `<id>.yaml` first,
  then `<id>.schema.yaml`, then the legacy `system/config/` name, and 1.x never
  stops reading the old names. `vault lint` reports `contract.legacy_name`
  (info) and `contract.duplicate` (both names present; the new one wins).
  `apo-engine contracts migrate --vault-path V [--apply]` renames (dry run by
  default; an existing target is reported, not overwritten).
  `vault_contracts.contract_path(root, id)` is the shared resolver for plugins.
- **`UPGRADING.md`**: per-caller changes for 0.45 → 1.0 (write defaults, tool
  moves, host config, contract renames, rollback). `VERSIONING.md` describes the
  git workflow and the `main` / `develop` / `release/*` / `maint/*` branches.

### Changed

- **Vault CLI writes are strict, and `apo replace` is one engine call.** It
  sends `count: "all"` and, unscoped, `body_only: true`, instead of counting
  occurrences itself and rewriting the whole note when frontmatter held the
  text. It reads search hits' `path` or `source`, so it works against 1.0.
- **Leaner published schemas.** `tools/list` collapses nullable optionals
  (`anyOf [T, null] + default null` → `T`); validation still accepts an explicit
  `null`. Closed string params (`read_note` `mode`/`format`/`sibling`,
  `graph_neighbors` `direction`) list their values as `enum` hints (the engine
  still answers an unknown value with `bad_request`). `list_tools` 28,806 →
  24,694 chars (`patch_note` 4,370, `patch_table` 3,613); ceilings lowered.

## [0.44.0] — 2026-12-06

Safety and discoverability pass over 0.40–0.43, ahead of deploying them to
frontier-model clients: a heading found only by its words never drives a
destructive edit, write-time whitespace fixes never change what a note renders,
`vault types` replies stay small, and `vault lint fix` needs confirmation.
MCP schemas changed (new `vault` params, op descriptions): quit Cursor/Claude
fully (Cmd+Q) after upgrading.

### Changed

- **A heading found only by its words never drives a destructive edit.**
  `replace_section`, `replace_text` with a heading scope, every table op, and
  computed-field mirror sections now need the exact heading. A words-only match
  ("Status" for "Status history", "Renewal" for the H1 "Acme renewal thread")
  is refused with `anchor_inexact`, the heading to re-send, and the note's
  headings. Before, it replaced the matched section's body, sub-sections
  included. Adds (`append`, `prepend`, `add_item`) still resolve by words and
  now return `resolved_heading` on the result row; an end `append` into a
  words-matched section that holds sub-sections is refused, since it would land
  after the last one.
- **`vault(action="types")` replies are paged and lean.** Flaws page with
  `limit` (default 50) / `offset`, with `flaws_total` and `next_offset`;
  `counts_by_code` still covers all of them. The draft contract and inferred
  type profiles come only with `full=true` (`apo types` asks for it). On a
  2,800-note vault the reply was about 600 KB.
- **`type.case` is one flaw per lowercase value, for the type field only.** It
  carries the note count and sample paths, is `remediation: human`, and no
  longer suggests a per-note `set_field`: renaming a type changes filters and
  scripts keyed on the value. The legacy `type` field (keys of
  `legacy_type_map`, often lowercase) is not case-flagged.
- **`vault(action="lint", fix=true)` needs `confirm=true`.** Without it the
  reply says how many files the fix would rewrite and changes nothing. The fix
  writes in place with no note locks or index enqueue, and a git-synced vault
  commits and pushes the result, so it should not be one agent call away. The
  `fix` description now lists every auto-fix it applies, not only whitespace.
- The ambiguous-heading error names fixes that exist (`### Notes` level syntax,
  or `chunk_hash`), not an `occurrence` key no op accepts.

- **`add_item` and `insert_after` are described where clients look.** The
  `patch_note` `ops` description, the malformed-op hint, the MCP handshake and
  `docs/patch-note-ops.md` list both; `append_note` is described as the prose
  add, with list or log items routed to `add_item`. Multi-path batch is
  described one way everywhere (one `patch_note` per path; scripts use
  `apo-local patch --items`); the stale `apo patch --items` and MCP `items=`
  mentions are gone. The handshake names move (`place`) and delete
  (`apo_admin delete_note`) instead of the stats KPI clause. README and CLI
  docs no longer describe the retired `apo` dispatcher or "five operations".
- `append_note` returns `resolved_heading` when its heading matched by words.

- **Deprecation warnings ahead of safer defaults.** `write_note` over an
  existing note without `expected_mtime` (or a region hash) returns a
  `warning`; a later release will refuse it. A partial `patch_note` warning now
  names `strict=true`, which will become the default. Nothing is refused yet.
- **`append_note` tips `add_item` when a dated item lands at the wrong end** of
  a dated list (a newest-first log appended at the end, or an oldest-first one
  prepended). Prose and undated text get no tip; nothing is refused.
- **`apo mcp` argument checks.** Booleans sent as strings (`"false"`) are
  parsed, and an argument the tool doesn't take is refused with the valid ones.
  `add_item`'s NO CHANGE reply reads the engine's structured `noop`.

- **What the server returns can be sent back to it.** A heading from a search
  hit or `history` ("Thread › Status") resolves to that section, and a miss
  suggests the leaf, not the H1. After a write, the `expected_mtime` tip names
  the mtime the write just produced (it named the pre-write one, so following
  it gave `stale_write`).
- **Leaner, truer schema and handshake.** Shared parameter descriptions are
  rewritten (the three region-hash params now say which hash goes where), the
  handshake states the two rules 0.44.0 enforces (exact heading for replacing
  ops; thread mtime into `expected_mtime`), and dead `items[]` text is gone.
  `list_tools` drops from 31,895 to 28,485 chars (`patch_note` 5,995 → 5,158);
  the size ceilings are lowered to hold it.
- A hit's breadcrumb prefers the section whose whole parent chain matches, so
  "Thread › Status" picks `## Status` over a deeper `### Status`. An ambiguous
  heading lists the candidates with their lines. `read_note mode=toc` returns
  `mtime`. The section `expected_content_hash` description now says to take it
  from `read_note` (a search hit's hash covers the chunk, not the section).
- Patch failure replies no longer repeat the error as `error_detail`
  (`error`/`message`/`op_index` carry it). `vault lint` adds `flaws_total`,
  the key `vault types` uses. A bad `vault` action names the valid ones. The
  note's-headings list says when it is truncated. `apo_admin` `confirm` text
  matches the code. The CLI reports the release version.

### Fixed

- **A `place` dry run no longer moves the file.** `patch_note(ops=[place],
  dry_run=true)` executed the move; `place` now refuses `dry_run` and region
  hashes (it guards with `expected_mtime` only) instead of ignoring them.
- **Every YAML file under `system/contracts/` is control plane.** Only
  `*.schema.yaml` names were write-protected, so `git-contract.yaml` could be
  written over MCP; any name there is now `protected_control_plane`.
- The blind-overwrite deprecation warning covers `.json` catalogs too.
- **`apo lines` and the frontmatter-safe `apo replace` guard on the read they
  were computed from.** They re-read the note before writing and sent the newer
  mtime, so an edit made in between was overwritten; now it is refused as stale.
- **Write-time whitespace fixes no longer change what a note renders.**
  `format.trailing_ws` keeps two-space hard line breaks and leaves fenced code,
  HTML comments and blocks, and `$$` math as written. `format.block_spacing`
  no longer treats a `#` line inside an HTML comment, HTML block or `$$` math
  as a heading. Both share `note_lint.verbatim_regions`.
- A computed-field mirror section that holds sub-sections is left alone and
  reported as `field.computed_skipped` (`remediation: human`), instead of
  being replaced by one line.
- A table op whose heading isn't found returns its error instead of raising.
- Write guard: two headings naming one section ("history" and "Change
  history") count as one region, and the read snapshot is found under either
  the resolved title or the heading asked for, so word-matched adds no longer
  fail as `stale_write` after an unrelated edit.

## [0.43.0] — 2026-12-06

### Added

- **Type discovery: `vault(action="types")` and `apo types`.** Read-only; it
  recommends and never applies. It reports:
  - **Types forming:** 3 or more untyped notes in one folder, or notes sharing a
    shape (distinctive frontmatter keys, `##` heading skeleton, dated filename)
    that are mostly untyped or carry mixed types. Names are placeholders
    (`Proposed1`) for a person to choose.
  - **Drift:** one type written several ways (`type.spelling`, counted, no winner
    picked); the legacy `type` field disagreeing with `okf_type`
    (`type.legacy_mismatch`); a type that doesn't match its folder's rule
    (`type.off_rule`). For an off-rule note, its shape decides the suggestion:
    `set_field` when it fits its folder's notes, a `place` move when it fits
    another type's folder (with the links the move would break), otherwise a
    question. `field.synonym` flags date or list keys that never appear
    together within a type.
  - **Inferred profiles:** required fields (90% of a type), a `dated_lists`
    direction (3+ dated lists, two-thirds agreeing), and computed fields (one
    template matching 95% of the notes carrying the field, one exception
    tolerated from 6 notes up, exceptions listed). Hand-written fields (title,
    description) and fields that most of the type's notes lack are reported but
    not drafted.
  - **A draft contract:** the live contract plus proposed rules and profiles,
    run through `okf_dry_run` (notes retyped, newly flawed, shadowed rules) with
    rule overlaps. `apo types --contract` prints it; `--json` prints the whole
    report.
- Computed-field templates can use the note's path: `{_path}` (no `.md`),
  `{_stem}`, `{_dir}`, with the filters `|strip:PREFIX` and `|date` (the first
  date in the value). `lora: "{_path|strip:loras/}"` keeps a LoRA note's `lora`
  equal to its path.
- `frontmatter.invalid_yaml` lint, auto-fixed on write: a top-level plain value
  holding `: ` or ` #` is quoted, when that alone makes the frontmatter parse
  and each value reads back exactly as written. `patch_note` applies it before
  its ops, so `set_field` works on such a note. Other YAML errors are flagged
  for a person.

### Fixed

- An optional `[...]` template part holding only a path builtin is dropped when
  the note has no path, like one holding an empty field.

### Changed

- **Breaking: the default embedder is now EmbeddingGemma 2 via `llama-server`.**
  `APO_EMBED_BACKEND` defaults to `llamacpp` (was `ollama`), so `APO_MODEL` defaults to
  `embeddinggemma-2` and `APO_LLAMACPP_URL` to `http://127.0.0.1:8099`. For
  `embeddinggemma*` models, `APO_DOC_PREFIX` and `APO_QUERY_PREFIX` now default to the
  model's own prefixes (`title: none | text: ` / `task: search result | query: `).
  Measured on Grid (7900 XTX, F16, 4 slots): 12 ms per query vs 49 ms for Ollama bge-m3,
  593 vs 1002 ms per 32 chunks; grid search-eval hit@5 100 % / MRR 0.847 vs 95.8 % / 0.854.
  **Upgrade:** a deployment that relied on the old default must either set
  `APO_EMBED_BACKEND=ollama` (keeps bge-m3 and its index) or run a `llama-server`
  with EmbeddingGemma 2 and `index --rebuild` every vault. Mixing them fails loudly
  (dimension mismatch, 1024 vs 768), it doesn't corrupt the index.

### Fixed

- **Query-embedding cache keyed on every input that changes the vector.** The key held
  only the model label and the query, so changing `APO_EMBED_DIM`, `APO_QUERY_PREFIX`
  or the backend without renaming `APO_MODEL` served stale vectors (seen as
  "Expected 512 dimensions but received 768").

## [0.42.0] — 2026-12-06

### Added

- **Placement and computed fields in the engine.** `patch_note` gains
  `add_item` (an item for the list or table under a heading; dated lists
  keep their order, with the OKF contract's `dated_lists` as the default
  direction) and `insert_after` (text after the line matching `after`; after
  a list item it becomes the next item, renumbered). The logic moved from
  the vault CLI into `apo_engine.list_items`, so every client gets one
  implementation; the CLI now calls these ops.
- **OKF `type_profiles` drive writes.** `computed` fields (a template plus an
  optional mirror section) are rebuilt on every write and refused as
  `set_field` targets; `field_types` coerce `set_field` values. The contract
  also carries a top-level `dated_lists` default.
- **Lint rules from a survey of the Grid vault.** Auto-fixed on write:
  `table.double_pipe` (tables whose every row starts with `||`) and
  `link.wikilink_md_suffix` (`[[a/b.md]]` → `[[a/b]]`, outside code and for
  local links only). Flagged: `list.dated_order` (out-of-order items in a
  dated list) and `list.date_format_mixed`.

### Changed

- Headings resolve by their words when no heading matches exactly and one
  heading holds every word asked for; a miss lists the note's headings.
- `append`, `prepend` and `replace_section` drop blank lines between list
  items when the text is all list items, as the CLI already did.
- A section's own list is the one before its first sub-heading: `add_item`
  never adds to a sub-section's list.
- A table is a dated log by its date column (a header naming a date, else
  the first column), for placement and lint; `list.dated_order` needs at
  least 3 items, 80% of them dated. A ports table with an incidental date
  in one cell is no longer flagged.
- `apo mcp`: when `insert` is refused because the section holds a list, the
  error carries the asked-for `position` over to `add_item` (first/last);
  `add_item`'s `position` names the words that call for it (top, bottom,
  pin, first, last).

### Fixed

- `apo mcp` `insert` checked the write scope after reading the note; an
  out-of-scope insert now fails before any engine call.

## [0.41.0] — 2026-12-06

### Added

- **Placement the model can't get wrong.** `add_item` (`apo add`) adds an
  item to the list or table under a heading and decides where it goes.
  Dated lists keep their order: the direction is the majority of adjacent
  dated pairs; items outside the longest ordered run are reported; a list
  too short to tell uses `dated_lists` from the OKF contract (type profile,
  then vault, then oldest first). Same-day items go on the newest side, a
  month-name date in an all-ISO list is written as ISO, numbered lists are
  renumbered, and table rows are column-checked.
- **`insert` by anchor.** `after` takes a copy of the line to follow, not a
  line number. Text placed after a list item becomes the next item. In MCP
  mode, list-like text sent to `insert` is refused with a pointer to
  `add_item`.
- **Line and field edits.** `read` shows fields, numbered lines and each
  dated list's direction. `edit_lines` (`apo lines`) replaces or deletes
  lines by number, guarded against stale numbers in MCP mode. `set_field`
  (`apo field`) sets, adds to or removes a field.
- **Computed fields and field types.** A type profile's `computed` fields
  (a template plus an optional mirror section) are rebuilt when an input
  changes and cannot be set directly; `field_types` coerce numbers, text
  and lists.
- **`list_notes`** (`apo ls`) lists a folder's notes recursively, grouped by
  folder, with chosen fields.
- `apo mcp --lock-field`; MCP tool names also work as CLI commands.

### Changed

- Headings resolve by their words ("Logs" finds "Render log"), and an
  unknown heading lists the note's headings.

## [0.40.2] — 2026-12-05

### Fixed

- **List text stays a tight list.** Small models often send list items
  separated by blank lines (`- a`, blank, `- b`), which makes a loose list.
  When every non-blank line of the text is a list item, `insert` and
  `rewrite_section` in the vault CLI and `apo mcp` drop the blank lines
  between them. Text with paragraphs or continuation lines is left as sent.

## [0.40.1] — 2026-12-05

### Fixed

- **`apo replace` never edits frontmatter.** Without `--heading`, the
  engine's `replace_text` runs over the whole file, so a frontmatter field
  holding the same text (a `title`, or a copy of a line kept in metadata) was
  changed too, while the CLI's body-only diff said `NO CHANGE`. When the text
  also appears in the frontmatter, the CLI now replaces in the body and
  writes the note back with the frontmatter byte-identical, still guarded by
  `expected_mtime`. The MCP `replace_text` tool is unchanged.

## [0.40.0] — 2026-12-05

`apo` becomes a small vault CLI for people and small local models; section
edits and a new lint rule keep Markdown spacing tidy; lint reads Skill and
Upstream records; git sync stops blocking vaults on slow links and staged
deletions. No MCP tool schema changed.

### Added

- **`apo` is now the vault CLI** (`cli/apo.py`, stdlib). Five prose operations
  (search, read with `--outline`, insert, replace, rewrite) and nothing else:
  no whole-note overwrite, move, delete or frontmatter. The vault comes from
  `--vault`, then `$APO_VAULT`, then the registered vault whose root contains
  the current directory. Otherwise it refuses instead of using the server's
  default vault. `apo vault` prints which vault it picked and why. Every write
  passes the pre-read mtime as `expected_mtime` and prints the actual body
  diff, or `NO CHANGE`. `apo mcp --vault V --write-prefix P` serves the same
  five tools over stdio MCP for agent harnesses such as omp.
- **`apo-engine call` / `apo-engine tools`** hand off to the Go client for raw
  MCP access to the running server.
- **`just client-install`** builds the Go client as `apo-remote`;
  **`just link-bins`** refreshes PATH links without a `uv sync`;
  **`just cli-test`** runs the vault CLI's tests.
- **Lint rule `format.block_spacing`** (info, auto-fixed on write like
  `format.trailing_ws`): one blank line before and after each ATX heading,
  runs of blank lines collapsed to one, no blank lines at EOF. `.md` only;
  frontmatter, fenced code, and blank runs inside indented code are left as
  they are, and paragraph/list boundaries are not touched. Never adds, drops
  or reorders a non-blank line (checked over the atlas, grid and family
  vaults: 655 of 1,756 notes get normalized on their next write).
- **Skill and Upstream lint.** `vault(lint)` reads `okf_type` Skill and
  Upstream records and reports `skill.duplicate_install`,
  `skill.duplicate_record`, `skill.retired_installed` /
  `skill.deprecated_installed`, `skill.no_upstream`, and `upstream.overdue` /
  `upstream.never_checked` against each record's cadence. A vault with
  `system/contracts/skill-contract.schema.yaml` (`derive_known_skills`,
  `known_skill_vaults`, `also_known`) gets `link.unknown_skill`'s list from its
  Skill records; without that contract nothing changes.

### Changed

- **`apo call` / `apo tools` are deprecated.** They still work, forwarding to
  `apo-remote` with a notice on stderr; use `apo-engine call|tools`.
- **`just setup` no longer links the Python unified `apo`** (`cli_apo`) onto
  PATH; it stays in the venv. Its jobs are covered by `apo` (prose ops),
  `apo-local` (full note verbs) and `apo-engine` (admin).
- **`just setup` installs the `otlp` extra.** A re-sync no longer removes the
  span exporter from a desk that sets `APO_METRICS_BACKEND=otlp|both`. The
  exporter stays inert unless that backend is selected.
- **`just setup` reinstalls the apo-optima plugin.** The locked sync removes
  packages outside the lockfile, which dropped the Optima watch hook after
  0.39.0. Setup now installs `apo-optima` editable, with `--no-deps`, from
  `APO_OPTIMA_DIR` (default `../optima`). It skips with a message when that
  checkout is missing.

### Fixed

- **Escaped `\|` wikilinks.** In a table, `[[target\|alias]]` kept a
  trailing backslash on the target, so lint reported it broken and the link
  index missed it. All four wikilink parsers now treat `\|` as the alias
  separator, and hygiene rewrites keep it escaped (#58).
- **git sync: staged deletions no longer block a vault.** A path removed with
  `git rm` made `git add` fail with "pathspec did not match", which blocked
  commit and push. Those paths are no longer re-added (#57).
- **git sync: a slow link no longer blocks a vault.** curl's "Operation too
  slow" (error 28, from Apo's own low-speed limit) is now transient: the vault
  goes offline and retries. Vaults already blocked by it convert to offline on
  the next tick (#56).
- **Section edits keep Markdown spacing.** `append`/`prepend` under a heading
  and `replace_section` used to land in the blank lines that pad a section, so
  an append butted against the next heading, a prepend lost the blank line
  under its heading, and a replacement dropped the blank line before the next
  heading. Edits now go inside the body, with one blank line wherever two
  blocks meet and none between consecutive list items or table rows, so an
  appended `- item` or `| row |` joins its list or table. Leading and trailing
  blank lines in the sent text are trimmed. The `apo` CLI no longer pads text
  itself, and `insert` creates a missing note with `write_note`, so new notes
  start clean.

## [0.39.3] — 2026-11-17

Watcher reliability, truthful tool metrics, and fewer rejected agent calls.
No tool schema changed. Restart the watcher and the MCP server to pick it up.

### Fixed

- **A failed embed no longer removes a note from search** (`indexing.py`).
  The batch index path keeps the note's previous chunks, vectors and
  backlinks until a later pass embeds the edited version.
- **A watch cycle that fails no longer loses its batch** (`watch.py`). The
  paths go back into the debouncer and retry after the backoff. A path that
  fails 3 times in a row is left to the reconcile walk, with one warning.
- **`UNIQUE constraint failed: chunks.id` when two writers index at once**
  (`index_db.py`). Chunk ids are allocated under the write lock
  (`BEGIN IMMEDIATE`).
- **A locked or busy index during a note delete no longer orphans
  `vec_chunks`/`chunks_fts` rows.** Only a missing table is ignored.
- **One vault's WAL truncate no longer suppresses the other vaults' for
  60s.** The interval is tracked per index.
- **Tool metrics recorded every app-level MCP failure as a success**
  (`tool_metrics_middleware.py`). `stale_write`, `match_not_found`,
  `not_found` and the rest were stored `ok=1` with a wrong `resp_bytes`,
  because the middleware summarized the FastMCP `ToolResult` wrapper. It now
  unwraps it. Write-flaw metrics, lost the same way, are recorded again.
- **Tool metrics labelled every `ToolError` as `validation_error`.** One with
  no validation shape is now `tool_error`. A metrics failure can no longer
  fail a tool call.
- **Filesystem errors on the write path reached agents as a raw
  `[Errno 13] … /abs/path/.name.<hex>.tmp`.** `write_note`, `append_note`,
  `patch_note`, `patch_table` and place/move return `error: io_error` with
  the OS reason and the vault-relative path.
- **`replace_text` with `find=""` inserted text before the frontmatter**;
  `count=-1` replaced everything and `count=0` returned a misleading
  `match_not_found`. Empty `find` and `count < 1` are rejected (MCP and
  non-MCP callers).
- **`patch_note` rewrote the file and bumped its mtime when nothing
  changed**, which invalidated other writers' `expected_mtime`. A no-op patch
  skips the write and returns `noop: true`. `ops=[]` returns `bad_request`.
- **False `stale_write` when `expected_mtime` was rounded to milliseconds**
  (`write_guard.py`). The cached-read lookup tolerates 2ms. Region hashes
  still reject real edits.
- **Validation hints for a bad key inside `ops[]` pointed at tool-level
  arguments** (`validation_hints.py`). They now name `ops[N] (<op>)`, list
  that op's valid keys and suggest the nearest. Unknown `op` values get the
  same treatment.

### Changed

- **Unambiguous argument near-misses are accepted instead of rejected**
  (`arg_coercion.py`): `k` / `max_results` / `num_results` → `limit` on
  `search_notes` and `filter_notes`; `operations` / `edits` / `updates` →
  `ops` on `patch_note`, with `ops` also accepted as a JSON string or a
  single object; `where` and `vault(request=)` accepted as JSON strings;
  `body` / `text` → `content` on `write_note`; `content` / `body` → `text` on
  `append_note`; `null` for an optional non-nullable parameter is dropped. A
  call that gives both an alias and the real name still fails validation.
  Alias use is counted in `used_alias`.
- **`stale_write` responses carry the current `frontmatter_hash`,
  `body_hash`, `content_hash`** and a `tip` naming the `expected_mtime` to
  retry with.
- **Partial `patch_note` results (`strict=false`) add top-level `warning`,
  `first_error` and `op_index`.** `ok` is unchanged.
- **The unknown-argument hint lists the tool's parameter names** instead of
  pointing at Cursor's `GetMcpTools`.
- **No `wal_checkpoint(PASSIVE)` after every index commit.** SQLite's
  auto-checkpoint and the over-limit checkpoint cover it. Saves an fsync pair
  on every single-file save.
- **The WAL `TRUNCATE` checkpoint waits at most 1s for its lock**, then
  restores the writer's busy timeout.
- **Phrase-stem search hits cap hydrated text at `APO_SEARCH_HYDRATE_CHARS`**,
  like every other hit.
- **Frontmatter parses with libyaml's `CSafeLoader` when PyYAML has it**
  (about 7× faster), with the same invalid-timestamp tolerance.

### Known gaps

- The reconcile-walk index path (`index_vault`) still deletes a note's
  chunks before embedding, so a failed embed there removes the note from
  search until the next pass.
- A note quarantined after repeated embed failures now keeps its previous
  chunks; `docs/` still describes quarantine as "no vectors".

## [0.39.2] — 2026-11-17

Search stays responsive when a vault contains a huge JSON export, and the
watcher no longer truncates the index WAL on every tick.

### Fixed

- **Oversized JSON catalogs no longer become one chunk** (`note_format.py`).
  A JSON note whose serialization exceeds `APO_JSON_CHUNK_MAX_CHARS` (64KB)
  is indexed as its top-level scalars. Nested objects and arrays are stored
  as a length marker. The same projection is what `files.frontmatter` keeps.
  Smaller JSON notes are unchanged. Reindex (`apo-engine index`, or touch the
  file) to drop a multi-megabyte chunk already in `index.db`.
- **Search no longer reads a whole oversized chunk into ranking**
  (`retrieval.py`). Hit text is the first `APO_SEARCH_HYDRATE_CHARS` (64KB).
  FTS still matches the full section.
- **Embed requests are hard-capped at `APO_EMBED_MAX_CHARS`** even when a row
  has no oversize plan, so a JSON body cannot occupy llama-server for the
  length of the file. `0` still means unlimited.
- **Query embeds time out after 8s** (`APO_QUERY_EMBED_TIMEOUT`) and search
  falls back to keyword results. Index embeds keep the 120s client timeout.
- **MCP startup warms llama-server**, not only Ollama. The desk embed backend
  is llama.cpp; the old warm path never touched it.
- **WAL `TRUNCATE` no longer runs on every watcher tick.** Crossing
  `APO_WAL_LIMIT_BYTES` used to truncate on each loop, which takes an
  exclusive lock and stalls in-flight searches. The watcher now runs a
  `PASSIVE` checkpoint whenever the file is over the cap, and truncates at
  most once per `APO_WAL_TRUNCATE_INTERVAL` (60s) and only when no reader is
  holding frames.

## [0.39.1] — 2026-11-17

Faster search/read/write hot paths and fewer agent tool-call errors.

### Changed

- **Persistent HTTP keep-alive & thread-local `qcache` connections**
  (`embeddings.py`). Ollama and llama-server embed requests reuse a persistent
  `httpx.Client` connection pool when `httpx` is installed (falling back to
  `urllib` otherwise), and `<index>.qcache.db` keeps a thread-local SQLite
  connection instead of re-opening and running `PRAGMA journal_mode=WAL` + DDL
  twice per cold query.
- **Lower per-search & per-call overhead** (`retrieval.py`, `ranking.py`,
  `link_index.py`, `index_db.py`, `vault_contracts.py`, `tool_metrics.py`).
  Folder-scoped searches skip the `SELECT COUNT(*) FROM chunks` full scan;
  `links_ready(db)` is cached on the thread-local reader/writer connection
  instead of calling `PRAGMA table_info(backlinks)` on every search/graph call;
  query tokenization, ticket-id matching, phrase-stem lists, and architecture
  vocabulary checks are hoisted once per search; parsed search and telemetry
  contracts are cached by `(family, path, mtime_ns, size)`; tool-metrics
  drains batch per-collection inserts with `executemany`.
- **Single-pass region hashing on reads & writes** (`ops_guard.py`,
  `ops_read.py`). `_record_path_touch` and `_attach_mtime_tip` reuse the
  `frontmatter_hash`, `body_hash`, and `content_hash` already computed for the
  response instead of re-splitting lines and re-hashing the note.
- **Bounded `_lint_sweep_cache`** (`ops_vault.py`) caps in-memory cached lint
  sweeps at 32 LRU entries.

### Fixed

- **Integer-truncated `expected_mtime` false `stale_write`** (`write_guard.py`).
  When a caller passes a whole-second `expected_mtime` matching the cached
  `PathTouch` second, `check_write_precondition` now proceeds to verify the
  blake2b region hashes against disk — unchanged files succeed while real
  same-second edits still reject with `stale_write`.
- **Actionable MCP validation hints for observed telemetry misses**
  (`validation_hints.py`, `patch_ops.py`). Added parameter hints for
  `search_notes(k= / max_results=)`, `read_note(max_bytes= / max_lines= / offset=)`,
  `patch_note(operations= / edits= / updates=)`, and `filter_notes(fields_only= / select=)`;
  added `value_error` and `list_type` rewrites (including `replace_section`
  `conflicting target and heading` → explains `target` is an alias for
  `heading` and points to `replace_text` for heading renames).
- **Watcher contract-dirty event race** (`watch.py`). Guarded the
  `contracts_dirty` flag with a lock so an FS event on `system/contracts/`
  arriving mid-cycle is never cleared before being handled.

## [0.39.0] — 2026-11-14

Optima leaves the engine, tool-use metrics are SQLite, and note writes share
one file lock.

### Added
- **`apo engine okf linkify <path…>` and `apo engine okf indexes [path…]`** — the
  `## OKF links` writer and `index.md` listing regeneration now live in
  `okf_cli.py`. Output is byte-identical to the old scripts. Both refuse a vault
  with no OKF contract and any path outside the vault root (exit 2).
  `indexes --no-recursive` limits the pass to the target roots.
- **CLI-shaped MCP tool aliases**: `read`, `search`, `write`, `append`, `patch`,
  `filter` run the same function as `read_note`, `search_notes`, `write_note`,
  `append_note`, `patch_note`, `filter_notes`. The `_note` names stay canonical.
  Aliases are hidden from `tools/list` (set `APO_MCP_LIST_ALIASES=1` to list
  them) and are not counted in the documented 12 top-level tools.
  `scripts/check_public_facts.py` now also checks the alias count.
- **`apo.watch_hooks` entry point group.** `apo-engine watch` loads every entry
  point in this group and calls it as `factory(binding, verbose)`, which returns
  `(hook_name, callable)` pairs for that vault. With nothing installed the group
  is empty and the watcher runs only its built-in hooks. A hook factory that
  fails to import or raises is logged and skipped.
- **`APO_TIMEZONE`.** Date-only `history` bounds and `{iso_local}` commit
  messages use this IANA zone, or the machine's local zone when unset. They no
  longer assume a fixed zone. `{iso_local}` now ends in the zone abbreviation
  rather than a fixed `ET`.

### Changed

- **Tool-use metrics move from DuckDB to SQLite (WAL).** Events now go to
  `~/.apo/metrics.sqlite` (same `tool_calls` fields, same readers and rollups).
  The `duckdb` dependency is gone from `engine/pyproject.toml` and `engine/uv.lock`,
  so a clean install no longer pulls a ~30 MB wheel for a few thousand rows.
  `EmbeddedDuckDBBackend` is now `EmbeddedSqliteBackend`. A `store.path` ending in
  `.duckdb` is mapped to `.sqlite` with a warning.
- Legacy `tool-metrics-*.jsonl` files are still imported once (and deleted). Rows in an
  existing `~/.apo/metrics.duckdb` are **not** imported; that import never existed, and
  reading it would keep DuckDB a runtime dependency. The old file is left in place.
- **Host projection moved out of `vault_project.py`.** Desk markdown rendering
  (`project`, `render_desk_body`, `render_desk_index`, the `format_*` helpers)
  and the Hermes GBNF grammar compilers (`compile_vault_grammar` and friends)
  now live in `host_projection.py`. `vault_project.py` keeps desk-overlay
  scoping, pointer expansion, contract accessors, the drift signature, and the
  watcher debounce. No behavior change; MCP tool names are unchanged.
- **`APO_*_CONTRACT` applies only when one vault is configured.** With more than
  one vault, each vault uses its own `system/contracts/`. `okf ingest` of a
  read-only bundle with no usage contract keeps the JSON key.
- **Note writes take one file lock.** `write_note`, `append_note`, `patch_note`,
  `move_note`, `place_note`, `send_note`, and `delete_note` hold an `fcntl`
  lock from stat through replace. `delete_note` takes `expected_mtime`. Lock
  files live under the deferred runtime directory, 256 stripes per path.
- **`ops.py` is a re-export.** The functions live in `ops_read`, `ops_search`,
  `ops_mutate`, `ops_place`, `ops_vault`, `ops_admin`, `ops_guard`, and
  `ops_common`. `ops.write_note` and the MCP tool names are unchanged.
- **Ranker and embed modules import each other directly.** `_wire_modules` is
  gone. Scores, RRF, embed concurrency, and the query-embed cache are unchanged.
- **The container installs from `engine/uv.lock`.** `uv sync --locked` builds
  the image, and `APO_MCP_HOST` defaults to `127.0.0.1`.

### Removed

- **`vault-tools/`** and `just vault-tools …`. Its second OKF implementation
  (own frontmatter parser, own type map including the `projects/pci-2026` rules)
  is gone. Use `just okf <validate|fix|export|linkify|indexes>` instead
  (`apo engine okf …` without `just`). `APO_VAULT_TOOLS` is no longer read; vault
  `justfile` binders that call it must call `apo engine okf` instead.
- **`apo_engine.otel_forwarder`, the `otel` extra and `APO_OTEL_EXPORT`.** It mirrored each
  event as a span next to the DuckDB row, which duplicated `otlp_backend`. One exporter
  remains: set `store.backend: otlp | both` (`pip install 'apo-engine[otlp]'`). A vault
  contract's `otel.export` key is still accepted and ignored.
- **Unimplemented contract keys.** The shape checks no longer accept keys no
  engine code reads, so a vault that still sets them now gets a
  `contract.unknown_key` warning.
  - `archival-contract`: top-level `hot_search` and `schedule`; the unread
    `actions.place` and `safety.require_git_clean` / `require_expected_mtime`
    from the template.
  - `telemetry-contract`: top-level `ingest` and `pointers`; `privacy.allow.flags`;
    the unread `store.local_uri` and `agent_access.lean_visible` / `scope` /
    `actions` from the template.
  - `apo_engine.local_web_contract` (loader and checker) is deleted. Nothing
    but the shape check called it. Desk projection still reads the
    `local-web-contract` body, and the schema template stays for `just serve`.
- **Optima is no longer part of Apo.** `optima_contract`, `optima_merge`,
  `domain_projection`, the `optima-merge` subcommand (`apo-engine` and
  `apo engine`), and `watch_health.OPTIMA_MERGE` are gone. The code lives in the
  separate `apo-optima` package (`apo_optima`), which ships its own
  `apo-optima-merge` command. The `optima-contract` shape check no longer runs in
  the engine. To keep the Optima merge tick, install `apo-optima` in the same
  environment as `apo-engine` and restart the watcher.

## [0.38.0] — 2026-11-14

A token admin can issue and revoke scoped clients, and symlinks no longer get
around the `.env` / `.git` / `.apo` guard.

### Added

- **Token-client admin API** (`/admin/clients`, token-auth instances only).
  An *admin* client is a tokens-file entry with an `admin` policy:
  `{"sha256": …, "admin": {"prefix": "ops-", "vaults": ["atlas", "grid"]}}`.
  - It may issue (`POST /admin/clients {name, vaults, default_vault?}`),
    list, rescope (`PUT /admin/clients/{name}`), rotate
    (`POST …/{name}/rotate`) and revoke (`DELETE …/{name}`) clients.
  - It can only touch clients named `<prefix><something>`, only grant vaults
    in its ceiling (and known to the server), and never create or touch an
    admin entry.
  - It manages an existing client only when that client is already scoped
    inside the ceiling. A hand-provisioned client that matches the prefix but
    is unscoped, or scoped wider, is refused with 403 and left out of the
    listing, so rotating it can't hand the admin a wider token.
  - Tokens are generated server-side and returned once, with
    `Cache-Control: no-store`. The file keeps only digests and gains
    `issued_by` and `rotated` fields.
  - Writes take an `fcntl` lock on `<file>.lock` and replace the file
    atomically, keeping every other entry.
  - Admin tokens are refused on `/mcp`, so an admin is never also an
    unscoped MCP client.

### Changed

- **The tokens file hot-reloads.** The verifier re-reads
  `APO_MCP_TOKENS_FILE` when its mtime, size or inode changes, so issuing,
  rescoping or revoking a client (through the API or by hand) needs no
  restart. A changed file that fails to parse is logged, and the previous
  clients stay in force.

### Fixed

- **Symlinks no longer get around the `.env` / `.git` / `.apo` guard.** The
  0.37.0 check looked at the path asked for, so an in-vault `leak.md -> .env`
  or `x.md -> .git/config` was still read in full. Reads, writes and
  `note://` now check the resolved target, and the indexer (full scan, batch
  index and hash migration) skips such links, so their targets never reach
  search. Ordinary in-vault symlinks still work.
- **Deleting the tokens file revokes.** The hot-reloading verifier kept the
  last clients in force when `APO_MCP_TOKENS_FILE` disappeared. It now
  refuses every client until the file returns.
- `test_stem_lower_matches_pathlib` passes on Python 3.14, where a trailing
  `.` became a pathlib suffix. `_stem_lower` keeps the pre-3.14 answer.

## [0.37.0] — 2026-11-14

The watcher no longer indexes its own state, and search returns one hit per chunk.

### Added

- Top-level JSON objects are first-class catalog records. The watcher, direct
  index path, rebuild, search, filter, update, purge, and Git-ref catalog use
  the same object-only rule. Raw JSON writes remain byte-for-byte unchanged
  and never receive frontmatter or OKF stamps. Arrays and scalars remain valid
  stored payloads but report `unsupported_json_top_level` and are not indexed.
- Canonical configuration names: `APO_VAULTS_ROOT` / `--vaults-root`,
  `APO_RUNTIME_COLLECTION`, `APO_WATCH_INTERVAL`,
  `APO_WATCH_RECONCILE_INTERVAL`, and Go client `APO_MCP_URL` /
  `--server-url` plus `APO_MCP_TOKEN` / `--bearer-token`.
- A Go 1.25 CI job runs `go test ./...` in `client/`.
- `docs/glossary.md` defines the current vault and catalog vocabulary.
- **`APO_EMBED_CONCURRENCY`** (default 2) — embed batches in flight at once
  against Ollama / llama-server. Output order and per-batch commits are
  unchanged; SQLite writes stay on the writer thread. `1` restores serial
  embedding; fastembed is always serial.
- Full-vault scans embed and stamp files in groups of about 2,000 chunks
  instead of holding every pending chunk in memory.
- The persistent query-embed cache moved from `index.db` `meta` rows to a
  sidecar `<index>.qcache.db` (float32 blobs, TTL-pruned), so MCP readers no
  longer write `index.db`. Legacy `qemb:*` meta rows are ignored and cleared
  by `clear_query_embed_cache()`.

### Fixed

- The watcher ignores `.apo`, holds one lock, and writes each note's chunks in
  a single transaction. Search keeps one hit when the same chunk was stored
  twice. Opening an index removes duplicate `(path, ord)` rows.
- Section anchors use the chunk start line. Table cells keep a single
  backslash. Rerank text stays paired with its hit.
- `place` reads no host path unless `APO_SEND_ALLOW_ROOTS` is set. A
  vault-scoped token cannot place an absolute path. Symlink replacement is
  refused. `read_note` and `note://` reject `.git`, `.env`, and `.apo`. Git
  ref names are checked, and network git commands use `--end-of-options`.
- The container image binds loopback and copies the package readme.

### Migration

- `APO_COLLECTION_ROOT` / `--collection-root`, `APO_COLLECTION`,
  `WATCH_INTERVAL`, `WATCH_RECONCILE_INTERVAL`, `APO_SERVER_URL` / `--server`,
  and `APO_TOKEN` / `--token` remain deprecated aliases for one migration
  window. Matching canonical and deprecated values are accepted. Conflicts
  fail instead of choosing one silently.
- Active documentation and code comments now use MCP vocabulary. Historical
  transport details remain in this changelog and `docs/local-rpc.md`.
- Unset `APO_SEND_ALLOW_ROOTS` allows no host path. Set it explicitly to
  restore the old `$HOME` default.
- After install, restart the watcher and rebuild each vault index once so
  `.apo` rows and duplicate chunks are dropped.

## [0.36.0] — 2026-11-05

Apo now speaks the 2026-07-28 MCP protocol, can confine a token client to a
set of vaults, and exports its typed link graph.

### Added

- **MCP 2026-07-28** (FastMCP 4). The HTTP server answers `server/discover` /
  stateless 2026-07-28 clients, such as laravel/mcp's default, which got HTTP
  400 before. `initialize` clients (2025-11-25 and older: Claude Code, Cursor,
  Hermes) negotiate exactly as before.
- **Static bearer-token auth** (`APO_MCP_AUTH=token`, `APO_MCP_TOKENS_FILE`)
  for machine clients on a private network. The tokens file holds only
  SHA-256 digests. Revoke a client by deleting its entry and restarting.
- **Vault-scoped tokens.** A tokens-file entry may list `vaults` (plus an
  optional `default_vault`), and the server enforces it:
  - a call naming any other vault (`vault=`, `vaults=[]`, a `vault_id:`
    prefix, the `vault` tool's request, or a `note://` resource) fails with
    `vault_out_of_scope`;
  - calls that name no vault use the client's default vault;
  - `apo_admin` and unrecognised tools are refused and hidden;
  - `memory://vaults` lists only in-scope vaults.

  Unscoped callers are untouched.
- **`vault(action=grammar)`** compiles a GBNF grammar from one vault's own
  contracts. `op=write` covers write envelopes and `op=query` covers
  `filter_notes` clauses. A grammar-constrained local model can then only name
  folders and `okf_type`s the vault declares. It returns a `grammar_hash` for
  caching.

- **OKF contract `link_fields`** ([docs/links.md](docs/links.md)). The vault
  contract declares which frontmatter fields are links (`{key, kind}`; a bare
  key is shorthand). `[]` turns frontmatter links off; omitting it keeps the
  defaults. `path_rules[].link_fields` adds fields for matching notes.
  `vault(contracts|lint)` reports malformed entries. Changing the
  declarations re-extracts links without re-embedding, and the watcher does
  it as soon as the contract file changes.
- **Graph export.** `vault(action=export)` and `apo-local` / `apo
  graph-export` return the typed link graph as networkx node-link JSON
  (directed multigraph keyed by `kind`). Scope it to the whole vault, a
  `folder=`, or a `path=` ego graph out to `depth=` 1–3. Options: `kinds=`
  filter, `include_unresolved=` for dangling/external/foreign nodes, and a
  `max_nodes` cap (500 by default over MCP). `-o` writes the CLI output to a
  file.

- **Typed, resolved links** ([docs/links.md](docs/links.md)). The index now stores
  relative markdown links and frontmatter link fields (`related`, `supersedes`,
  `sources.resource`, `resource`) alongside `[[wikilinks]]`. Each row carries
  `kind`, `status` (`resolved`, `ambiguous`, `dangling`, `external`, `foreign`),
  `target_path`, `alias` and `heading`. One extractor (`links.py`) replaces the
  index's wikilink regex.
- `graph_neighbors` takes `kinds` (MCP) / `--kind` (CLI), and its edges report
  `kind` and `status`.
- `apo-engine index --links-only` re-extracts links for every indexed note
  without re-embedding.

### Changed

- **fastmcp 3.4.6 → 4.1.6** (mcp SDK 1.29 → 2.3). Upgrade: `uv sync` in
  `engine/` and restart MCP servers. Stdio servers spawned by long-lived hosts
  (Hermes gateways, MCP proxies) keep the old code until their host restarts.
  New `vault` actions mean new tool copy, so quit Cursor/Claude fully (Cmd+Q).
- **Link resolution is set-based and re-runs on every index batch, scan and
  purge.** A link written before its target exists now resolves when the target
  is indexed. Deleting a target turns its inbound path links `dangling`. A bare
  `[[stem]]` shared by two notes is `ambiguous` and no longer counts as a
  backlink for both. Backlink counts and neighbor boosts in search ranking match
  on the resolved path, so same-stem notes no longer inflate each other.
- Search backlink counts now include markdown and frontmatter links, not just
  wikilinks.
- Upgrade: the first watcher scan after upgrade backfills links (no re-embed),
  gated by meta `links_schema_version`. The schema change only adds columns.

### Fixed

- **Contract edits reach the watcher's contract hooks.** Every OKF contract
  file (`system/contracts/*.schema.yaml`) matches the default index ignore
  list, so the watcher dropped its file events before they reached the
  "contracts changed" check. The links backfill and the desk reprojection
  for a contract edit then waited for the next reconcile scan
  (`WATCH_RECONCILE_INTERVAL`, 5 minutes by default). The
  event handler now flags `system/contracts/` changes before the ignore filter.

- A read-only connection opened first in a process no longer marks the index
  schema ready for the writer, which made the writer skip its migrations.
- `apo-local graph-neighbors` printed empty edge endpoints (it read `src`/`dst`
  where the result has `from`/`to`).

## [0.35.1] — 2026-10-19

### Fixed

- **Git sync no longer locks up when the remote is unreachable.** A transient
  network failure on push/pull/fetch (DNS, connect refused/timeout, dropped link,
  network timeout) now sets a new `offline` state instead of `blocked`. Local
  commits keep landing; the watcher retries pull ff-only then pushes the backlog
  at 60s × 2^n, capped at `pull_interval_seconds`, and returns to `ok` on success.
  `offline` does not fire `on_block_command`. Conflicts, non-fast-forward and
  auth failures still block.
- A vault left `blocked` by a network error from an earlier engine self-heals to
  `offline` on the next watcher tick. Real-conflict blocks are unchanged.
- Every successful idle pull pushes local commits that are ahead of `@{u}`, so a
  lost push is retried.
- Network git ops never prompt (`GIT_TERMINAL_PROMPT=0`), abort stalled transfers
  (`http.lowSpeedLimit=1000`, `http.lowSpeedTime=20`), and report a timeout as a
  failure instead of raising.
- `git_sync action=status` reports `offline`, `next_retry_at` and `retry_count`.
- **A finished rebase no longer blocks git sync.** `unsafe_git_state` now detects
  a rebase in progress from git's own `rebase-merge/` / `rebase-apply/` state
  dirs instead of `REBASE_HEAD`, which git leaves behind after a conflicted
  rebase completes (`rebase --continue`). A stopped rebase still blocks, and now
  reports `in progress: rebase (…)` rather than `detached HEAD`. MERGE_HEAD,
  CHERRY_PICK_HEAD and REVERT_HEAD checks are unchanged. Vaults already blocked
  by a stale REBASE_HEAD still need one `clear_block`.

## [0.35.0] — 2026-10-07

### Added

- **`llamacpp` embed backend** (`APO_EMBED_BACKEND=llamacpp`): talks to a
  `llama-server --embeddings` process over `/v1/embeddings` (`APO_LLAMACPP_URL`,
  default `http://127.0.0.1:8099`). For GGUF embedders Ollama cannot load yet. It
  shares the Ollama path's batching, NaN/failed-input bisection and per-file drop
  handling.
- **`APO_DOC_PREFIX`**: passage-side prefix, the counterpart of `APO_QUERY_PREFIX`.
  Prepended to indexed text only, never to queries (EmbeddingGemma 2 wants
  `title: none | text: `).
- **`APO_EMBED_DIM`**: Matryoshka truncation to the first N dimensions, re-normalized,
  applied to passages and queries alike. `0` (default) keeps the model's native size.
- `embed()` takes `as_query=` so the two prefixes cannot be mixed up.

Measured with EmbeddingGemma 2 (F16 GGUF) at 512 dimensions on a 24.9k-chunk vault:
search-eval hit@5/MRR matched `bge-m3`, the index was ~27% smaller (184 vs 252 MB) and
built in about half the time.

**Upgrade:** Nothing changes unless you set `APO_EMBED_BACKEND=llamacpp`. Switching
models, dimension or prefixes changes the vectors; run `index --rebuild` for every
vault index afterwards (the index dimension is fixed when it is first written).

## [0.34.1] — 2026-10-07

### Fixed

- **Oversize sections no longer lose content or take their note out of the index.**
  Embedding input past a model's context was either truncated silently (Ollama +
  bge-m3 embedded only the head of a long section) or rejected outright (llama.cpp),
  and one rejected chunk dropped its whole file. Sections over `APO_EMBED_MAX_CHARS`
  (default 6000 chars of cleaned text; `0` disables) are now bounded on the vector
  side only:
  - **Rollups** (sections whose child sections are indexed separately) embed their
    heading, the intro before the first child, and an outline of the child headings.
  - **Leaves** are split into line-aware windows (paragraph and table boundaries, never
    inside a fence; `APO_EMBED_WINDOW_OVERLAP`, default 400). Window 0 is the
    section's own vector; the rest are new `section_part` rows linked by
    `parent_chunk_hash`. Search maps a window hit back to its section, so callers
    never see a `section_part`.
  - `chunks.text` and the FTS row keep the full section, so keyword search covers all
    of it. `section_part` rows have an empty FTS entry (no double-counted hits), and
    the `ensure_fts` backfill skips them too.
- A chunk the backend rejects now gets one retry on its leading half before the file
  is dropped; the warning names the path and chunk ord, never content. A dead backend
  still leaves the file unstamped for the next pass.

**Upgrade:** Existing indexes pick this up per file on its next re-index. Run
`index --rebuild` once to apply it vault-wide. Logging: oversize sections log at
`apo.index` INFO; degraded embeds log at WARNING.

## [0.34.0] — 2026-09-30

### Added

- Optima merge reads **domain projections** (`optima.domain-projection/v1`): an
  optima-contract source with `role: domain_projection` and `domain: atlas|work`
  (optional `stale_after_minutes`, default 120). New `domain_projection` module
  validates strictly (exact keys, sorted blocks inside coverage, offset-bearing
  timestamps, `verified_at` not in the future) and resolves the block active now
  by the exchange spec's kind precedence.
- `current.yaml` gains `domain_projections` (per domain: `state` ok|missing|error,
  `verified_at`, `coverage_end`, `stale`, `position`, `active`, `next`) only when
  the contract declares projection sources. The summary holds no ages, so idle
  ticks still skip the rewrite.
- Projections **supplement** theme-bearing sources: a projection fills `life`/`work`
  only when that source is absent (`family_duty` maps to `personal`). A gap inside
  coverage never becomes `free`; a missing, unreadable, or invalid projection is
  reported as missing/error and never used. `if_missing: error` fails the merge.

**Upgrade:** Deploy and restart the watcher **before** adding `domain_projection`
sources to a vault's optima-contract. Older engines treat an unknown role as a
work/life schedule and would merge the projection file as one.

## [0.33.1] — 2026-09-29

### Fixed

- `apo_admin` now infers `action="invoke"` when a caller omits `action` but
  supplies a capability `name` plus `parameters` and/or `confirm=true`.
  Previously these calls silently returned the capability list. Explicit
  actions and no-argument listing retain their behavior; destructive
  capabilities still require confirmation. Added resolver and MCP dispatch
  regression coverage.

**Upgrade:** Restart MCP hosts so they reload the nullable `action` default.

## [0.33.0] — 2026-09-28

A usage-telemetry review of the `scratchpad` MCP tool (JSON/YAML staging
buffer: create → patch → commit) found zero production calls in the 33 days
since its current design shipped (0.22.0), a target workload (~2% of writes)
already served by `patch_note(set_field)` on `.yaml`, and the weakest write
path in the engine: no CAS guard on commit, no suffix check (JSON could land
on a `.md` path), and buffers that leaked under `~/.apo/scratchpads/` with no
TTL sweep. Retired it; folded its one unique capability into the regular
write path.

### Removed

- **`scratchpad` MCP tool** and everything only it used: `scratchpad.py`,
  `scratchpad_store.py`, `scratchpad_format.py`, `scratchpad_validate.py`,
  the `ScratchpadAction` request union, `patch_ops.ScratchpadOp`,
  `ops.scratchpad_op`, the ACTIVE/STAGED/PROMOTED session states,
  `docs/scratchpad.md`, and the `jsonschema` direct dependency (commit-time
  `schema_path` / `schema_type` validation had no other reader; `jsonschema`
  still arrives transitively via `mcp`). Top-level tool count is now **12**.
  `okf-contract` `type_profiles` stays a recognised key but nothing in the
  engine reads it any more. On-disk `~/.apo/scratchpads/` is not touched by
  the engine; remove it by hand.
- `write_note(catalog_format=)` — the flag only scratchpad's commit could set.

### Added

- **`.json` catalogs via `write_note` / `patch_note`.** The mutator suffix
  gate (`MUTATOR_SUFFIXES`) now accepts `.json` alongside `.md` / `.yaml` /
  `.yml` / `.mmd`. `write_note` on a `.json` path takes the raw-catalog branch
  scratchpad's commit used to reach — whole-file CAS (`expected_mtime` /
  region hashes), no OKF stamp or frontmatter wrapper — inferred from the
  suffix, and refuses content that does not parse as JSON
  (`validation_failed`). `patch_note(set_field | delete_field)` on a `.json`
  path routes through the new `json_patch` module (same dotted-path /
  `[id=…]` selector semantics as `yaml_patch`, sharing its op loop; values
  stay native JSON, no YAML scalar coercion) behind the same `expected_mtime`
  guard every other suffix already had — JSON patching finally gets the
  staleness check scratchpad never offered. Markdown / table ops on `.json`
  return `unsupported_format`; `append_note` refuses `.json` like it refuses
  `.yaml`. `.json` stays outside `NOTE_SUFFIXES` on purpose: the indexer,
  watcher, lint walk and OKF stamp keep ignoring it, and `.json` writes do
  not enqueue an index update (a full reindex would never produce those rows).

## [0.32.0] — 2026-09-28

A review of contract-projection effectiveness — does the desk policy an AI
host actually reads reflect what the contracts say — found seven gaps between
`system/contracts/` and the placed `apo-desk` rule/skill. Fixed all of them.

### Fixed

- **`no_direct_fs_mutate` had no rendered surface anywhere.** Three live
  vaults declare it in `write_habits` and `~/.apo/desk.yaml` sets
  `habits.no_direct_fs_mutate: true`, but `_WRITE_HABIT_LINES` had no entry
  and `render_desk_body` never read the desk key — so a host reading only the
  projected policy could not learn that vault files must be mutated through
  Apo, not the host filesystem. Both paths now render one shared line (the
  desk switch dedupes the contract id, like `prefer_append_patch`). Also
  backfilled `fidelity_before_conclude` (Work) and `known_path_current_first`
  (Optima), which rendered as the generic "see usage-contract" stub.
- **Unscoped projection dropped every non-default vault's `write_habits`.**
  `vault(project)` with no `vaults=` rendered § Apo throughput from the
  default vault only. It now unions habits across every projected vault
  (default first); an id only some vaults declare carries a ``— vaults:``
  tag so a host still knows which vault a vault-specific habit belongs to.
- **First watcher poll after startup never said "render me".** With no
  `desk.yaml` on disk, `maybe_reproject` seeded its contracts signature
  silently and stayed quiet until a contract actually changed. The first
  scan now always reports a change and seeds.
- **`usage-contract` had no shape checker.** A bare relative pointer, a
  string `token_budget`, a `write_habits` entry with no id, or a missing
  `vault_id` were the only contract drift the engine did not surface. New
  `usage_contract.check_contract` covers the fields discovery and projection
  read (version scalar, `vault_id`, `pointers` / `contribution.pointers` /
  `integrations.pointers` shape, `token_budget`, `write_habits`); unknown
  keys stay harness-owned and are not flagged. Clean on all live vaults.
- **Placement scripts rendered against the repo's dotenv dev profile.**
  `just desk-project-cursor` / `desk-project-claude` inherited
  `APO_COLLECTION_ROOT` / `APO_DEFAULT_VAULT` from `.env` (7 vaults, default
  `atlas`) instead of the registry the MCP host serves (4 vaults, default
  `work`), so the placed rule listed vaults that return `bad_vault`. New
  `scripts/desk-project-json.sh` takes `--registry <vaults.json>` /
  `APO_DESK_REGISTRY`, scrubs inherited discovery vars, and runs the engine
  with `APO_VAULTS=` pointed at that file; an inherited registry is still
  honoured but named on stderr, and no registry at all is an error.
- Dropped four `write_habits` ids from the usage-contract template
  (`filter_diagram_catalog`, `search_chunk_kind_aware`,
  `diagram_validate_before_commit`, `promote_plan_on_execute`) — no live
  contract, config note, doc, or engine line ever referenced them.

### Added

- **Provenance line in both render modes.** `# Apo desk …` is now followed
  by `Generated <iso-8601> · sources <12-hex>`, where `sources` hashes the
  same inputs `maybe_reproject` watches (desk.yaml mtime + contracts
  signature). `vault(project)` / `apo-engine desk-project` echo
  `generated_at` and `sources` in the JSON, and the placement scripts print
  the hash, so a placed `apo-desk.mdc` / `SKILL.md` can be diffed against a
  fresh render by inspection. Hand-built merge IR without `provenance` renders
  no line (pure renderers stay byte-deterministic).

## [0.31.0] — 2026-09-27

A follow-up review of Apo's intermediate search representation — not "is the
index too big" but "is the chunking/ranking strategy actually good" — found
five real problems downstream of the 0.30.0 rebuild. Fixed all of them, plus
the breadcrumb duplication and eval-harness gap the review also flagged.

### Fixed

- **Mermaid parser dropped most hand-authored diagrams** — a dead regex, a
  subgraph pattern that required quoted labels, no support for dotted/thick/
  chained edges, and a greedy sequence-diagram arrow regex that turned
  `API-->>MCP` into a phantom node `API-`. Measured on 10 real Work-vault
  fences: node coverage 34→64 ids, label-less nodes 6→3 (the remainder are
  legitimate subgraph-as-node references, not bugs). Two fences that
  previously failed to parse at all now fully parse. Non-flow diagram types
  (`xychart-beta`, `gitGraph`, `pie`, and 16 others) now short-circuit to
  file-level indexing instead of falling through to flowchart regexes and
  producing garbage nodes from unrelated syntax (e.g. a bar chart's data
  series numbers).
- **Mermaid node/edge chunks carried no relational context.** Edge chunks
  embedded raw node ids (`P0 --> P3`) instead of labels; node chunks carried
  no information about what they connect to or from, despite a diagram
  node's meaning being inherently relational. Both now resolve ids to labels
  and node chunks append 1-hop in/out context (`· from: Core API · to:
  Stripe — card, Authorize.net — ACH`); `read_note(format="node")` returns
  the same in/out lists so the read and embed paths agree.
  `include_edge_chunks` now defaults to `false` (edges are largely redundant
  once nodes carry relational context) — an explicit `true`/`false` in a
  contract still wins, so no already-configured vault's behavior changes.
- **Folder-scoped search injection picked the wrong representative chunk.**
  `table_row`/`table_header`/`mermaid_*` chunks are all stored with
  `heading_level=0`, so `ORDER BY heading_level ASC` systematically preferred
  a generic table/mermaid chunk over a note's actual prose content — measured
  on a live query, a `Metadata — Columns: Field, Value` table header
  outscored the note's real diagram content 2.24–2.90 to 1.30. Now prefers
  section chunks, falling back to table/mermaid only when a note has none.
- **`table_header` chunks were redundant noise** — 14% of all top-10 hits
  across 30 real queries were generic `Columns: Field, Value`-style chunks
  carrying zero note-specific information (the section chunk's
  `[table: N rows — cols]` marker already covers this). Demoted (not
  removed — `_build_toc`/note-outline reads still need the rows).
- **No result-set diversification** — every ranking boost applies per-path
  identically to every chunk of that path, so a table with many matching
  rows could crowd out everything else: 11 of 30 real queries had 4+ results
  from one source. Added a soft per-path cap (`APO_RESULT_DIVERSITY_CAP`,
  default 2) in the fusion step, backfilling remaining slots from the rest
  of the pool if the capped selection doesn't fill `k`. A synthetic
  crowded-table query went from 2 distinct paths in the top-5 to 4.
- Table/mermaid chunk breadcrumbs duplicated the note title when a note's H1
  repeats its frontmatter/filename title (36% of work-vault table rows did
  this) — `"Title > Title > Section"` instead of `"Title > Section"`, pure
  wasted prefix averaging 21% of chunk text.
- **The eval harness had no way to detect its own fixtures going stale** — a
  compliance-vault doc migration silently broke 18 of 19 `expect` paths in a
  mermaid eval a month ago (86%→0% hit@3), and nothing noticed because
  nothing runs the evals routinely and a stale `expect` scored identically
  to a real miss. Added a staleness gate (distinct `STALE` vs `MISS`,
  non-zero exit), result-composition metrics (`distinct_paths@k`,
  `max_same_path@k`, `chunk_kind` breakdown — the numbers that `hit@k`/`MRR`
  hide), and `just check-evals` to run every discovered fixture against a
  checked-in baseline. Re-labeled the repo-tracked mermaid fixtures against
  their real post-migration paths.

## [0.30.0] — 2026-09-27

A performance/simplicity/maintainability review turned up a live search-quality
problem (89.8% of the `work` vault's chunks were auto-generated Gmail tables)
and a pile of accreted config/code debt; this release fixes the former and
works through the latter, plus a contract-mechanism tightening pass covering
the same class of drift 0.29.0 chased across tool surfaces.

### Fixed

- **`index-work.db` was 90% auto-generated Gmail ingest tables** (468,766 of
  522,261 chunks) sitting in a `vec0` table that was 69% dead space (sqlite-vec
  never reclaims deleted slots), plus ~7GB of unvacuumed freed pages from the
  0.28.1 backlinks fix. Real hybrid-search latency on `work`: 50.4s cold /
  1.7s warm. Excluded the ingest folder and a buggy calendar-sync script's
  derivative output (`areas/schedule/days/*`, rewritten ~once/minute around
  the clock despite its own "skip if unchanged" logic never actually
  triggering) via `.indexignore`, rebuilt, and vacuumed:
  **16.8GB → 240MB, same query now 0.44s.**
- `index_health()`'s `vec_chunks`/`chunks_fts` orphan checks went through the
  virtual tables themselves — for `vec0` that means materializing every
  embedding blob just to check rowid membership (seconds on a large index).
  Both have their own shadow tables built for exactly this
  (`vec_chunks_rowids.rowid`, `chunks_fts_docsize.id`); `apo-engine doctor`
  drops from 25s to sub-second.
- Watcher logs were 988MB/174MB of un-timestamped, unrotated `print()` output
  — a burst of already-fixed cycle errors was impossible to date, and a
  steady-state re-embed (the schedule-sync bug above) was invisible in them.
  `watch.py` (and `git_sync`/`optima_merge`/`vault_project`'s own `print()`
  calls, which would have kept the old growth going even with the watcher's
  own logging fixed) now log through Python's `logging` with ISO timestamps
  and a `RotatingFileHandler` (50MB × 3). `core.py`'s existing
  `apo.index` logger inherits the same handler for free via the logging
  hierarchy.
- `git_sync._run_git`'s 120s timeout applied even to `push`/`pull`/`fetch` —
  the only realistic hang is a dead network on those specifically; tightened
  to 30s for network calls, left at 120s for local git operations.
- **`table-contract` was half-enforced.** `patch_table` row ops keyed by the
  contract `key_column`, but `replace_table(merge=upsert)` keyed by the first
  cell — on a table whose key column is not first (the template's own `SKU`
  example) an upsert appended a duplicate instead of replacing the row. Upsert
  now keys by `key_column`. The template's per-rule `merge`,
  `allow_new_columns` and `header_synonyms` were documented since 0.6.1 and
  never read; they are now defaults for `replace_table` (op fields still win;
  `ReplaceTableOp.merge` / `allow_new_columns` default to unset so a contract
  default can apply). `allow_new_columns: true` accepted a new header and then
  dropped its values because the table schema never grew — the column is now
  added. The mapping form `tables: {horizon.md: {key_column: start}}` (the
  shape the Optima vault ships) was silently ignored; both list and mapping
  forms are honored.
- **`vault(lint)` skipped OKF entirely.** Only `apo-engine okf validate`
  checked corpus conformance; MCP agents had no equivalent. Lint now runs the
  producer profile per note (`okf.missing_field`, plus `okf.missing_frontmatter`
  / `okf.reserved_frontmatter` for the structural clauses) with the same
  `suggested_op` shape as post-write flaws; the flagged-path set matches the
  CLI. `read_note(lint=true)` inherits it. `note_lint.lint_note(include_okf=)`
  opts out.
- **Lint sweep cache ignored most contract edits.** The 120 s `vault(lint)`
  cache fingerprinted only the read and archival contracts; editing the OKF or
  usage contract served stale findings. It now fingerprints every contract file.

### Added

- **Contract shape checks** (`vault_contracts.check_contract`): each
  engine-interpreted contract (`okf`, `search`, `table`, `git`, `mermaid`,
  `archival`, `telemetry`, `optima` `refresh`) declares the keys its loader
  reads and its enums. Unknown top-level keys, values outside an enum
  (`enforcement: strict`, `store.backend: sqlite`, `mode: maybe`) and wrong
  container shapes surface as `warnings[]` on `vault(contracts|describe|merge)`
  entries and as `contract.unknown_key` / `contract.invalid_value` /
  `contract.invalid_shape` flaws on unscoped `vault(lint)`; unparseable YAML is
  `contract.unreadable` (`error`). Advisory only — nothing blocks. Contracts the
  engine does not interpret (`usage`, `read`, `local-web`) are not checked.
  Against the live desk this flags exactly the Work vault's `provenance_optional`
  / `okf_02_soft_on` (0.2 provenance keys no loader reads).
- **Shared contract YAML cache** (`vault_contracts.load_yaml_cached`, keyed on
  path + mtime_ns + size): the eight per-contract loaders shared one copy-pasted
  parse-and-check body; `git` and `optima` had grown private caches for the
  watcher tick while the `table` loader re-parsed YAML per indexed file. One
  loader, one cache, one `clear_yaml_cache()`.
- **Watcher hook health**: `last_tick_at`/`last_tick_seconds`/`ok`/`error` per
  hook (git-sync, Optima-merge, desk-reprojection), surfaced through
  `apo-engine doctor` and MCP `index_health`/`memory_status` — a hang in any
  of the three (only exceptions were ever guarded against, not stalls) is now
  visible instead of silently stopping indexing. Does not add the
  thread-per-hook scheduler `docs/watcher-scheduler-separation.md` floated —
  reviewed and rejected as more machinery than a solo maintainer's watcher
  needs; the doc now carries a status note.
- `ranking.py`: the ~600 lines of hybrid-search boost heuristics
  (`_phrase_stem_boost`, `_backlink_search_boost`, `_neighbor_rank_boost`, etc.)
  moved out of `core.py` — a straight relocation, same logic and signatures,
  so `search()` reads as retrieval + storage, not retrieval + storage + eight
  boost multipliers.
- `search-contract.schema.yaml` gains `boost_vocab`: the architecture/system
  vocabulary that biases ranking toward infra-flavored results used to be a
  hardcoded regex in engine source — literal employer system names
  shipping in a general-purpose
  local tool, applied identically to every vault including personal ones with
  no relation to that vocabulary. Now empty by default (no boost, not a
  crash) and set per-vault; the `work` vault's contract now carries the exact
  terms that used to be hardcoded, so its ranking is unchanged.

### Changed

- `apo-engine search`/`stats` route through `ops.search`/`ops.stats` (were
  calling `core.*` directly) — CLI and MCP tools now return the same
  `{ok, results[], has_more, ...}` shape. `apo-engine` subcommands honor
  `$APO_VAULT` like `apo-local` already did. `apo-engine search` itself is
  removed (below) now that both fronted the same function.
- `apo-engine index`/`apo_admin`'s `reindex` are watcher-aware: `mode=rebuild`
  signals a live watcher (never a second concurrent `index.db` writer) or
  runs inline when none is running, and `wait=true` can block on completion.
  `apo_admin(reindex, mode=rebuild)` now requires `confirm=true`
  unconditionally, not just when `force=true` — a rebuild can run inline
  (a direct write from the MCP server process) when no watcher is live.
- Vault discovery: `--vault-path` is the preferred spelling for an explicit
  filesystem root in `apo-mcp`'s discovery argv (`--vault` kept as a
  back-compat alias) — it collided in name, not meaning, with
  `apo-engine`/`apo-local`'s own `--vault NAME` (a registered `vault_id`).
  `config.env`/`config.env.example` collapse into `.env`/`.env.example`
  (the two had already drifted — live `.env` carried three OTLP vars
  `config.env` lacked).

### Removed

- **`apo-engine serve` / `rpc.py`** (the JSON-HTTP RPC server, deprecated in
  0.28.3) is deleted outright rather than left deprecated-but-shipping — it
  had zero known consumers, and every future `ops.py` change had to be
  checked against its hand-rolled JSON encoding regardless. Coverage that
  was genuinely testing `ops.py` behavior moved to direct (non-HTTP) tests;
  `apo-engine serve`, `just rpc`, and `APO_RPC_*` config are gone. See
  `docs/local-rpc.md` for a pointer to the last commit before removal.
- Dead vault-discovery config: `APO_VAULT_PATH_LIST` (never set anywhere),
  `config.VAULTS_CONFIG` (defined, never read), and a hardcoded
  atlas/meta/jeremy/notes_global vault alias table (confirmed dead — all
  real vaults resolve via collection-id or the plain legacy fallback).
  `APO_VAULTS` (the JSON registration shim) is *not* removed — it's the only
  way `apo-engine okf ingest` registers a read-only vault, a real feature
  the original plan for this cleanup didn't account for.

### Docs

- `docs/contracts/README.md`: contract checks, and the glob-semantics split
  (`okf` / `archival` use full-path match where `*` stops at `/`; `search` /
  `table` / `mermaid` use `fnmatch` where it does not).
- `telemetry-contract` template no longer claims `deny` is stripped at ingest;
  the recorder is allow-list by construction and never captured those fields.

## [0.29.0] — 2026-09-27

An aggressive CLI/MCP-surface review turned up real gaps and drift between
`apo-engine`, `apo-local`, `apo-mcp`, the RPC server, and the Go client — this
release is the resulting cleanup batch.

### Added

- **`apo` unified console script** (`apo_engine.cli_apo:main`) — additive,
  dispatches by leading token: bare note verbs (`read`/`search`/`write`/
  `append`/`patch`/`patch-table`/`graph-neighbors`/`filter`/`backlinks`/
  `history`) go to the same backend as `apo-local`; `apo engine <cmd>` goes
  to the same backend as `apo-engine` (`index`/`search`/`search-eval`/
  `stats`/`watch`/`desk-project`/`okf`/`serve`/`optima-merge`); `apo mcp`
  runs the same MCP server as `apo-mcp`. Resolves the long-standing
  `search` name collision between the two backends by namespacing
  `apo-engine`'s version under `engine`. `apo-engine`/`apo-local`/`apo-mcp`
  are unchanged and keep working as their own console scripts — nothing
  that pins those exact names (launchd plists, shell aliases, MCP host
  config) needs to change.
- **`index_health` capability** (new `apo_admin` MCP capability, plus
  `apo-engine doctor [--vault NAME] [--json]`) — per-vault index size (db
  bytes, WAL bytes), row counts across `files`/`chunks`/`vec_chunks`/
  `chunks_fts`/`backlinks`, `backlinks_per_file_max`, orphan detection for
  `vec_chunks`/`chunks_fts` (the exact class of bug fixed in 0.28.3), embed
  quarantine count, and computed `flags[]`. Both recent production bugs
  (0.28.1's backlinks growth, 0.28.3's vec_chunks orphans) were found by
  hand-reading the SQLite files — there was previously no way to catch
  either through Apo itself.
- **`apo-engine index --vacuum`** — `VACUUM`s the bound vault's index db.
  Refuses if a watcher is live (no pause/resume coordination exists yet;
  stop the watcher first) rather than risk a lock conflict.
- **Watcher-aware `index`/`reindex`.** `ops.reindex(vault, mode, force, wait,
  timeout)` is now shared by `apo-engine index` and the MCP `apo_admin`
  `reindex` capability, so both mean the same thing: `mode=flush` wakes the
  watcher's deferred queue; `mode=rebuild` signals a live watcher (never a
  second concurrent `index.db` writer) or runs inline when no watcher is
  running (no writer-race risk), and `wait=true` can block up to `timeout`
  seconds for a signaled rebuild to finish. `apo-engine index` defaults to
  this watcher-aware path; `--inline` keeps the old direct-write behavior
  and is refused when a watcher is detected live unless `--force-inline`.
  **`apo_admin(reindex, mode=rebuild)` now requires `confirm=true`**
  regardless of `force` — a rebuild can run inline (a direct write) from the
  MCP server process itself when no watcher is live, so it's gated the same
  as any other destructive admin capability.
- `--version` on both `apo-engine` and `apo-local`.
- `--no-hybrid` on `apo-local search` (matches the `hybrid=` kwarg `ops.search`
  already accepted).
- `--no-diff` on `apo-local`'s mutating commands (`write`/`append`/`patch`/
  `patch-table`) — skips the extra before/after reads that exist purely to
  print a diff, for tight scripted loops that don't need it.
- `--items @file.json` on `apo-local patch` for batch patching from a file.
- `okf_dry_run` wired into the MCP `vault` action schema — it existed in
  `ops.vault_op` but was reachable from nowhere.
- `docs/watcher-scheduler-separation.md` — a design note (not implemented)
  proposing how to separate git-sync/Optima-merge from the watcher's
  sole-index-writer loop, since a hang in either currently stalls indexing
  with no timeout guard.

### Changed

- `apo-engine search`/`stats` now route through `ops.search`/`ops.stats`
  (previously called `core.*` directly) — both CLIs and the MCP tools now
  return the same `{ok, results[], has_more, ...}` envelope shape.
  `apo-engine` subcommands now honor `$APO_VAULT` like `apo-local` already
  did.
- `apply_discovery_argv`'s `--vault-path` is now the preferred spelling for
  an explicit filesystem root (bare `--vault` kept as a back-compat alias) —
  it collided in name, not meaning, with `apo-engine`/`apo-local`'s own
  `--vault NAME` (a registered `vault_id`).
- **Go network client (`client/`) renamed `apo` → `apo-remote`.** Frees the
  `apo` name for the new unified console script above. This binary had
  reserved `apo` since 0.27.0 but has essentially no adoption yet, so it
  gives the name up. Update any build scripts installing it to
  `-o /usr/local/bin/apo-remote` and any invocations from `apo ...` to
  `apo-remote ...` — see `client/README.md`.
- `apo-local`'s `patch`/`filter` JSON input now runs through the same
  pydantic validation MCP gets before hitting `ops.py`, instead of a raw
  `json.loads()` straight through. CLI tool calls are now recorded in
  `tool_metrics` (`surface="cli"`) alongside MCP calls.

### Fixed

- `apo_admin` was annotated `readOnlyHint: True` as a whole tool, but it
  covers `delete_note` and `reindex(force=true)` alongside genuinely
  read-only actions — a host that trusts that hint for auto-approval could
  have skipped confirmation on a delete. Annotated `_MUTATE` instead.
- `Dockerfile`'s entrypoint referenced `engine/mcp/server.py`, which moved
  in 0.28.2 — the image wouldn't build. Uses the installed `apo-mcp`
  console script directly now.

### Deprecated

- **`apo-engine serve` / `engine/src/apo_engine/rpc.py`** (the JSON-HTTP RPC
  server) — a third, hand-rolled wire protocol duplicating what the
  `apo-mcp` HTTP transport (:8878) and `apo-local` already provide. Its only
  known consumer had never once succeeded in production (12,030 failed
  requests, 0 successes — no launchd job ever ran `apo-engine serve`) and
  has been switched to call `apo-local write` directly instead. Not removed
  — still fully functional, now emits a deprecation warning on start. See
  `docs/local-rpc.md`.

## [0.28.3] — 2026-09-26

### Fixed

- `_insert_pending_chunks` computed each batch's starting row id from
  `MAX(id) FROM chunks` alone. `vec0` (sqlite-vec) doesn't always honor
  rollback on a failed batch insert: when a batch's `vec_chunks` insert
  throws partway through, `chunks` correctly rolls back but `vec_chunks`
  can keep the rows it already wrote. Since `chunks.id` never advances
  past that point, every retry recomputed the same starting id and
  walked straight back into the orphaned `vec_chunks` rows, throwing
  `UNIQUE constraint failed on vec_chunks primary key` every cycle,
  forever — discovered live as a watcher crash-loop re-embedding the
  same ~56k-chunk backlog every ~2s. Starting id is now the max across
  `chunks.id`, `vec_chunks.rowid`, and `chunks_fts.rowid`, so orphaned
  debris gets skipped instead of re-collided with.

## [0.28.2] — 2026-09-25

`apo-mcp` config wiring was an absolute project-local venv path
(`engine/.venv/bin/python engine/mcp/server.py`) with a hand-set
`PYTHONPATH` — brittle across checkouts and inconsistent with how every
other CLI on the desk (`graphify`, `rtk`) lands on `PATH`.

### Added

- `apo-mcp = "apo_engine.mcp.server:main"` console script, installed via
  `uv tool install --editable "engine[mcp]"` (now part of `just setup`)
  alongside `apo-engine`/`apo-local`.

### Changed

- `engine/mcp/server.py` moved into the package proper at
  `engine/src/apo_engine/mcp/server.py` so it's importable by the new
  console script; its `__main__` block became a callable `main()`.
  Discovery-argv parsing (`--vault`/`--default`/`--collection-root`) is now
  applied unconditionally at import time rather than gated on
  `__name__ == "__main__"`, since the console script imports rather than
  execs this module.
- `watch.sh`/`launchd-watch.sh`/`config.env.example` default
  `APO_ENGINE_BIN` to `$HOME/.local/bin/apo-engine` (the `uv tool install`
  shim) instead of the venv path.
- MCP host registration (`.mcp.json`, Cursor configs, quickstart docs) now
  just `"command": "apo-mcp"` — no `args`/`cwd`/`PYTHONPATH`.

**Upgrade:** run `just setup` (or `uv tool install --editable "engine[mcp]"`
directly) to install `apo-mcp`/`apo-engine` on `PATH`, update your MCP host
config to the new `apo-mcp` command, then quit/reopen Cursor or Claude Code
(Cmd+Q) fully. `just watch-install` to pick up the new watcher binary path.

## [0.28.1] — 2026-09-25

Unbounded `backlinks` growth on files with a missing `files` row — found via
a 15GB `index-work.db` where one 30KB note had accumulated ~1.95M backlinks
rows for 56 real links.

### Fixed

- `_index_vault_impl`'s per-file reindex loop only deleted a path's old
  `backlinks` rows when it already had a `files` row. A path that ends up
  with no `files` row at all — e.g. a chunk that keeps failing to embed
  across a `files` delete/restamp boundary — looked "added" on every
  subsequent full-vault scan, and the added-branch never deleted before
  inserting. `chunks`/`vec_chunks` self-dedupe via content-hashed IDs, but
  `backlinks` has no uniqueness constraint, so every such scan appended
  another full copy of the file's links, forever. The delete is now
  unconditional, matching the already-correct targeted-reindex path
  (`_index_files_impl`).
- `engine/pyproject.toml` / `apo_engine.__version__` corrected to `0.28.1` —
  the 0.28.0 release commit updated `CHANGELOG.md` only and left both at
  `0.27.0`.

## [0.28.0] — 2026-09-08

### Added

- **`Dockerfile`** — packages the HTTP-transport MCP server; vault data is
  bind-mounted, not baked in. See its header comment for a full `docker run`
  example, including optional `APO_MCP_AUTH=google`.
- **`client/`** — `apo`, a standalone Go MCP client (streamable-HTTP), no
  local vault access, no engine dependencies. Single static binary (~8MB).
  Convenience `tools`/`search`/`read` commands plus a generic `call <tool>
  --args '<json>'` that reaches any tool the server exposes, including ones
  added after the binary was built.
- **`client/Dockerfile`** — `apo-sandbox` image (`python:3.12-slim` + `jq` +
  the `apo` binary) for Hermes Agent's Docker code-execution backend, so
  `execute_code`/`terminal` sessions can run `apo <cmd> | jq ...` pipelines
  without any local vault access or engine dependencies inside the sandbox.
- **`apo append <path>`** — wraps `append_note` for piping a command's
  output straight into a note: stdin is the note text directly, no JSON
  envelope like `call` needs. `create` defaults to `false` (matches
  `append_note`), so a typo'd path errors instead of silently creating a
  note. Note: even with `--create`, a leading YAML block in the piped text
  is not parsed as frontmatter — it lands as literal body text under an
  auto-stamped minimal frontmatter.

### Fixed

- `client`: flags now accept `--name=value` alongside `--name value` in any
  position — previously only the latter worked, which an agent generating a
  command line has no particular reason to expect.

### Changed

- **Breaking:** the `apo` console script (`apo_engine.cli_ops`, shipped in
  0.27.0) is renamed **`apo-local`**. `apo` is reserved for the new network
  client above — the two are different tools (in-process + local vault vs.
  MCP-over-HTTP + no local vault) and the collision became real once the
  network client existed. Anyone who installed 0.27.0's `apo` in the ~hours
  since it shipped: `pip install -e '.[mcp,dev]'` again to regenerate console
  scripts, and re-alias any `~/.local/bin/apo` wrapper.

## [0.27.0] — 2026-09-06

Vault-facing CLI and optional Google-auth'd MCP endpoint — both additive, no
existing client (Claude Code, Cursor, each Hermes gateway) is affected.

### Added

- **`apo` console script** — a vault-facing CLI (`apo read`/`search`/`write`/
  `append`/`patch`/…) mirroring the MCP note/vault tools, alongside the
  existing admin `apo-engine` entry. Shares the same backend
  (`apo_engine.ops`, same `index.db`) so behavior matches the MCP server
  exactly.
- **`apo_engine.mcp_auth`** — Google OIDC multi-persona auth for a FastMCP
  instance, opt-in via `APO_MCP_AUTH=google`. A plain `RemoteAuthProvider`
  resource-server verifier (not an `OAuthProxy`), so more than one person's
  separate Google OAuth client registration can authenticate against one
  endpoint. Default (`APO_MCP_AUTH` unset) is byte-identical to no `auth=`
  kwarg — every existing stdio/loopback client is unaffected. See
  `docs/systemd/apo-mcp.service.example` for a dedicated public
  instance (not installed by this release).

### Fixed

- Standalone MCP instances (not the shared desk default) could hit an
  `AttributeError` on boot in `_maybe_warm_query_embed()` — it called
  `apo_vaults.bind(v)` with a raw `Vault` where `vaults.bind()` now requires
  a `VaultBinding`. Fixed to use the existing `_bound(v)` helper.

### Changed

- `dev` extra now declares `joserfc` and `starlette` explicitly (previously
  available only as `fastmcp`'s transitive deps) — both are exercised
  directly by the new auth test suite.

**Upgrade:** Quit Cursor/Claude fully (Cmd+Q) if you run a Claude Code/Cursor
session against this engine, so MCP tool schemas reload.

## [0.26.10] — 2026-09-02

Cold hybrid query-embed latency across MCP restarts.

### Added

- **`QUERY_EMBED_DISK_TTL`** — disk meta cache default 24h (in-memory stays 600s).
- **`QUERY_EMBED_KEEP_ALIVE`** — per-request Ollama `keep_alive` on query embed (default `5m`).
- **`warm_query_embed()`** — hydrate disk LRU + preload Ollama embed model.
- MCP server calls warm on startup (`APO_QUERY_EMBED_WARM_ON_START`, default on).

### Fixed

- Disk query-embed entries store normalized query text for startup hydration.
- Cold MCP hybrid search no longer misses disk cache after 10-minute in-memory TTL.

## [0.26.9] — 2026-09-01

Unscoped exclude search latency — cap hit hydration and push prefix excludes into FTS.

### Fixed

- **Unscoped + default exclude** — no longer hydrates the entire fused pool (~500 hits);
  capped at ``EXCLUDE_HIT_SCAN_MAX`` (default 96) and iterates ``ids`` not full ``ranked``.
- **Architecture queries** — promotion pool capped at ``ARCH_PROMOTE_POOL`` (48); cut to ``k``
  after reorder (was returning 48 hits to ops).
- **FTS exclude pushdown** — prefix globs (``archives/*``, etc.) applied in FTS SQL via
  ``JOIN chunks`` so excluded paths never enter the fused pool.

### Added

- Config: ``APO_EXCLUDE_HIT_SCAN_MAX``, ``APO_ARCH_PROMOTE_POOL``.

## [0.26.8] — 2026-09-01

Corpus hygiene automation, expanded thread eval, and search boost batch prefetch.

### Added

- **`engine/scripts/hygiene_batch.py`** — batch frontmatter floor, cross-vault `atlas:` link
  prefix, and dialect wikilink stubs (`areas/` + `projects/`).
- **`hygiene_apply.py`** — mechanical fix helpers used by hygiene batch.
- **`resolve_foreign_wikilink()`** — unique sibling-vault match with `atlas` preference for
  `system/*` paths; auto remediation in lint.
- **~31-query thread eval** fixture (expanded from 22; +6 threads, +2 platform plans).
- **Batch boost prefetch** — single SQL round-trip for frontmatter + backlink counts per
  search pool (P3 latency).

### Fixed

- **Wikilink path escape** — `_wikilink_candidates` rejects targets resolving outside vault root
  (e.g. `[[../../Workbench/...]]` no longer false-matches).

### Changed

Search and index performance (carried from 0.26.7 unreleased section):

### Fixed

- **`hybrid=False`** — routes to keyword-only search (no query embed, no folder
  vector scan); fixes ~25× regression on folder-scoped lex queries.
- **Lex fallback** — only runs when `hybrid=True` (hybrid fusion path).

### Added

- **Query embed disk cache** — persists in index `meta` across MCP restarts
  (`APO_QUERY_EMBED_DISK_CACHE`, default on; TTL 600s).
- **`UNSCOPED_VEC_K`** — caps global vec0 KNN on large vaults (default 48).
- **Large-folder vector approx** — global vec0 oversample + path filter when
  folder chunk count exceeds `SCOPED_VECTOR_FULL_SCAN_MAX`.
- **Vault lint sweep cache** — paginated `vault(lint)` reuses merged payload 120s.
- **Wiki index cache** — shared across lint sweeps and broken-link detection.
- **`APO_EMBED_COMMIT_BATCH`** — configurable index embed batch size.
- Tests: `test_search_perf.py`, updated pool/hybrid tests.

### Changed

- Index embed commits stream batch-by-batch (lower peak memory on large rebuilds).
- Stem index built once per `index_vault` / `index_files` batch (not per file).
- Phrase-stem folder scan prefilter skips obvious non-matches.
- CLI `--no-hybrid` help: keyword-only (was incorrectly labeled vector-only).

## [0.26.6] — 2026-08-31

Phrase-stem **candidate injection** when hybrid search misses filename matches; lex
fallback when folder exclude empties the hit pool.

### Added

- **`_inject_phrase_stem_hits`** — pulls stem phrase matches into the ranked pool.
- Lex fallback when exclude filters all fused candidates in folder-scoped search.

### Changed

- Thread eval queries: disambiguate monitoring + audit labels (avoid generic ``thread`` token).

## [0.26.5] — 2026-08-31

Closes retrieval pilot P0/P1 backlog: phrase/title rank boosts, 22-query eval,
CI gate, OKF stamper skip for contract schemas, corpus lint batch script.
**QMD sidecar retired** — Apo-only thread recall (no adjacent QMD).

### Added

- **`_phrase_stem_boost` / `_title_frontmatter_boost`** — hyphenated phrase match
  on filename stem + gated title/permalink overlap from index frontmatter.
- **`is_contract_schema_path()`** — OKF stamp skips ``system/contracts/*.schema.yaml``.
- **`engine/scripts/lint_batch.py`** — paginated ``vault(action=lint, fix=true)`` sweep.
- **22-query thread eval** fixture (`docs/examples/search-eval-threads.example.yaml`).
- **CI gate:** ``test_thread_eval_fixture_hit_rate`` in ``test_retrieval_gaps.py``.
- **`engine/tests/test_okf_contract_schema.py`**.

### Changed

- Thread eval target **100% hit@5** on 22 queries (was 91.7% / 11/12 at 0.26.3).
- ``docs/search-quality.md`` — CI gate + lint batch docs.

## [0.26.4] — 2026-08-31

Thread ``exclude=`` through ``search_expanded`` lex/vec sub-queries — same widen-and-filter
semantics as :func:`search`, not a post-fusion cut only.

### Changed

- **`search_lex_only` / `search_vector_only`** — accept ``exclude``; use
  :func:`_hybrid_candidate_pools` for fetch sizing and filter excluded paths before
  returning.
- **`search_expanded()`** — passes ``exclude`` to every sub-query; widens ``pool_n`` when
  exclude is active; scans full fused rank list when exclude would under-fill ``k``.

### Added

- **`test_search_expanded_threads_exclude_glob`** — expand path honors explicit exclude
  globs on sub-queries.

## [0.26.3] — 2026-08-31

Completes the retrieval pilot P0/P1 backlog plus graph-aware rank and index-time
wikilink resolution. Thread eval fixture (12 queries) now **hit@5 91.7%**, **MRR@5
0.917** (was 75% / 0.75 in 0.26.2).

### Added

- **`docs/examples/search-eval-threads.example.yaml`** — 12 labeled thread queries for
  `apo-engine search-eval`; monitoring expect fixed to
  the thread's current path.
- **1-hop neighbor promotion** — notes linked to top slug/ticket hits get a modest rank
  boost in `search()` and `search_expanded()` via `_neighbor_paths_for` /
  `_neighbor_rank_boost`.
- **Basename wikilink resolution at index time** — `[[slug]]` / `[[ticket-id]]` without
  path resolve against a vault stem index during batch index and `index_files()` wikilink
  insert; edges land in `backlinks` / outlinks for graph traversal and neighbor boost.
- **`engine/tests/test_retrieval_gaps.py`** — basename resolution + expanded-path boost
  coverage.

### Changed

- **`search_expanded()`** — accepts `exclude` and `explain`; applies the same
  `_path_retrieval_boost` / neighbor promotion as core search via
  `_apply_path_boosts_to_hits`.
- **`docs/search-quality.md`** — documents thread eval fixture and 0.26.3 metrics.
- **`docs/contracts/search-contract.schema.yaml`** — documents optional `folder_exclude`
  (example for pilot thread demotion).

**Upgrade:** Cmd+Q MCP hosts after pull. Re-index work vault if basename wikilinks were
previously unresolved (`just index --vault work`). Optional:
`just watch-stop && just watch-start`.

## [0.26.2] — 2026-08-31

Closes the QMD/GBrain retrieval pilot P0/P1 gaps: explainable search hits,
wiki-link graph traversal, and ticket/slug recall boosts measured on the
`areas/threads` eval slice (hit@5 75%, MRR@5 0.75 vs 0.583 pre-boost).

### Added

- **`search_notes(explain=true)`** — per-hit fusion breakdown (`fts_rank`, `vec_rank`,
  `fused`, catalog/slug/backlink boosts) plus **`path_context`** tree (usage-contract
  layout labels per path segment) on every result; `folder_context` unchanged.
- **`graph_neighbors(path, depth=1..3, direction=in|out|both)`** MCP tool + RPC
  (`POST /v1/graph_neighbors`) — index-backed wiki-link traversal (inbound
  `backlinks` + outbound `list_outlinks`); no vault walk.
- **Memory-verb map** in desk projection (compact index + full body) — intent → Apo
  MCP tool routing table (`search_notes`, `filter_notes`, `graph_neighbors`, …).
- **`engine/tests/test_retrieval_gaps.py`** — slug boost, explain/path_context,
  graph_neighbors coverage.

### Changed

- **`core.search()` post-fusion boosts** — ticket/slug filename match
  (ticket ids such as `ops-713`, `web-2295`, …), eval-artifact `table_row` demotion
  (e.g. `apo-qmd-retrieval-pilot.md` history tables no longer outrank ticket threads),
  modest backlink-count boost; re-sort after all multipliers.
- **MCP tool count 12 → 13** (`graph_neighbors`); schema char budget ceiling raised
  accordingly.

**Upgrade:** Cmd+Q every MCP host so `graph_neighbors` and `search_notes(explain=)`
reload. Re-run `just desk-project-cursor` / `just desk-project-claude` for the
memory-verb map. Optional: `just watch-stop && just watch-start` after pull.

## [0.26.1] — 2026-08-29

### Fixed

- 0.26.0 changed the MCP call shape for `vault`/`scratchpad` but missed the runtime
  strings an agent actually reads to learn it: `vault_project.py`'s rendered
  desk-projection body (baked into `AGENTS.md` / apo-desk skills / Cursor rules every
  session), `mcp_instructions.py`'s `MCP_INSTRUCTIONS` handshake (sent to every
  connecting client), the `desk-project` CLI help text, and the two global skill/rule
  generator scripts (`write-claude-skill.sh`, `write-cursor-rule.sh`) — all still said
  `vault(action=project, vaults=[...])`. Every one of these updated; this workspace's
  own `AGENTS.md`/`.claude/rules/apo-desk.md` and the global apo-desk skill/rule files
  regenerated so no session is left operating off the stale call shape.

## [0.26.0] — 2026-08-29

Follow-up "deslopify" pass: hidden inefficiencies, naming/interface consistency, and
cognitive load across the MCP tool surface and supporting config code.

### Changed

- **BREAKING (MCP only): `vault` and `scratchpad` take one typed `request`, not flat
  kwargs.** `vault(action=X, ...)` → `vault(request={action: X, ...})`; same for
  `scratchpad`. Backed by a discriminated union on `action`
  (`apo_engine.mcp_action_schemas`, mirroring `patch_note`'s op-union pattern) with one
  request model per action carrying only the fields that action actually reads — a
  field that belongs to a different action (e.g. `to=` on `lint`) is now a schema-level
  rejection instead of a silently-ignored no-op. `apo_admin` is unchanged (its own,
  less severe shape) and out of scope. RPC/HTTP (`POST /v1/vault`, `POST /v1/scratchpad`)
  is **unchanged** — it calls the same internal functions with flat kwargs directly,
  untouched by this MCP-schema-only change; `docs/scratchpad.md` now documents both
  shapes since they've diverged. **Upgrade:** quit and restart every MCP host (Claude
  Code, Cursor, each Hermes gateway) so tool schemas reload; any saved call examples for
  `vault`/`scratchpad` need the new `request={...}` wrapper.
- `config.env_bool()` — one settled truthy/falsy word set for every boolean env var.
  `APO_WATCH_EVENTS`, `APO_RERANK`, `APO_QUERY_EXPAND`, and `APO_TOOL_METRICS` had each
  hand-rolled their own word list and drifted: `APO_WATCH_EVENTS` didn't accept `"off"`
  and didn't strip whitespace, so a form that works for `APO_RERANK` silently no-opped
  for the watcher. Also documents `APO_WATCH_EVENTS` in the README env var table (it was
  missing entirely).
- `mcp/server.py`'s `Vault` now wraps `apo_vaults.VaultBinding` whole (composition, not
  a hand-copied field list) — it was missing `read_only` entirely since that field was
  added to `VaultBinding` after `Vault` was written, a silent-drop risk for any future
  field. `_memory_status_sync`, `_reindex_sync`/`_reindex_deferred_sync`, and
  `note_resource` all go through this registry.
- `.serena/` and `.claude/` (local tool caches) added to `engine/.gitignore`.
- Committed `engine/deploy/10-memory-guard.conf`, the apo-engine systemd memory-guard
  drop-in from the 2026-08-15 OOM triage — it had sat untracked since.
- Cross-referenced the CLI's `desk-project` and the MCP `vault` tool's `project` action
  (same operation, previously unrelated-looking names on the two surfaces) in
  `project_guidance()`'s return text and the CLI's `--help`.

### Removed

- `vaults.compute_vault_id` — a dead "historical name" alias for
  `compute_collection_id` with no production callers left, kept alive only by test call
  sites.

## [0.25.4] — 2026-08-28

Follow-up from a full-repo review (architecture, correctness, tests, config/security,
recent-churn, untracked-file hygiene) run against 0.25.3.

### Fixed

- **`git_sync`: read_only vaults now also refuse unattended sync automation**, not just
  MCP writes. `sync_enabled()` only checked the git contract's own `sync.enabled` — an
  ingested foreign OKF bundle (`read_only: true`, promised to reject every write) still
  got a `VaultSyncController` built by the watcher, so a bundle whose own
  `git-contract.schema.yaml` turned on `sync` + `on_block_command` could reach
  `_notify_blocked()`'s `subprocess.run(..., shell=True)` from a routine idle tick — no
  MCP write call involved, arbitrary shell execution instead of the promised write
  rejection. `sync_enabled()` now also refuses when the resolved root matches a
  registered read_only binding.
- **`scratchpad.read_buffer_payload`: fixed a multibyte truncation boundary mismatch.**
  The oversize check counted encoded UTF-8 bytes but truncated by character count, so a
  buffer with multi-byte content (any non-ASCII text) could land arbitrarily far from
  the intended 8KiB cap — e.g. an all-2-byte-char buffer truncated to exactly double the
  budget. Now slices on the same encoded-byte budget the check uses.
- Removed an unused `_diag` import left over from 0.25.3's scratchpad create fix.
- Corrected `search()`'s docstring: `_catalog_retrieval_boost()` can push a boosted
  hit's score above 1.0 (not just just-under, as previously documented) — no behavior
  change, score is a ranking signal within one result set, not compared across queries.

### Added

- `tests/test_vault_project.py` — `vault_project.py` (1268 lines, generates the
  desk-projection content agents load every session) had no dedicated test file, only
  incidental coverage. Covers `is_contracts_rel`, the pointer helpers
  (`_pointer_vault_id`/`_abs_pointer`), `scope_desk_overlay`, and
  `_contracts_signature`/`_desk_mtime` against a real filesystem instead of mocks.

### Changed

- `.serena/` and `.claude/` (local tool caches — Serena's LSP cache, a Claude hook
  config hardcoding an absolute local path) added to `engine/.gitignore`; neither
  belongs in the shipped engine.
- Committed `engine/deploy/10-memory-guard.conf`, the apo-engine systemd memory-guard
  drop-in from the 2026-08-15 OOM triage — it had sat untracked since, one `git clean`
  from silently losing real production hardening.

## [0.25.3] — 2026-08-28

### Fixed

- **`scratchpad(create)` no longer persists a poisoned buffer when `format`
  is omitted.** Create defaulted to JSON; a prose/markdown seed normalized to
  a `JSON_PARSE` diagnostic but was still saved as an `ACTIVE` session that
  `patch()`/`commit()` would both later reject ("staging unavailable"). Now,
  with `format` omitted: try JSON, auto-promote to a YAML session if the seed
  cleanly parses as a YAML mapping, otherwise refuse with an actionable
  `create_failed` (hint: scratchpad is JSON/YAML-only; markdown notes go
  through `write_note`). An explicit `format` keeps the documented strict
  contract (a broken payload is preserved as-is with diagnostics).

## [0.25.2] — 2026-08-27

0.25.1 scoped qmd's fusion refinements to `search_expanded()` only, deliberately not
touching `search()`/`rerank.rerank_hits()` — no eval file existed at the time to
validate a change against the house rule in `docs/search-quality.md` ("no lift, no
merge"). Investigated properly this time: built a 24-query labeled eval set
(`docs/search-quality.md`'s methodology) against a real vault and measured both
refinements against `search()` directly, with real numbers instead of priors.

### Changed

- **`search()` reranking: full-override → position-aware blend.** Measured
  (`APO_RERANK=1`, 24 queries, k=5): current shipped behavior (full override)
  scored **hit@5 95.83%, MRR@5 0.795** — a real regression vs. not reranking at all
  (hit@5 100%, MRR@5 0.861), reproducing `docs/search-quality.md`'s existing
  "reranker is a marginal, opt-in refinement" finding, just more starkly on this
  set. The position-aware blend already shipped in `search_expanded()` (0.25.1),
  applied to `search()` too: **hit@5 100%, MRR@5 0.826** — recovers the miss the
  full-override reranker introduced and closes most (not all) of the gap to
  not-reranking-at-all. `rerank.rerank_hits()` (still used by callers that want
  the old full-override reorder+cut in one call) is unchanged; `search()` now
  calls `rerank.rerank_scores()` directly instead, same as `search_expanded()`.
  `Hit.score` for a reranked top hit can now land just under `1.0` rather than
  always exactly at it — documented on `search()`'s docstring.
- **Top-rank bonus stays exclusive to `search_expanded()`** — tried porting it to
  `search()`'s plain 2-list (FTS + vector) fusion and measured a regression
  (MRR@5 0.861 → 0.854, no hit@5 change): "#1 in either list" is a much weaker
  agreement signal for a single query than "#1 in several independently-generated
  sub-query variants," which is what the bonus is actually validated for.
  `search_expanded()`'s docstring corrected to stop implying otherwise.

Eval file: `~/.apo/search-eval-grid.yaml` (not checked in — vault-path-specific,
per `docs/search-quality.md` convention). All 841 tests pass (1 updated for the new
blended-score expectation).

## [0.25.1] — 2026-08-27
## [0.25.1] — 2026-08-27

Follow-up to 0.25.0's query expansion: switch to qmd's own fine-tuned expansion
model, and import the fusion refinements from qmd's architecture doc that 0.25.0
didn't yet match (top-rank bonus, position-aware rerank blending).

### Changed

- **`APO_QUERY_EXPAND_MODEL` default: `qwen3.5:4b` → `apo-query-expand`** — qmd's
  own fine-tuned expansion model (`tobil/qmd-query-expansion-1.7B`, Qwen3-1.7B SFT'd
  on `lex:`/`vec:`/`hyde:` output), not a general chat model prompted for JSON. One-
  time setup: `just setup-query-expand-model` (docs/models/qmd-query-expansion.md).
  `core.expand_query()`'s prompt/parsing rewritten for this model's native plain-text
  output (multiple `lex:`/`vec:` lines are common, unlike a single JSON object).
  `APO_QUERY_EXPAND_TIMEOUT` default `15s` → `20s` — a per-request `keep_alive` did
  not reliably keep the model warm across calls in testing (another Ollama consumer
  can evict it inside the window on a shared GPU).
- **`search_expanded()` fusion, two refinements on top of plain RRF** (scoped to
  this function only — `search()` and `rerank.rerank_hits()`, used by every other
  caller, are untouched):
  - **Top-rank bonus**: a chunk ranking #1 in *any* sub-query's own list gets +0.05
    of the pool's top score; #2-3 get +0.02 — protects an exact match for the
    original query from dilution when expanded variants disagree with it.
  - **Position-aware rerank blend**: reranking no longer fully overrides the fused
    order — blended with it by retrieval rank tier (top 1-3: 75% retrieval / 25%
    reranker; 4-10: 60/40; 11+: 40/60). New `rerank.rerank_scores()` (raw,
    unreordered scores) extracted from `rerank_hits()` as a behavior-preserving
    refactor to make this possible without touching the shared function.

4 new tests (`test_search_expanded_fusion.py`), 5 existing query-expansion tests
updated for the new model's output format, all 841 pass.

## [0.25.0] — 2026-08-27
## [0.25.0] — 2026-08-27

Two more ideas adapted from [tobi/qmd](https://github.com/tobi/qmd) (see 0.24.0).

### Added

- **Typed query expansion** — `search_notes(expand=true)` RRF-fuses `lex`/`vec`
  sub-queries instead of one hybrid pass; with `APO_QUERY_EXPAND=1`, an Ollama chat
  call (`APO_QUERY_EXPAND_MODEL`, default `qwen3.5:4b`) adds LLM-typed `lex`/`vec`/
  `hyde` sub-queries on top, each routed to exactly one backend (new
  `core.search_lex_only` / `core.search_vector_only`) — never both, unlike qmd's own
  README-documented behavior for the *original* query (searched on both). Disabled
  → behaves like plain hybrid search on the raw query, no LLM call. New
  `core.expand_query()` / `core.search_expanded()`; never raises — any backend
  failure (model down, bad JSON) falls back to the un-expanded base pair.
  - **Found in development, not qmd's problem**: the default expansion model
    (`qwen3.5:4b`) is a hybrid-thinking model — `format: "json"` without `think:
    false` burns the whole output budget on `<think>` and returns an empty
    `response`. Also sends a per-request Ollama `keep_alive` (`APO_QUERY_EXPAND_KEEP_ALIVE`,
    default `5m`) independent of the process-wide `OLLAMA_KEEP_ALIVE` — a shared-GPU
    host may deliberately want that at `0` for other consumers (measured: a cold
    4B-model load alone was ~7.4s here), so expansion keeps its own warm window
    without changing that policy.
- **HTTP MCP transport** (`APO_MCP_TRANSPORT=http`, `just mcp-http`) — a shared,
  long-lived server multiple clients can point at instead of each spawning its own
  stdio subprocess (qmd's `qmd mcp --http` pattern). DNS-rebinding protection is
  FastMCP's own `HostOriginGuardMiddleware`, explicitly enabled
  (`host_origin_protection="auto"`) — mirrors qmd's own fix for the identical bug
  class (its CHANGELOG #881: loopback binding alone doesn't stop a browser page from
  re-pointing its hostname at 127.0.0.1). `APO_MCP_ALLOWED_HOSTS` /
  `APO_MCP_ALLOWED_ORIGINS` (comma-separated) add a non-loopback client.
  - **Found in development, not qmd's problem**: FastMCP ships this guard **off** by
    default (`host_origin_protection=False`, its own docstring says "for
    compatibility") — verified with a live hostile-`Origin` request getting `200`
    before the explicit `"auto"` was added, `403`/`421` after.
    `test_mcp_http_transport.py::test_unprotected_app_would_have_allowed_hostile_origin`
    guards against a future FastMCP silently flipping that default back.

16 new tests, all 836 pass.

## [0.24.0] — 2026-08-27

Adapted from a review of [tobi/qmd](https://github.com/tobi/qmd) — its README calls
per-result descriptive context its key feature ("don't sleep on it"). Apo already
carried this data (usage-contract `layout`, previously only rendered into the static
desk-projection "Folder layout" section) — this surfaces the same per-vault dict
inline on each search hit instead.

### Added

- **`folder_context` on search hits** — `search_notes` / `query` results now carry a
  `folder_context` field (top-level-folder → one-line description, from the hit's
  vault's usage-contract `layout`) when the vault has one and the hit's folder is
  described. Absent when neither is true — no schema growth for vaults that don't use
  `layout`. `vaults.read_usage_layout()` is cached per vault root, invalidated on the
  contract file's own mtime (same pattern as the 0.23.1 `load_bindings()` fix).

## [0.23.1] — 2026-08-27

Three perf fixes, no behavior/schema changes. `pyproject.toml` / `__init__.py`
also corrected — 0.23.0 shipped without bumping them (still read 0.22.0).

### Fixed

- **`vaults.load_bindings()` was uncached** — full registry re-discovery (directory
  walk, one usage-contract YAML parse per vault, index-file resolution) ran fresh on
  *every* MCP tool call, since nearly every `ops.py` request handler calls it directly.
  Now cached (`config.BINDINGS_CACHE_TTL`, default 15s, env `APO_BINDINGS_CACHE_TTL`),
  invalidated immediately within that window on any discovery-fingerprint change (env
  vars / `registry_mtime()`). `apo_admin(reload_config)` still forces a fresh read.
  10-vault registry: 23.8ms → 0.013ms median per call.
- **Folder-scoped vector search did per-row Python L2** — `core._scoped_vector_hits()`
  computed squared L2 distance one chunk at a time in a pure-Python loop. New
  `_l2_sq_batch()` vectorizes it with numpy in 4096-row batches (soft dependency —
  numpy is transitive via the `rerank` extra, not a base dep; pure-Python fallback
  when absent). Same ranking, verified bit-identical top-k on real data.
  12.7k-chunk folder: 824ms → 181ms mean per query.
- **`vault(action=lint)` re-walked a foreign vault's entire tree per cross-vault link**
  — `note_lint.detect_broken_links()` built its foreign-vault wiki index fresh on every
  call instead of sharing one across the sweep. `lint_folder()` now threads a single
  `foreign_idx_cache` through every note, same pattern it already used for the local
  `wiki_index`. No vault currently has cross-vault wikilinks in practice — this was a
  landmine, not an active drag. Synthetic repro (30 notes → 3000-note foreign vault):
  2013ms → 67ms.

## [0.23.0] — 2026-08-26

### Changed (breaking)

- **`patch_note` MCP slim** — note/section/place ops only (8 variants). Removed `items[]` batch param from MCP (RPC `POST /v1/patch_notes` unchanged). Table row ops moved to new **`patch_table`** tool (6 variants).
- **`MCP_INSTRUCTIONS` handshake** — trimmed to ~770 chars (was ~1.9k); documents `patch_table`, `vault(action=stats)`, and per-vault `project`.
- **Claude `apo-desk` skill** — `write-claude-skill.sh` now projects **index** mode (~1KB) instead of full desk (~29KB).

### Added

- **`patch_table`** MCP tool — GFM table row/cell mutators (`update_cell`, `update_row`, `append_row`, `delete_row`, `replace_table`, `alter_table_schema`).
- **`test_patch_table_schema.py`** / **`test_mcp_schema_size.py`** — regression ceilings on tool payload size.
- **Desk index** — `vault(action=stats, days=7)` habit-check line in compact projection.

### MCP instruction size (patch_note split)

| Metric | 0.22.1 | 0.23.0 |
|--------|--------|--------|
| All tools (`list_tools`) | 36,842 chars | 29,524 chars (−20%) |
| `patch_note` tool | 17,884 (48.5%) | 5,252 (17.8%) |
| `patch_table` tool | — | 5,314 (18.0%) |
| Handshake `MCP_INSTRUCTIONS` | 1,911 chars | 773 chars |

**Upgrade:** Quit Cursor/Claude fully (Cmd+Q) so MCP tool schemas reload. Table edits: use `patch_table` instead of `patch_note` with table ops.

## [0.22.1] — 2026-08-26

### Added

- **`just desk-project-cursor`** — places compact index (`--mode index`, ~1.8KB) into `~/.cursor/rules/apo-desk.mdc` via `scripts/write-cursor-rule.sh`.
- **`just check-filter-notes-wire`** — lint script guards `filter_notes({...})` doc examples missing `where=`.

### Changed

- **Tier-2 desk projection** — removed `## Examples`, `## Contract inventory`, and `## Key directives (recap)` from `render_desk_body()` (index mode unchanged).
- **MCP Field descriptions** — deduped `expected_mtime` and region-hash suffix text in `server.py`.
- **Docs** — `vault(action=project)` described as return-only; host places via `desk-project-cursor` / `desk-project-claude`.

## [0.22.0] — 2026-08-26

### Changed (breaking)

- **Lean scratchpad** — five actions only: `create | read | patch | commit | discard`. Removed `checkout`, `duplicate`, `bind_schema`, `validate`, `status`; removed `write_note` / `append_note` / `patch_note` (`scratchpad=`) promote paths; removed 3-way merge (`scratchpad_merge.py`). Formats: **json** and **yaml** only (default json). Schema via `schema_path` / `schema_type` on **commit** only. MCP `scratchpad.ops` is a 2-variant union (`set_field`, `delete_field`) — not the full `PatchOp` surface.

**Upgrade:** Quit Cursor/Claude fully (Cmd+Q) so MCP tool schemas reload.

### Added

- **`test_scratchpad_schema.py`** — CI ceilings on scratchpad MCP tool size (≤3000 chars name+desc+params), op variants (2), property count (≤10), handshake blurb (≤220), and absence of `scratchpad=` on sibling write tools.

### MCP instruction size (scratchpad cut)

| Metric | Before | After |
|--------|--------|-------|
| All tools (`list_tools` name+desc+params) | 45,658 chars | 36,842 chars (−19%) |
| `scratchpad` tool | 10,016 (21.9%) | 1,924 (5.2%) |
| Handshake scratchpad blurb | 603 chars | 202 chars |
| `scratchpad=` on write/append/patch | 682 chars | 0 |

## [0.21.3] — 2026-08-25

Apo mutators now reject non-note paths (`.py`, scripts, dotfiles) before OKF
stamp — fixing incidents where `patch_note` prepended frontmatter to Python files.
Desk projection surfaces `note_types`, read-only vaults, and a `mutator_note_types_only`
write habit.

### Added

- **`_require_note_path()` mutator gate** — `write_note`, `patch_note`, `patch_notes`
  (per item), `append_note`, `delete_note`, `move_note` (src + dst), and `_copy_into_vault`
  dst reject paths outside `NOTE_SUFFIXES` with `unsupported_format`. Scratchpad raw
  catalog promote (json/yaml/mmd) unchanged.
- **`contribution.note_types`** on usage-contract template — projected as a normalized
  subset of the engine floor; vaults may document a narrower intent.
- **`normalize_note_types()`** — projection intersects declared suffixes with the floor;
  warns when clamping unknown entries.
- **`mutator_note_types_only` write habit** — projected into apo-desk Apo throughput.
- **Desk vault table Read-only column** — merge IR includes `read_only` from registry bindings.
- **`MCP_INSTRUCTIONS` suffix line** — mutators accept `.md` / `.yaml` / `.yml` / `.mmd` only.

### Fixed

- **`process_concept` no-op on non-note paths** — OKF soft stamp no longer fences `.py`
  and other host files when a mutator bug would have allowed a write.

## [0.21.2] — 2026-08-25

### Fixed

- **Watcher self-deadlock hardening** — poisoned cached writer connections now
  `rollback()` + `writer_close()` on sqlite errors; watch loop uses exponential
  lock/busy backoff and skips respawning vault threads that fail to join.
- **WAL bounds** — `journal_size_limit` on writer connect, passive checkpoint on
  every index finalize, truncate checkpoint when `-wal` exceeds
  `APO_WAL_LIMIT_BYTES` after a successful watch cycle.
- **Embed-drop quarantine** — chronic Ollama embed failures stamp
  `embed_quarantined` after `APO_EMBED_FAIL_QUARANTINE` drops of the same hash
  (first drop still unstamped per existing contract); retry backoff via
  `APO_EMBED_FAIL_BACKOFF`.
- **MCP read path** — `reader_connect()` uses `mode=ro`, closes stale handles
  on ping failure, `APO_DB_READ_TIMEOUT` (default 3s); ops map sqlite lock/busy
  to `{ok: false, error: "index_busy"}`.
- **Git-sync** — idle `pull_ff_only` skipped when the index is in lock-backoff
  or WAL is over limit.

## [0.21.1] — 2026-08-25

### Fixed

- **`scratchpad` MCP tool `content` parameter typed `Any`** — pydantic emits an
  open (`{}`, no `type`) JSON Schema for `Any`, unlike every sibling
  write-tool's `str | None` content field. Callers passing plain text got no
  `type: string` branch to match against, so tool-calling layers could
  misinterpret literal text as raw JSON and fail to parse it. Narrowed to
  `str | dict[str, Any] | list[Any] | None`, matching what the field actually
  accepts (string for markdown/yaml, object/array for `format=json`).

## [0.21.0] — 2026-08-24

New **read-contract** — a machine YAML alongside okf/usage-contract that tells a
consumer agent what to read for a given question, in what order, how much to
trust it, and what a status value means when reading (not writing) a note.
Additive: discovery/merge/project are already generic over contract filenames
(no engine changes needed there); vaults without a read-contract are
unaffected.

### Added

- **`read-contract.schema.yaml`** template (`docs/contracts/`) — `type_authority`
  (fixed vocabulary: `authoritative | source_of_truth | operational | reference |
  speculative | diary | record`), `purposes` (entry `okf_type` + `where=`-dialect
  filter + cross-type `read_order`), `traversals` (directed join edges), and
  `lifecycle_read` (consumer-side status semantics — single-owner split from okf
  `type_profiles.<Type>.note_status`, which keeps the status *vocabulary*).
- **Live IR on atlas** (`system/contracts/read-contract.schema.yaml`) — five
  purpose clusters (`compliance`, `project_status`, `financial`,
  `personal_knowledge`, `system_config`) and `type_authority` for all 21
  okf_types in atlas's `path_rules`.
- **`vault_project.format_read_routing_lines()`** — projects a new **Read
  routing** desk section beside Type routing (OKF), gated on `_contract_data(row,
  "read-contract")` so vaults without one never render it.
- **`note_lint.detect_read_contract_type_mismatches()`** — vault-level lint
  cross-check wired into `vault(action=lint)`: `read_contract.unknown_okf_type`
  (warn — a read-contract reference absent from okf path_rules) and
  `read_contract.missing_type_authority` (info — a path_rules okf_type with no
  read-contract entry yet).

## [0.19.0] — 2026-08-24

Tool-call telemetry can now be exported as OpenTelemetry spans, so per-session
analysis is possible for the first time. Apo also now produces conformant
OKF bundles and reads both v0.1 and v0.2 — see `docs/contracts/okf-bundle.md`
for the field-by-field compatibility table.

### Added

- **OTLP metrics backend (`store.backend: otlp | both`).** One span per `tools/call`, exported to a local OTel Collector. Contract gains `store.endpoint` (env override `APO_OTLP_ENDPOINT`, default `http://localhost:4318/v1/traces`). Optional install extra: `pip install 'apo-engine[otlp]'` — absent OpenTelemetry the backend logs once and no-ops rather than breaking tool calls. Existing `TelemetryPolicy` filtering is applied before dispatch, so `note_path` / `heading` / `chunk_hash` obey the vault contract exactly as they do for DuckDB.
  - Why spans rather than Prometheus metrics: this data is per-event forensics ("what did session X do, in what order, failing how"). Prometheus stores aggregates and cannot answer that, and a session id as a metric label is unbounded cardinality. Aggregates are derived downstream by the collector's `spanmetrics` connector instead — instrument once, get both shapes.
- **`both` fan-out backend** for the DuckDB→OTLP cutover: spans start flowing before the read path moves, so there is never a window with no telemetry surface. A failing sink cannot take down another, or the tool call.
- **Process-scoped session id fallback.** `conversation_id` was NULL on 100% of recorded calls, because clients are expected to supply one via MCP `_meta` or an `_apo` arg block and Claude Code sends neither (the only shipped injector is a Cursor hook). Under stdio, Apo is spawned as one subprocess per client session — so the process *is* the session, making a process-scoped id correct rather than merely convenient. Explicit `_meta`/`_apo` ids still win; `APO_SESSION_ID` overrides. Does **not** hold for a long-lived HTTP/SSE server shared by several clients.
- **Cross-vault link lint, skill-reference check, two-tier desk projection.** `note_lint.detect_broken_links` resolves a `vault_id:rel`-prefixed wikilink against that vault's own index (`link.unknown_vault` flaw for an unregistered id); `note_lint.detect_skill_references` flags a prose skill mention not in a caller-supplied `known_skills` list (`link.unknown_skill`), wired into `vault(action=lint)` and `scratchpad(action=validate)`; `vault(action=project, mode=index)` renders a compact always-loaded pointer surface (vault table + a directive to call `project` again per vault) for baking into static files without inflating them as per-vault detail grows.
- **`apo-engine okf validate | fix | init | export | ingest`** — one OKF implementation. `vault-tools/tools/okf/` previously carried a second copy with its own frontmatter parser and its own type map; those scripts are now shims over the engine. Only `--regenerate-indexes` is still implemented there (§6 listings, no type logic to drift).
- **Two validation profiles.** `--profile okf` is SPEC §11 conformance exactly and deliberately does *not* require `description` / `timestamp`, since §11 forbids a consumer rejecting a bundle for missing optional fields. `--profile apo` (default) keeps the stricter house producer profile.
- **`spec_type_policy: fill | mirror | off`** (env `APO_OKF_SPEC_TYPE`). Default `fill` writes `type` only when absent, so vaults using `type` as a legacy taxonomy keep their own values and stay conformant on them.
- **OKF v0.2 read support.** `okf.py` became a package with `v0_1` / `v0_2` readers behind `okf.read_concept()`, which runs both so the §13.1 fallbacks work: `generated.at` else `timestamp`, `sources` else a `# Citations` body list. Also the §11 bare-`verified`-mapping rule, the §7 actor convention, `status` / `stale_after` lifecycle, and the shared `usage_window` framing sources beneath it.
- **`generated_policy: off | forward`** (env `APO_OKF_GENERATED`) — forward-only `generated: {by, at}` emission. Existing notes are never backfilled: the engine does not know who generated content it did not write, and `generated.by` is what the trust family keys on.
- **Read-only vaults.** `"read_only": true` in an `APO_VAULTS` entry makes a vault searchable but rejects every write op with `read_only_vault`. This is what backs `okf ingest`, which registers an external bundle as its own read-only vault rather than copying foreign notes into your vault root.
- **A documented read-after-write visibility bound.** MCP never writes `index.db`, so a write is durable immediately but searchable only after the watcher runs — previously with no bound written down anywhere. `ops.index_visibility()` computes it from live config and `memory_status` reports it. It is a *scheduling* bound; `embed()` is extra, and callers needing certainty must poll rather than sleep.

### Fixed

- **Unknown `store.backend` values were coerced to `embedded` in silence.** That is how the shipped contract's `backend: duckdb` — never a valid value — went unnoticed. Unrecognised values now warn; `duckdb` and `local` are accepted aliases for `embedded`.
- **Spans queued at shutdown were lost.** MCP clients terminate stdio servers with a signal, and `atexit` does not run on one, so the final (frequently the only) spans of a session never left the process. Flush is now also driven from a SIGTERM/SIGINT handler that chains to the previous one; the batch delay dropped 5s → 1s.
- **No Apo-stamped vault was a conformant OKF bundle.** SPEC §11 requires a non-empty `type` on every concept frontmatter block, but the contract set `type_field: okf_type` and demoted `type` to `legacy_type_field`. `okf_export` never emitted `type` either, so exports were non-conformant too, and `okf_lint` accepted `okf_type or type` — a check *weaker* than the spec, passing bundles the spec rejects. Apo now emits `type` alongside `okf_type`; §11 explicitly forbids consumers rejecting a bundle for unknown additional keys, so carrying both is spec-legal and needs no vault migration.
- **The bundle-root `index.md` was asked for a concept `type`.** §11.1/§11.2 scope to *non-reserved* files; reserved filenames are governed by §11.3 and the root index legitimately carries only `okf_version`.
- **`okf validate` reported a vault with no contract as clean.** Without a contract every check is a no-op, so a newcomer running `validate --profile okf` before `okf init` got `0 violations` and exit 0 — a false clean bill of health on something that is not an OKF bundle at all. `--profile okf` now fails with a `contract` violation pointing at `okf init`; `--profile apo` warns and passes, since OKF-off is a legitimate state for a vault that never opted in.

## [0.18.1] — 2026-08-24

### Changed

- **Vault-wide mermaid retrieval boost** — on unscoped searches whose query matches architecture vocabulary (CDE, cardholder, Stripe, ECS, data flow, …), apply stronger post-fusion multipliers for `diagram.mmd` / `mermaid_*` chunks and demote catalog `pages/`; widen the fused candidate pool then re-sort. Catalog-scoped boosts unchanged. Policy-relay vault-wide hit@3: 50% → 60% (gate ≥60%).

## [0.18.0] — 2026-08-21

### Added

- **Cross-vault note copy** — `patch_note(ops=[{op:place, src, dst, allow_cross_vault:true}])` /
  `place_note(allow_cross_vault=True)` copies a note from one registered vault into another
  (both `src`/`dst` need an explicit `vault_id:` prefix; `vault=` must stay empty or it conflicts
  with the prefix). Always a copy — src is left untouched, cross-vault move stays rejected.
  OKF-validated against the *destination* vault's contract; usual `overwrite=`/`expected_mtime=`
  guards on the destination; optional `fields=` frontmatter merge on the way in. Same-vault
  `place` is unchanged and still rejects a src/dst vault mismatch unless this flag is set.
- **`vault(action=clone, vault=<from>, to=<to>)`** — scaffolds a vault from another already-registered
  vault by copying every file under `system/` (contracts, config, schemas — never vault content)
  into the destination. Existing destination files are always skipped, never overwritten.
  `dry_run=true` previews the copy/skip list without writing. Does not create or register vaults.
  Formalizes the ad-hoc "clone the contracts by hand" bootstrap previously used for e.g. `peni`
  from `lyra`.
- **`scratchpad(action=duplicate, session_id=<source>)`** — forks a scratchpad buffer (any state,
  including a `commit`-ed `PROMOTED` session — a validated, known-good template is a legitimate
  source) into a brand-new independent session, for adjusting a series of variants off one
  template without mutating it or round-tripping the vault between each. Unlike `checkout`, the
  clone has no pinned merge-base, so committing each variant to its own new `destination_path`
  behaves like a plain create rather than raising a spurious `MERGE_CONFLICT` on "trunk doesn't
  exist yet." The prior `PROMOTED`-mutation-denied error message now points here instead of
  `checkout|create`.

## [0.17.3] — 2026-08-21

### Fixed

- **`filter_notes` wire example missing `where=` — third occurrence** — 0.17.2 fixed the `filter_okf_type` habit line and doc examples but missed the sibling `filter_memory_type` habit line (rendered for vaults whose `write_habits` list the `filter_memory_type` id, e.g. Lyra's), which had the identical `filter_notes({"memory_type": "…"}, folder=…)` shape. Now reads `filter_notes(where={"memory_type": "…"}, folder=…)`.

## [0.17.2] — 2026-08-21

### Fixed

- **`filter_notes` wire example was missing `where=`** — the desk-projection habit line and every doc example (`README.md`, `docs/agent-throughput.md`, `docs/contracts/okf-bundle.md`, `docs/contracts/mermaid-notes.md`) showed `filter_notes({"okf_type": "…"}, folder=…)`, which reads as a flat top-level kwarg. The tool's actual schema only accepts a `where=` predicate (`additionalProperties: false`), so an agent following the doc literally gets a hard schema-validation error. Traced from a live incident where three identical malformed calls tripped a client-side "MCP server unreachable" circuit breaker, misreported as an Apo outage. All examples now read `filter_notes(where={...}, folder=…)`.

## [0.17.1] — 2026-08-21

### Fixed

- **Unscoped+exclude search tail latency** — widen the FTS candidate pool (`APO_EXCLUDE_CANDIDATE_FLOOR`, default 500) without forcing global vec0 KNN to the same `k`. Dense neighbors now cap at `APO_EXCLUDE_VEC_K` (default 64), fixing multi-10k-chunk indexes where search p90 was dominated by k=500 vec0 scans.
- **`__version__` sync** — align `apo_engine.__version__` with `pyproject.toml` (0.17.0 release bumped package metadata only).

### Changed

- **`WATCH_RECONCILE_INTERVAL` default** — 300 → 900 seconds in `config.env.example`.

## [0.17.0] — 2026-08-20

### Added

- **`okf_dry_run` read-only validation** — `okf.okf_dry_run(vault_root, vault_name, contract_yaml)` simulates a proposed `okf-contract.schema.yaml` against the current corpus (reclassifications, new violations, shadowed path rules) without writing anything. Wired into `vault_op(action=okf_dry_run, vault=, contract=)`.

### Changed

- **`APO_VAULTS` env cleanup** — docs, README, contract templates, and source docstrings now describe `APO_COLLECTION_ROOT` / `APO_VAULT_PATHS` / `APO_DEFAULT_VAULT` as the primary multi-vault discovery mechanism; `APO_VAULTS` is consistently relegated to a legacy roots-only compat shim (unchanged behavior, still works). Prose-only — no functional shim code changed.

## [0.16.1] — 2026-08-19

### Added

- **Mermaid catalog search tuning** — `search-contract` `folder_exclude` for scoped catalog queries; catalog slug/title prefix + entity tokens on index chunks; post-fusion retrieval boosts for `diagram.mmd` / `mermaid_*` chunks (demote catalog `pages/` table rows). `search_eval` accepts `mermaid_header` for `expect_chunk_kind: mermaid_file`.

## [0.16.0] — 2026-08-19

### Added

- **Mermaid diagram indexing** — `.mmd` files and fenced ` ```mermaid ` blocks in markdown index as `mermaid_file`, `mermaid_header`, `mermaid_node`, and `mermaid_edge` chunks (flattened embed text, catalog join for `diagrams/mermaid-catalog/`). `read_note(chunk_hash=, format=node)` on `mermaid_node` hits. Vault `mermaid-contract` tunables (`chunk_strategy`, `validation` hard/soft/off). `scratchpad(format=mmd)` workshop buffers. Search-eval fixtures for compliance catalog and work fenced diagrams. See [docs/contracts/mermaid-notes.md](docs/contracts/mermaid-notes.md).

### Fixed

- **Scratchpad promote** — JSON/YAML/MMD catalog paths write raw bytes (no OKF frontmatter wrapper); `write_note(scratchpad=)` ignores empty `content=`; `append_eof` merge path; bind_schema envelope atomicity docs.

## [0.15.2] — 2026-08-19

### Added

- **`patch_note(scratchpad=)`** — apply `ops` to spill buffer then 3-way merge-commit to `path` (markdown-only). MCP + `POST /v1/patch`. Shared `commit_session()` helper for scratchpad commit paths.

### Fixed

- **`patch_note` with `path` + place op** — early `bad_request` with tip to use place-only `patch_note(ops=[{op:place,…}], vault=…)` without `path`.

## [0.15.1] — 2026-08-18

### Fixed

- **Scratchpad frontmatter merge strips YAML comments** — mixed 3-way FM merges (both sides changed different keys) now clone the base `CommentedMap` and apply `yaml_rt` set/delete per field instead of rebuilding from plain dicts. One-sided verbatim fast path unchanged.

## [0.15.0] — 2026-08-18

### Added

- **`scratchpad` tool** — ephemeral workshop buffers under `~/.apo/scratchpads/`: `create` / `checkout` / `read` / `patch` / `validate` / `bind_schema` / `commit` / `discard` / `status`. Vault-free create/patch/read; `vault=` required for schema bind and commit. Primary schemas under `system/schemas/**/*.schema.json`; secondary `schema_type` via okf `type_profiles`. Cross-vault pins: `allow_foreign_schema` / `allow_cross_vault_schema` (default false). Section-tree + frontmatter 3-way merge on commit; `PROMOTED` forwarding pointer. Promote also via `write_note` / `append_note` (`scratchpad=`). MCP + `GET|POST /v1/scratchpad`. Dependency: `jsonschema`. See [docs/scratchpad.md](docs/scratchpad.md).

### Fixed

- **`yaml_rt` block-comment ownership** — stand-alone `#` comments immediately above a key now annotate that key (human model), not the predecessor. Deletes/edits no longer lop the wrong comments; nested map / sequence fixtures covered.

## [0.14.2] — 2026-08-18

### Fixed

- **RPC clients had no way to receive Apo's toolset-routing instructions** — the stdio MCP server hands this text to clients automatically as part of its `FastMCP(..., instructions=...)` handshake, but any client talking to the local RPC server instead (no stdio transport — e.g. the Hermes/Lyra memory-provider plugin) never received it. Extracted the shared text to `apo_engine.mcp_instructions.MCP_INSTRUCTIONS` (single source for both transports) and added `GET /v1/instructions` to serve it over RPC.

## [0.14.1] — 2026-08-18

### Fixed

- **`vault(action=project)` discarded every contract except usage-contract before rendering** — `vault_op`'s `project` action merged with `bodies=False` (strips parsed YAML from all contracts) and then re-attached full data for `usage-contract` only, via a helper whose own docstring said "other contracts stay summary-only." okf-contract, git-contract, telemetry-contract, search-contract, and local-web-contract were parsed and then thrown away before `render_desk_body()` ever saw them — only a bare `` `id` ← `path` `` line survived in "Contract inventory." `project` now merges with `bodies=True` directly; the now-dead re-attach helper is removed.
- **`write_habits` ids outside the built-in `okf_type` dialect rendered a dead-end stub** — any vault whose `write_habits` id wasn't in the hardcoded `_WRITE_HABIT_LINES` dict (e.g. a vault tagging notes by `memory_type` instead of `okf_type`) silently got `` - `{id}` — see usage-contract / apo-write-api. `` instead of real guidance. `write_habits` entries can now be `{id, text}` objects carrying vault-authored guidance directly, bypassing the dict; backfilled real entries for `task_router_threads` and `filter_memory_type`.

### Added

- **Projected desk body now surfaces usage-contract fields that were populated but never rendered**: `purpose`/`in_scope`/`out_scope` (§ Vault purpose & scope), `layout` (§ Folder layout), `frontmatter_floor` (§ Frontmatter floor), and `consult_vault_first`/`task_routing` (§ Vault directives) — the latter two promoted from an atlas-only convention into the canonical `docs/contracts/usage-contract.schema.yaml` template.
- **§ Type routing (OKF)** — a folder → `okf_type` → required-fields table rendered from each vault's okf-contract `path_rules`, truncated to fit `usage-contract.token_budget` (first real consumer of that previously-unenforced field).
- **§ Git safety** and **§ Telemetry privacy** — never-commit globs / sync block hook / restore drill from git-contract, and privacy allow/deny / retention from telemetry-contract, when present.
- **`local-web-contract` formalized**: `docs/contracts/local-web-contract.schema.yaml` template + `apo_engine.local_web_contract` loader (mirrors `search_contract.py`), giving it template/loader parity with the other lightweight contracts instead of being legacy-filename-only. Projected as § Local web browser when present.
- Projected body now names when `~/.apo/desk.yaml` is absent — `vault_roles`/`dual_write`/`workspace` were silently inert defaults with no signal in the rendered markdown (only in the JSON API's `desk_meta.source`).

**Upgrade:** no schema or config changes required — all additions are read from fields vaults may already have populated. Re-run `vault(action=project)` / `just desk-project` to see the fuller output.

## [0.14.0] — 2026-08-18

### Added

- **Optima Stage B merge** — `optima_contract` + `optima_merge` (`VaultMergeController`) tick from `apo-engine watch` after git-sync; gated by optima-contract `refresh.watch` and `OPTIMA_SYNC`. CLI: `apo-engine optima-merge`. Degrades to valid `current.yaml` when domain sources are missing. No `gws`/GCal in engine core. Idle ticks skip rewrite when only `synced_at`/`timestamp` would change; relative source paths are contained under vault roots.

**Upgrade:** Restart `apo-watch` (or `apo-engine watch`) so Optima vaults with `refresh.watch.enabled` pick up the merge tick. Desk `just optima merge` prefers the engine when installed.

## [0.13.3] — 2026-08-17

### Fixed

- **RPC dropped the connection on unquoted YAML dates** — an unquoted `timestamp: 2026-08-12` in note frontmatter loads as a `datetime.date`, which `json.dumps` cannot encode. The `TypeError` raised out of `_dispatch` and killed the handler thread *before any response was written*, so the client saw a reset socket rather than an error body. `_json_bytes` now serializes with a `default=` coercion (`datetime` / `date` / `time` → ISO 8601, other unencodable values → `str`), matching the `default=str` convention `core.py` already uses when storing frontmatter in the index. Indexed notes return frontmatter from the index, which was already string-coerced, so the failure only showed on paths that parse YAML live: reading a note the watcher has not indexed yet (an editor writes `date: 2026-08-17` and an agent reads it inside the debounce + embed window), and the 0.13.0 `ref=` catalog, which projects frontmatter straight from git blobs.

**Upgrade:** `systemctl --user restart apo-rpc` — no schema or config changes.

## [0.13.2] — 2026-08-17

### Added

- **`apo_admin list_refs`** — list reachable git heads/tags at the vault registry root for `ref=` discovery (`kind=heads|tags|all`). RPC: `POST /v1/list_refs`. Unknown `ref=` now names reachable heads and points at `list_refs` (jj colocated export habit). See [docs/contracts/git.md](docs/contracts/git.md). Fixes [#29](https://github.com/jenorris/apo/issues/29).
- **`search_notes(…, ref=)`** — FTS-only body recall at a reachable git tip (no embeddings / `chunk_hash`). Same streamed blob caps and LRU as the `ref=` catalog. Follow up with `read_note(path, ref=)`. See [docs/contracts/git.md](docs/contracts/git.md). Fixes [#31](https://github.com/jenorris/apo/issues/31).

### Fixed

- **`_TOOL_PARAM_HINTS` unique keys** — build the tool map via `_unique(**kwargs)` so a second `read_note=` is a SyntaxError (the 0.13.0 last-wins overwrite). Tests assert required params and AST-walk the source for duplicate keys. Fixes [#30](https://github.com/jenorris/apo/issues/30).

## [0.13.1] — 2026-08-17

### Fixed

- **`read_note` validation hints** — a duplicate `"read_note"` key in `_TOOL_PARAM_HINTS` overwrote the `snippet_chars` → `max_chars` hint (and the rest of the original map). CI failed on both hint tests.

## [0.13.0] — 2026-08-17

### Added

- **`ref=` catalog (read-only)** — `filter_notes(…, ref=)` and `read_note(path, ref=)` project frontmatter/YAML from a reachable git tip at the vault root (no per-branch embeddings). Cache: `ref_trees` / `ref_files` keyed by `tree_oid` (LRU 8). Writes reject `ref=`. See [docs/contracts/git.md](docs/contracts/git.md).

### Fixed

- **`ref=` catalog streaming caps** — `git cat-file --batch`, `ls-tree -z`, and `git log -z` are streamed (no unbounded `capture_output`); per-blob / listing / total size limits apply before retaining bodies; stdin write is threaded to avoid pipe deadlock; watchdog kills hung git; non-zero `cat-file` exit rejects partial catalogs. `read_blob` checks `cat-file -s` before `-p`.

**Upgrade:** Quit Cursor/Claude fully (Cmd+Q) so MCP reloads `ref=` on `filter_notes` / `read_note`.

## [0.12.2] — 2026-08-17

### Fixed

- **Idle watcher burned CPU permanently** — `apo-engine watch` sat at ~35% of a core with every vault quiet. Each vault watcher thread wakes about once per second, and two per-cycle calls did full work every time: `vault_project.maybe_reproject()` reloaded the vault registry (a usage-contract YAML parse per vault) and stat'd every contract file *before* its debounce gate, and the git-sync tick re-parsed the git contract and forked `git rev-parse --is-inside-work-tree` on every call. Cost scaled with vault count — ~24 ms + ~10 ms per vault per second, so a 10-vault desk had no idle state at all. Now: the drift scan is gated before it runs (`APO_DESK_POLL_GAP_S`, default 15 s; `force=True` still scans immediately), `load_git_contract()` caches on `(path, mtime_ns, size)`, and `is_git_work_tree()` TTL-caches its subprocess probe (`APO_GIT_WORKTREE_TTL_S`, default 300 s). Measured on a 10-vault desk: **34.7% → 0.9%** of one core idle. Indexing latency, git-sync behaviour and contract-change detection are unchanged (detection may lag by the poll gap; projection is advisory/return-only).

**Upgrade:** `systemctl --user restart apo-watch` (or restart your watcher) — no schema or config changes.

## [0.12.1] — 2026-08-17

### Changed

- **Comment-preserving YAML writes** — every YAML write site (catalog `.yaml` notes, Markdown frontmatter fences, YAML patch ops) round-trips through the new `yaml_rt` module (ruamel.yaml) instead of `safe_dump`. Comments, blank lines, quoting, flow style and block indentation survive a `set_field` / `delete_field` on another key (yq-v4 semantics). Deleting a key also drops the comments it owns (its inline comment and the block following it). Invalid YAML 1.1 timestamps (`2017-00-00`) still load as strings, PyYAML remains the fallback for documents ruamel refuses, and freshly built mappings emit exactly as before.

**Upgrade:** `pip install -e engine` (new `ruamel.yaml` dependency), then restart `apo-rpc` / `apo-watch`.

## [0.12.0] — 2026-08-15

### Added

- **Library scribe `flaws[]`** — soft OKF dual-emits structured `flaws` + prose `warnings`; write-path `format.trailing_ws` auto-fix (`status: fixed`); `vault(action=lint)` merges archival + note_lint detectors (links, usage floors, dialect, layout); opt-in `read_note(lint=true)`; `vault(stats)` KPIs `flaws.emitted` / `flaws.auto_fixed`. See [docs/library-scribe.md](docs/library-scribe.md).
- **Archival contract (suggest mode)** — vault `archival-contract` eligibility → structured `flaws[]` on writes and `vault(action=lint)` (folder/limit/offset). Agent applies `set_field` on src then `place`; `mode: auto` reserved (treated as off). See [docs/contracts/archival.md](docs/contracts/archival.md).
- Usage-contract write habits `address_flaws_on_write` / `lint_before_conclude` projected into apo-desk.

**Upgrade:** Quit Cursor/Claude fully (Cmd+Q) so MCP reloads tool schemas and `flaws[]` response fields.

## [0.11.3] — 2026-08-14

### Fixed

- **Bare `prepend` document start** — `patch_note` `op: prepend` without `heading` / `target` / `chunk_hash` inserts immediately after YAML frontmatter (or at line 0 if none), not at EOF. Headed prepend and bare `append` / `append_eof` unchanged. See [docs/patch-note-ops.md](docs/patch-note-ops.md).

**Upgrade:** Quit Cursor/Claude fully (Cmd+Q) so MCP reloads the engine.

## [0.11.2] — 2026-08-14

### Added

- **Vault-prefixed tool paths** — `path` / `folder` / `src` / `dst` / `items[].path` accept `vault_id:rel` (same grammar as desk citations). Successful responses add `qualified_path`. Writes are hard-gated to this MCP/RPC process registry (unknown prefix → `bad_vault`; prefix vs `vault=` conflict → `bad_request`). v1 patch batches must target a single vault.

**Upgrade:** Cmd+Q to reload MCP after pull. See [docs/multi-vault.md](docs/multi-vault.md).

## [0.11.1] — 2026-08-14

### Fixed

- **Empty collection-id index on rename** — if `index-{collection_id}.db` exists but has zero `files` rows, prefer a populated legacy alias (`index-meta.db` / `jeremy` / …) instead of stranding the vault on an empty db.

## [0.11.0] — 2026-08-14

Atlas PKB cutover — usage `vault_id` / docs / legacy index aliases track `atlas` (`~/Notes/Atlas`, `jenorris/atlas`). Compat still accepts legacy `meta`/`jeremy` index filenames.

**Upgrade:** Set `APO_DEFAULT_VAULT=atlas` (personal) after renaming the Meta folder; Workbench stays on explicit `APO_VAULT_PATHS`. Quit Cursor/Claude fully (Cmd+Q) so MCP reloads.

### Changed

- **Legacy index aliases** — `atlas` / `jeremy` / `meta` / `notes_global` resolve to the same pre-rename sqlite file when present.
- **Docs & examples** — multi-vault recipes and OKF/vault-tools paths use `~/Notes/Atlas` and `APO_DEFAULT_VAULT=atlas`.

## [0.10.0] — 2026-08-14

Path-list / collection-root vault discovery — no more `vaults.json` name map required. Tool-facing names come from each vault’s usage-contract `vault_id`.

**Upgrade:** Point MCP/watch at `APO_COLLECTION_ROOT` (parent of vaults) and/or `APO_VAULT_PATHS` / `--vault`, plus `APO_DEFAULT_VAULT` when more than one vault. `APO_VAULTS` still loads as a roots-only compat shim. Quit Cursor/Claude fully (Cmd+Q) after upgrade so MCP reloads. MCP and watch must share the same discovery env.

### Added

- **Path-list vault registry** — `APO_COLLECTION_ROOT` (parent directory of vaults), `APO_VAULT_PATHS` / MCP `--vault PATH`, and `APO_DEFAULT_VAULT` / `--default` replace `APO_VAULTS`/`vaults.json` as the preferred multi-vault config. Tool-facing names come from usage-contract `vault_id`. Watcher soft-removes vaults that leave the registry (index/deferred kept). See [docs/multi-vault.md](docs/multi-vault.md).

### Changed

- **`APO_VAULTS` compat shim** — JSON object keys and `collection` are ignored; roots (+ optional `index`) still load. Shim is skipped when `APO_COLLECTION_ROOT` or `APO_VAULT_PATHS` is set. Deprecation warning on stderr.
- **Default index path** — `~/.apo/index-{collection_id}.db`, with legacy `index-{vault_id}.db` (and `meta`↔`jeremy` alias) fallback when present.
- **Default vault resolution** — explicit → sole vault → unique `memory.default_vault` claim → fail if ambiguous (no sorted-first).

## [0.9.0] — 2026-08-13

Optional OTLP forwarding so Apo MCP tool calls land in the same local Jaeger stack as Cursor / just spans — additive to DuckDB habit KPIs.

**Upgrade:** `pip install -e ".[mcp,otel]"` (or add the `otel` extra to your install). Quit Cursor/Claude fully (Cmd+Q) after upgrade so MCP reloads. No schema change to existing tools.

### Added

- **OTLP span forwarding (optional)** — `record_call` now mirrors each privacy-redacted tool-use event as one OpenTelemetry span to an OTLP collector (Jaeger via otlp-mcp), **additive** to the DuckDB metrics store (which stays the queryable source for `vault(action=stats)`). Service `apo-mcp`, span `apo.tool`; the `trace_id` is derived from `conversation_id` the same way the Workbench Cursor hooks do, so Apo spans join the same Jaeger trace and nest under that conversation's session span. Span width reflects Apo's real in-process `duration_ms`, with `tool.name` / `vault_id` / `req_bytes` / `resp_bytes` / flags / `error_shape` attributes. Enablement: auto-on when `OTEL_EXPORTER_OTLP_ENDPOINT` is set, explicit `APO_OTEL_EXPORT=1|0`, or a vault telemetry-contract `otel.export` flag (precedence: env → contract → endpoint auto). Optional dependency — `pip install apo-engine[otel]`; no-op when the SDK is absent or the collector is down (best-effort, never raises, never blocks the tool or the DuckDB write).

## [0.8.1] — 2026-08-12

Search snippet quality — reranking always scored `full_texts` (untruncated), so `search_notes`'s `snippet_chars` preview was the only thing affected here; no ranking change.

### Changed

- **`search_notes` snippet construction** no longer takes a raw `text[:snippet_chars]` slice. For `section`-kind hits: embedded GFM tables collapse to a one-line `[table: N rows — col, col, …]` marker (that table's rows are already independently indexed as `table_row`/`table_header` chunks — raw pipe/dash markup in a prose snippet was pure redundancy); decorative markdown (bold/italic/heading marks/list bullets/blockquote markers/link syntax) is stripped from prose; cuts land on a whitespace boundary, never mid-word. `table_row`/`table_header` hits are never truncated — already-flattened `label: value` text, short and dense by construction.
- **Query-anchored excerpts** — `section`-kind hits that matched via the FTS5 keyword side of hybrid search now get a `snippet(chunks_fts, …)`-windowed excerpt around the actual matching terms instead of a chunk-prefix slice, so a match deep inside a large section is no longer invisible to the caller. Vector-only hits (no FTS match) fall back to the prefix pipeline above. No reindex needed — `chunks_fts` already stores the raw text `snippet()` reads.
- **`mcp_backend`'s `table_row` content cap** (240 chars) now cuts on a word boundary via the same helper, instead of a raw slice.
- **Storage-time text split (Phase 4)** — `chunks.text` (canonical: `read_note`, `content_hash`/`expected_content_hash` preconditions) stays byte-for-byte raw; a new `_index_text_for_embedding` derives a cleaned variant (same table-collapse/decoration-strip pipeline as the snippet work above) fed to the embedder and to `chunks_fts`, for `section`-kind chunks only. Wired into all three index-write paths: `_embed_and_store_pending` (full rebuild), `index_files` (incremental/watcher re-embed — also `reembed_one`/`reembed_batch`), and `ensure_fts`'s pre-FTS backfill (previously bypassed the split entirely via a raw `INSERT…SELECT id, text FROM chunks`; now routes the same transform through a registered SQLite scalar function so bulk backfill still avoids materializing chunk text in Python). Requires re-embedding to take effect on already-indexed vaults — `apo_admin(reindex, mode=rebuild, force=true)`.

Design note + phase plan: jeremy vault `projects/apo-pkb/search-snippet-optimization.md`.

## [0.8.0] — 2026-08-12

Vault data plane as the principal product story; desk/watcher hardening for multi-vault registries.

**Quit Cursor/Claude fully (Cmd+Q)** after upgrade so MCP reloads schemas and tool descriptions.

### Added

- **Watcher registry hot-add** — multi-vault supervisor re-reads `APO_VAULTS` on `wake-registry` (or registry file mtime) and spawns threads for newly registered vaults without a full bounce. `apo_admin(reload_config)` touches the wake file after refreshing the MCP vault map. Removals / root-or-index path changes still require a watcher restart.
- **Desk projection scoping** — `merge` / `project` trim `role_notes` and `pointers` to vaults present in the active registry (`APO_VAULTS` / `vaults=`).

### Changed

- **Positioning** — README hero and stack rank lead with the vault data plane (typed `.md`/`.yaml`, contracts, `filter_notes` / surgical writes); hybrid search is retrieval substrate. OKF remains the flagship optional contract, not the product name.
- **Session-audit domain vaults** — default derivation skips `grc` (and `audit`); GRC SoT remains git/PR. Explicit `dual_write.domain_vaults` still wins when set.
- **Single-vault `APO_VAULTS` file** — still runs the multi-vault supervisor (so a one-vault registry can hot-add a second vault later). Legacy no-`APO_VAULTS` single-root mode unchanged.

## [0.7.1] — 2026-08-11

Plan-shaped frontmatter: query and surgically update list-of-dict fields (e.g. Cursor `todos:`).

**Quit Cursor/Claude fully (Cmd+Q)** after upgrade so MCP reloads schemas. **No force reindex** — matching uses existing indexed frontmatter JSON.

### Added

- **`filter_notes` `$elemMatch`** — match notes where at least one dict in a list field satisfies all inner predicates (AND). Example: `{"todos": {"$elemMatch": {"status": "pending"}}}` or correlated `{"id": "x", "status": "completed"}`.
- **Dotted / selector `where` keys** — `{"todos.status": "pending"}` expands across list elements (single-field sugar). Multi-field correlation still requires `$elemMatch`.
- **`set_field` / `delete_field` path grammar** (Markdown + YAML) — map keys, list indices (`todos.0.status`), and id selectors (`todos[id=item-resolver].status`). Markdown frontmatter is parse → mutate → dump (no orphaned multi-line YAML under `todos:`). Structured `value` (list/dict) passes through on Markdown.

### Changed

- Markdown `set_field` no longer does scalar line-replace; FM fence may be reformatted by `yaml.safe_dump` (comments/whitespace inside the fence are not preserved).

## [0.7.0] — 2026-08-10

Catalog sort for frontmatter sweeps (archive-ready coldest-N, stale `last_checked`, memory-reflect).

**Quit Cursor/Claude fully (Cmd+Q)** after upgrade so MCP reloads schemas. **No force reindex** — sort uses existing indexed frontmatter.

### Added

- **`filter_notes` `sort=` / `order=`** — default remains `mtime` / `desc`. Pass a safe frontmatter key (e.g. `last_activity`) with `order=asc` for oldest-first catalog pages. Missing sort values sort last for both directions.
- **`filter_notes` `has_more`** — pagination parity with `history` / `search_notes` (`offset + len(notes) < total`).

## [0.6.4] — 2026-08-08

### Fixed

- **`watch.sh start`'s directory guard rejected valid multi-vault-only setups.** It checked `-d "$APO_NOTES_ROOT"` unconditionally, but `APO_VAULTS` (the multi-vault registry) supersedes `APO_NOTES_ROOT` per `.env`'s own comment — a host with only `APO_VAULTS` set (no `APO_NOTES_ROOT` at all, the normal multi-vault desk config) always failed with `Vault does not exist: unset` even though the registry was fine. The guard now checks `APO_VAULTS` (as a file) when set, falling back to the `APO_NOTES_ROOT` directory check only for legacy single-vault setups.

## [0.6.3] — 2026-08-08

Recovers `git_sync` from diverged branches without hand-editing the vault repo.

### Fixed

- **`git_sync` could get permanently stuck on a diverged remote.** `action=pull` is (and stays) fast-forward-only by design, so the moment another concurrent session's sync won the push race, every subsequent `pull`/`run` just re-blocked with the same "fetch first" rejection — `clear_block` reset the status flag but the underlying divergence was still there to hit again on the next attempt.

### Added

- **`git_sync action=rebase`** — explicit recovery for exactly that case: fetches, then replays local commits onto `origin/<default_branch>` so the follow-up push stays a fast-forward (no `--force` ever). On a rebase conflict it aborts back to the pre-rebase state immediately (working tree never carries `<<<<<<<` markers into a note the vault would otherwise index) and blocks, same "no auto-resolve of content" contract as the rest of `git_sync`. Reached via `apo_admin(action=invoke, name=git_sync, parameters={action: "rebase"}, confirm=true)`; `confirm=true` is required, same as `run`/`pull`.

## [0.6.2] — 2026-08-08

Telemetry collection alignment + durable watcher start.

### Fixed

- **`ToolMetricsMiddleware`** records the vault registry `collection` (not process-wide `default`), so `vault(action=stats)` sees the same bucket as writes.
- **`remap_default_collections_by_vault_id`** one-shot remediates historical `default` rows that already had a correct `vault_id`.
- **`watch.sh start`** double-forks into a new session (survives Cursor/agent shell teardown) and preserves caller `APO_VAULTS` / `APO_NOTES_ROOT` overrides across `.env` source.
- **`apo_engine.__version__`** synced to package semver (was stuck at `0.4.0` while pyproject was `0.6.x`).

### Changed

- MCP `_metrics_vault_for_args` returns `(vault_id, vault_root, collection)` for multi-vault desks.

## [0.6.1] — 2026-08-08

Bugbot follow-ups on the 0.6.0 table/ToC surface.

### Fixed

- **`read_note` on `table_row` / `table_header`** now returns the index `content_hash` (flattened row text), not a preamble section hash — so `expected_content_hash` from a row read matches search hits and patch preconditions.
- **Search hits include `table_id`** alongside `row_key` / `chunk_kind`, so multi-table notes can be patched without re-reading the file.
- **Table-contract `key_column`** is loaded from `system/contracts/table-contract.schema.yaml` and used when emitting `row_key` (and when resolving row ops).
- **`heading=` table locator** raises `table_ambiguous` when a section contains more than one table (was silently mutating the first).
- **Patch responses** attach fresh `content_hash` / `row_hash` keyed by `(table_id, row_key)` even on multi-table notes.

## [0.6.0] — 2026-08-08

Table awareness + document navigation. Markdown pipe tables now index as retrievable rows, `read_note` gains a table-of-contents mode and sibling hops, and `write_note`/`patch_note` accept structured (CSV/JSON) content. **Quit Cursor/Claude fully (Cmd+Q)** after upgrade so MCP reloads. **Reindex once** (`apo_admin` → `reindex(mode=rebuild)`) so existing notes emit table-row chunks.

### Added

- **Table row indexing** — each GFM table emits a `table_header` chunk plus one `table_row` chunk per data row, flattened with its heading breadcrumb + column labels (`Pacifica > Maintenance History — Date: 2026-06-07, …`) so natural-language queries hit the specific row. Search hits carry `chunk_kind` and `row_key`.
- **`read_note(mode=toc)`** — lean heading outline (title, level, `chunk_hash`, byte size) with no section bodies; the ToC-first → section fetch → row patch flow.
- **`read_note(sibling=prev|next)`** — hop to the same-depth section; responses include a `nav` cursor (`position`, prev/next `chunk_hash`) instead of always-on sibling arrays.
- **`read_note(format=json|row)`** — structured table payloads: `format=json` returns `{headers, rows}` for a section table; `format=row` returns `{columns, row_key, row_hash}` for a single row chunk.
- **Row-keyed `patch_note` ops** — `update_cell`, `update_row`, `append_row`, `delete_row`, `replace_table` (merge `replace|append|upsert`), `alter_table_schema`. Address rows by `row_key` + `table_id`/`heading`. Row edits **require** `expected_content_hash` or `expected_row_hash` (hard reject on stale). `alter_table_schema` requires `confirm=true`.
- **`write_note(sections=[…], frontmatter={…})`** — structured note assembly (XOR with `content=`); `content_type` `csv`/`json`/`table_json` sections serialize to GFM tables that index as rows.
- **Fuzzy CSV/JSON header mapping with ambiguity reject** — `replace_table` upsert/append maps incoming columns to existing ones; a tie or low-confidence match errors with `header_ambiguous` + per-column suggestions unless `allow_new_columns=true`.
- **`offset` + `has_more`** on `search_notes`, `history`, `backlinks` — cursor pagination for large result sets.
- **`APO_QUERY_PREFIX`** — query-side instruction prefix for asymmetric embedders (e.g. bge-m3); applied to the query only, never to indexed passages, and the cache keys on the raw query.
- **`core.reembed_one` / `core.reembed_batch`** — named watcher-only re-embed entry points; single-cell edits re-embed only the changed row via `content_hash` reuse.

### Changed

- **Unified section boundaries** — a new `markdown_sections` module is the single source of truth for hierarchical heading spans, so an index hit, a read, and a patch resolve to the *same* byte range (previously the indexer treated a `##` as owning its nested `###` bodies while the patch engine treated headings as flat siblings).
- **`patch_note` table ops default `strict=true`** and never mix with prose/frontmatter ops in one call.
- **Search-hit `content_hash`** now returns the full-chunk hash from the index (was hashing the snippet), so it is usable as a write precondition.

## [0.5.0] — 2026-08-07

MCP surface consolidation — **10 top-level tools**, **5 admin capabilities**. **Quit Cursor/Claude fully (Cmd+Q)** after upgrade so MCP reloads.

### Added

- **`read_note(chunk_hash=, force=, fields=)`** — absorbs `expand_section` / `expand_chunk`; one search→read anchor end-to-end.
- **`search_notes(folders=[])`** — multi-folder fan-out merge (XOR with `folder=`).
- **`vault(action=stats, days=)`** — habit KPI rollups (`folder_scoped_pct`, chunk-read ratio, validation tips) from embedded metrics.
- **`patch_note` place op** — `{op:place, src, dst, overwrite?, fields?}` replaces top-level `place_note`.
- **`reindex(mode=flush|rebuild)`** — merges `reindex_deferred`; legacy admin handler `reindex_deferred` one release.

### Changed

- **Top-level MCP count: 10** — removed `telemetry`, `expand_section`, `expand_chunk`, `place_note`.
- **Admin capabilities: 5** — removed `telemetry` rollup; operator observability → OTel + Jaeger (not Apo MCP).
- **MCP schemas strip alias params** — no `text`/`body`/`content`/`top_k`/`filters` on MCP (RPC keeps aliases one release).
- **`POST /v1/expand`** — delegates to `read_note(chunk_hash=)`; **`POST /v1/place`** → patch place op dispatch.
- **`POST /v1/telemetry`** / **`POST /v1/session_stats`** — deprecated; habits via **`POST /v1/vault` `action=stats`**.
- **Retired `just tool-stats` CLI** and **`LocalDeskMetricsBackend`** (`store.backend=local` maps to embedded).

### Removed

- Top-level MCP **`telemetry`** — use `vault(action=stats)` for habits; session traces via OTel hooks + Jaeger.
- MCP **`expand_section`**, **`expand_chunk`**, **`place_note`** — see Added migrations above.

### Migration cheatsheet

| Before | After |
|--------|-------|
| `expand_section(chunk_hash)` | `read_note(chunk_hash=…)` |
| `expand_chunk(…)` | `read_note(chunk_hash=…)` |
| `place_note(src, dst)` | `patch_note(ops=[{op:place, src, dst}])` |
| `search_notes` × N folders | `search_notes(folders=[…])` |
| `telemetry(action=efficiency)` | `vault(action=stats)` |
| `apo_admin` → `reindex_deferred` | `apo_admin` → `reindex(mode=flush)` |
| `just tool-stats` | `vault(action=stats)` or Jaeger UI |

## [0.4.0] — 2026-08-06

Desk agents + telemetry semver bump. **Quit Cursor/Claude fully (Cmd+Q)** after upgrade so MCP reloads. **Force reindex** all vaults after upgrade (`apo_admin` → `reindex` with `force=true`).

### Changed

- **`vault(action=project)` return-only** — removed `write`, CLI `--dry-run`, and `host`. Returns shared `body` + short `guidance` (non-prescriptive placement hint); agent chooses surface and frontmatter. Watcher no longer writes skill/rule files (logs when desk/contracts drift).

### Added

- **`apo_admin` meta-tool** — `list` / `describe` / `invoke` for engine ops (`memory_status`, `reindex*`, `reload_config`, `delete_note`, `tool_stats`, `git_sync`). Destructive invoke requires `confirm=true`. Replaces top-level admin tools and **`APO_MCP_LEAN`** (removed). Top-level MCP count: **15** (adds `expand_section`; `expand_chunk` deprecated alias). Tests: `engine/tests/test_apo_admin.py`.
- **Section-first markdown index** — one embed per heading section (no sub-chunk splits); search hits expose `file_bytes` / `section_bytes`; soft tips for large notes, sections, and preambles.
- **`expand_section(chunk_hash, force=false)`** — canonical read-more path with preview mode above `APO_SECTION_PREVIEW_BYTES` (8 KB default). `expand_chunk` remains a deprecated alias.
- **`vault(action=..., vaults=[…])` subset filter** — `list` / `contracts` / `describe` / `merge` / `project` all scope to a named subset of the registry (mutual exclusion with `vault=`; unknown names → `bad_vault`). `describe`'s empty-`vault=` default resolves against the filtered set, not the registry's true default. For a workspace whose desk projection should only ever mention some of the registered vaults (e.g. a persona workspace scoped to its own vault + one shared one). MCP `vault` tool + RPC `POST /v1/vault`.
- **Agent-habit wire compat** — `append_note`/`write_note` accept legacy `body=` alias; MCP instructions no longer say `body=text` (misread as kwarg). `patch_note` ops accept `set_field.path`→`field`, `replace_text.old_text`/`new_text`→`find`/`replace`. Validation hints + `agent-throughput.md` updated.
- **Telemetry `apo_version`** — each tool-call row stamps engine semver; `tool_stats` / `session_stats` expose `engine_version` + `by_version` rollups for cross-version burn-down.

- **MCP wire session context** — `SessionContextMiddleware` reads `_meta.apo/conversation_id` or `_apo.conversation_id` on each tools/call; strips `_apo` before validation; binds per-request contextvar for metrics (multi-session + remote-safe). RPC bodies accept the same fields. — [docs/contracts/search-contract.schema.yaml](docs/contracts/search-contract.schema.yaml): per-vault `default_exclude` globs for unscoped search and history browse. Loader: `apo_engine.search_contract`. Fan-out responses may include `default_exclude_by_vault`.
- **`vault-tools/`** — contract-gated batch mutators for vault corpora (OKF lint/fix/linkify/export pilot). Invoke with `--vault` / `VAULT_ROOT`; preflight requires `system/contracts/okf-contract*.yaml`. Thin vault Just binders call this toolkit; agents should not use vault roots as edit cwds. See [vault-tools/README.md](vault-tools/README.md). `just vault-tools …`.
- **Telemetry contract** — [docs/contracts/telemetry-contract.schema.yaml](docs/contracts/telemetry-contract.schema.yaml) + [telemetry.md](docs/contracts/telemetry.md). Vault-defined privacy for tool-use metrics (`paths: vault_relative` for optimization nodes). Engine honors `enabled: false`.
- **Lean MCP `session_stats` / `active_session`** — session-scoped rollups from `~/.apo/metrics.duckdb`; `by_path` when contract `expose_paths: true`. RPC `POST /v1/session_stats`. Admin `tool_stats` unchanged.
- **Contract-aware ingest** — `record_call` stamps `conversation_id` (``APO_CONVERSATION_ID`` or `active-session.json`), vault-relative `note_path`, heading, chunk_hash per telemetry contract.
- **`search_notes(vaults=[…])` fan-out** — hybrid search across named vaults (separate sqlite indexes), merge by score, stamp each hit with `vault`. Mutual exclusion with `vault=`. MCP + RPC `/v1/search`. See [docs/multi-vault.md](docs/multi-vault.md).
- **Usage `contribution`** — optional authoring dialect (`plain-md` \| `gfm` \| `obsidian-ofm`) + features/surfaces + orthogonal `render` (`none` \| `htmlize`) on [usage-contract.schema.yaml](docs/contracts/usage-contract.schema.yaml). `vault(project)` selectively loads usage-contract bodies and emits a per-vault **Contribution** one-liner into apo-desk (deep OFM/htmlize docs stay in pointers).
- **Region write preconditions** — `expected_frontmatter_hash` / `expected_body_hash` / `expected_content_hash` on `write_note` / `append_note` / `patch_note` (and per `items[]`). When `expected_mtime` is stale, FM-only or section/chunk writes still proceed if the untouched region matches. Same-process prior `read_note` / `expand_chunk` snapshots enable the FM/body split without extra args. Reads, expands, and search hits return the hashes.
- **`vault` tool** — lean-visible `list` / `contracts` / `describe` / `merge` / `project` for registry + contract discovery + desk overlay. Preferred live IR: `<vault>/system/contracts/`; legacy `system/config/*-contract.schema.yaml` still discovered. Engine OKF/git loaders prefer `system/contracts/` then legacy. Desk: `~/.apo/desk.yaml` ([docs/examples/desk.example.yaml](docs/examples/desk.example.yaml)). `project` is return-only — host places via `just desk-project-cursor` (Cursor index), `just desk-project-claude` (Claude full), or Hermes (`host=hermes|all`; `APO_PROJECT_HERMES`). MCP + RPC `GET|POST /v1/vault`. Contract payloads default to summaries; `full=true` includes YAML bodies. Watcher logs when desk/contracts change — re-run desk-project to render.
- **Usage contract template** — [docs/contracts/usage-contract.schema.yaml](docs/contracts/usage-contract.schema.yaml) (host-neutral vault usage IR; engine discovery/project only — not interpreted for search/write). Hermes guide: [docs/hermes.md](docs/hermes.md).
- **`history` browse digests** — `since` / `until` (date-only = America/New_York day bounds), `preview=first|last`, optional `heading=` chunk scope, `exclude=` globs, optional frontmatter `fields=`, and `chunk_hash` on each note.
- **Body-field aliases** — `append_note` accepts `content=` as alias for `text=`; `write_note` accepts `text=` as alias for `content=` (conflict → `bad_request`; soft `tip` when alias used).
- **Agent habit UX** — `read_note` / `expand_chunk` record path touches so follow-up writes tip literal `expected_mtime=<n>`; unscoped search tips include top-level dirs; search hits include float `mtime` beside ISO `modified`; MCP `search_notes` accepts `exclude=`; `tool_stats` rolls up `by_error_shape`.
- **`just tool-list`** — pure-Python lean tool count (no Node/`npx`).

### Fixed

- **Tool metrics middleware order** — `ToolMetricsMiddleware` sits outside `AgentValidationMiddleware` so schema rejects are recorded as `validation_error` + `error_shape` (was inner → raw `ValidationError`, empty `by_error_shape`). `_pydantic_errors` walks the `__cause__` chain (ToolError → FastMCP → pydantic) so shapes survive the rewrite.

### Changed

- **Tool metrics storage** — MCP tool-use analytics now live in `~/.apo/metrics.duckdb` (DuckDB). Legacy `~/.apo/tool-metrics-*.jsonl` files are imported once on first open, then deleted. `just tool-stats` / admin `tool_stats` rollups unchanged.
- **Git sync commit subjects** — empty/`auto` messages expand path-aware templates (`{path_count}`, `{top_folders}` / `{paths_summary}` plus time tokens). Agent `git_sync` `message` still wins as subject. Commits always include a capped `Paths:` body trailer.
- **`APO_YAML_MAX_CHARS` / `APO_YAML_OVERLAP`** — YAML catalog chunking only; markdown ignores legacy `APO_MAX_CHARS` splits.
- Search hits omit `start_line` / `end_line` from the agent-facing payload (still stored internally).
- Tool counts: lean **13** / full **20** (adds `session_stats`, `active_session`).
- **`APO_SEARCH_EXCLUDE`** — deprecated desk-wide fallback; per-vault search-contract preferred.
- `launchd-watch.sh` default embed backend aligned with engine (`ollama`).
- Share docs: real clone URL, Python 3.11+, Linux `watch-start`, Claude env example, lean health/`0 tools` troubleshooting, `/v1/vault` in local-rpc.

## [0.3.1] — 2026-08-03

### Fixed

- **MCP / schema copy** — remove desk dual-write (domain + session log) from product wire instructions and `patch_note(items=)` descriptions. Parallel mutators stay same-`vault=`; cross-role writes remain separate MCP calls. Desk dual-write stays in Cursor `mcp-apo.mdc` + Meta vault policy.

## [0.3.0] — 2026-08-03

Stable release — everything from rc1–rc6 plus the readiness-assessment hardening below.

### Added

- **YAML catalog notes** (from rc6) — `.yaml` / `.yml` are first-class indexed notes. Whole-file mapping → `files.frontmatter` for `filter_notes`; `read_note` / `write_note` / `patch_note(set_field|delete_field)` with dotted nested paths; OKF stamp/validate format-aware. Hybrid search embeds `title` / `description` / `okf_type` / `status` / `resource`. `append_note` and heading ops stay Markdown-only (`unsupported_format`). Machine contracts under `system/config/*-contract.schema.yaml` are ignored by default.
- **Search eval harness** — `apo-engine search-eval` / `just search-eval`: labeled YAML query sets (outside the repo) scored as hit@k / MRR@k through the real `ops.search` path. Example: `docs/examples/search-eval.example.yaml`; results + methodology: `docs/search-quality.md`.
- **Optional cross-encoder reranker** — `APO_RERANK=1` + `pip install -e '.[rerank]'` (fastembed ONNX, local). Rescores the fused pool (`APO_RERANK_POOL`, default 24) before the cut to `k`; responses set `reranked: true`; any failure falls back to fused order with a `warning`. Eval-measured as a marginal lift — see `docs/search-quality.md` before enabling.
- **`APO_SEARCH_EXCLUDE`** — default exclude globs for *unscoped* searches (e.g. `inbox/daily/* archives/*`; measured +8pts hit@5). Never applied to `folder=`-scoped or caller-`exclude=` searches; responses carry `default_exclude` when active.
- **CI + dev tooling** — GitHub Actions (Linux + macOS, py3.11/3.12), `just test`, `dev` extra (pytest). `engine/README.md` fixes `uv` editable installs (pyproject no longer reads `../README.md`).

### Changed

- **Embed-backend-down search degrades to BM25** with an actionable `warning` (MCP/RPC field + CLI stderr) instead of silently returning `[]`.
- **Nonexistent `folder=` warns** on `search_notes` / `filter_notes` (`results are empty by construction` + real top-level dirs) instead of a silent empty result.
- **Hermetic tests** — `APO_DEFERRED_DIR` overrides the `~/.apo` runtime dir; `tests/conftest.py` isolates queues, tool metrics, and the watcher PID probe per test. The suite never touches `~/.apo` or a real vault.
- **Tool metrics** — validation failures now record a privacy-safe `error_shape` (pydantic `type:loc` only, never values) for hint burn-downs.
- **Canonical index location** — docs/examples now recommend `~/.apo/index.db` over `engine/index.db` (multi-vault already defaulted there).
- **Docs truth pass** — README tool counts corrected to lean **10** / full **17** (contract-tested); `move_note`/`send_note` ghosts replaced by `place_note` in `docs/patch-note-ops.md`, contracts, and validation hints; `justfile` no longer hardcodes the Homebrew Ollama path.

## [0.3.0rc5] — 2026-08-03

### Changed

- **`append_note`**: `path` optional when `chunk_hash` is set (path derived from the index; optional path remains a guard).
- **`patch_note` ops**: `append` / `prepend` / `replace_section` / `replace_text` accept `chunk_hash` (or `scope.chunk_hash`) as target/scope; resolved to the innermost heading covering the chunk span.
- **Stale-hash fallback**: on `anchor_not_found`, if `path` + `heading` from the search hit are still present, retry by heading and return a soft `tip` to re-search.

## [0.3.0rc4] — 2026-08-03

### Changed

- **`place_note`** replaces MCP `move_note` + `send_note`: move when `src` is in the vault; copy host `.md` otherwise (`mode=move|copy`). RPC: `POST /v1/place`; `/v1/move` and `/v1/send` remain aliases.
- **`patch_note`** accepts multi-path `items[]` XOR single `path`+`ops` (removed separate MCP `patch_notes`; RPC `/v1/patch_notes` still works).
- **`git_sync`** demoted to admin (`APO_MCP_LEAN=0`). Auto sync still runs in the watcher.
- Lean **10** / full **17** tools.

## [0.3.0rc3] — 2026-08-03

### Added

- **`patch_notes`** — same-vault multi-path patch batch (`items: [{path, ops, expected_mtime?}]`, max 20). Continues on per-item failure (`partial` / `results[]`). MCP + `POST /v1/patch_notes`. Dual-write (domain + session log) still parallel `append_note` + `patch_note`. Lean **13** / full **19**.

## [0.3.0rc2] — 2026-08-03

### Removed

- **`recent_activity`** MCP tool and **`POST /v1/recent`** RPC alias — use `history` / `POST /v1/history` only. Lean was **12** / full **18** after this cut (before `patch_notes`).

## [0.3.0rc1] — 2026-08-03

### Added

- **Git contract sync** — opt-in `sync.enabled` in `git-contract.schema.yaml`: watcher debounce commit+push after Apo writes; idle scheduled `git pull --ff-only`; MCP/RPC `git_sync` (`status` \| `run` \| `pull` \| `clear_block`). Conflicts / non-ff / push reject → `blocked` + `.apo/git-sync-status.json`. Never force-push; enforce `never_commit`. Spec: Meta `projects/apo-git-sync/mvp`.
- Lean tool count **13** / full **19** (`git_sync` + then-still-present `recent_activity`).
- **Agent habit tips** — successful `search` without `folder=` returns soft `tip` to scope; second in-process write to the same path without `expected_mtime` tips to thread mtime. See `docs/agent-throughput.md`.

### Notes

- Release candidate for **v0.3.0**.
## [0.2.0] — 2026-07-29

### Changed

- **MCP façade** — lean tools delegate to `apo_engine.ops` (parity with local RPC); watcher-not-running tip on successful writes is shared. `engine/mcp/server.py` is a thin FastMCP layer (admin tools + resources stay local).
- **Published tool counts** — lean **12** / full **18** (docs + `just inspect` expectations).
- **`filter_notes`** — omitted `where`/`filters` defaults to `{}` (list notes without forcing an empty object).
- **`expand_chunk`** — returns `mtime` when the source file exists (chain into `expected_mtime`).
- **Onboard / lean diagnostics** — stop requiring lean-hidden `memory_status`; prefer smoke tools + write `warning` / `just watch-status`.

### Deprecated

- **`recent_activity`** / `POST /v1/recent` — still frozen aliases of `history`. Removal deferred from this release to **v0.3.0** (0.2.0 is the MCP façade cut). Prefer `history`.

## [0.1.2] — 2026-07-28

### Fixed

- **Duplicate section headers on append** — `append` / `prepend` / `replace_section` strip a leading markdown heading that repeats the section anchor (common MCP client misuse: `heading="## Session log"` plus the same line in `text`). EOF append is unchanged.

## [0.1.1] — 2026-07-26

### Fixed

- **Git contract active check** — detect work trees via `git rev-parse` so Meta-style subdirectory vaults (parent `.git`) and dedicated vault checkouts both activate `history(path=)`.

## [0.1.0] — 2026-07-26

First tagged release. Tool/schema surface is now versioned toward **v1**.

### Added

- **Git contract template** — `docs/contracts/git.md` + `git-contract.schema.yaml` (telegraph backup/remote expectations; vault live copies under `system/config/`).
- **`history` MCP / RPC tool** — browse by index mtime (same as former `recent_activity`); with `path=` and an active git contract (YAML + `.git`), returns **file-level** `git log` commits. RPC: `POST /v1/history`.

### Deprecated

- **`recent_activity`** / `POST /v1/recent` — frozen aliases of `history` through the **v0.1.x** line. Removal moved to **v0.3.0** (see 0.2.0 notes). Prefer `history`.

### Notes

- Git contract does not automate pull/push; engine loads YAML only to gate `history(path=…)`.
- Chunk/blame history is out of scope until a later release.
