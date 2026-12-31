# Upgrading Apo

What changes for each caller, and what to do about it. Release notes are in
[CHANGELOG.md](CHANGELOG.md); the 1.0 plan is [docs/release-1.0.md](docs/release-1.0.md).

## Who is affected

- **MCP agents and hosts** (Claude, Cursor, local models over HTTP or stdio)
- **Scripts calling `apo-local`**
- **The vault CLI `apo`** (and harnesses using `apo mcp`)
- **Plugin authors** importing `apo_engine` (for example apo-optima)

## 0.45 → 1.0 (in progress)

### Move to the 1.0 names on 0.45.2 first

From 0.45.2 the engine accepts and sends the 1.0 names next to the 0.45 ones,
so callers can switch before the engine does instead of on the same day:

These are steps on 0.45.2, not the 1.0 surface. The reply keys (`modified`,
`bytes`, `actual_modified`) carry into 1.0. The tools do not: 1.0 MCP removes
`filter_notes`, `graph_neighbors`, `append_note`, `patch_note` and the
`expected_*` guards, so on 1.0 use `query` (backlinks are the `links` view),
`edit_note` for appends and `if_match` for the write guard (see "MCP surface"
below).

| Do now on 0.45.2 | Instead of (refused or gone in 1.0) |
|---|---|
| `expected_modified=` / `--expected-modified` | `expected_mtime=` / `--expected-mtime` |
| read `modified` (float) from read and write replies | `mtime` |
| read `bytes` | `size`, `file_bytes` |
| read `actual_modified` from `stale_write` | `actual_mtime` |
| `filter_notes(sort="modified")` | `sort="mtime"` |
| `graph_neighbors(path, direction="in")` | `backlinks(path)` |
| `append_note(path, text, heading=, position=)` | `patch_note` ops `append`, `prepend`, `append_eof` |
| `heading=` on section ops | `target=` |

Each old name is counted (`write_guard.expected_mtime`, `filter_notes.sort_mtime`,
`mcp.backlinks`, `patch_note.append_ops`, `patch_note.target_alias`), so the
zero-deprecations week below now covers them, and `APO_STRICT_DEPRECATIONS=1`
refuses them. Reading `mtime` from a reply cannot be counted: search your
callers for it. Nested keys (search hits, `filter_notes` and `history` rows)
keep their 0.45 names until 1.0.

0.45 adds every new name and warns on every old one. 1.0 removes and flips.

### Before upgrading to 1.0

1. Run 0.45 with `APO_STRICT_DEPRECATIONS=1` for your launchd jobs and agents.
   Every deprecated call then behaves as 1.0 will (refused, or strict).
2. Watch `vault(request={action: "stats"})` → `deprecations`. When it shows zero
   for a week across MCP and CLI, you are ready.
3. Deploy the 1.0 vault CLI (`cli/apo.py`) together with the 1.0 engine. The
   0.45 CLI reads `mtime`, which a 1.0 engine no longer sends, so its writes
   would go out without a write guard (D11).

### MCP surface: SQL reads, universal writes (2026-12-16)

Breaking: 13 tools become 10.
- **Removed:** `filter_notes`, `graph_neighbors`, `history`, `patch_note`, `append_note` and `patch_table`.
- **Added:** `query` (read-only SQL), `edit_note` (JSON Merge Patch, `{old,new}` / `{after,new}` edits, append) and `edit_table` (one SQL statement on a GFM table).
- **Write guard:** `expected_modified` and the `expected_*_hash` params are replaced by `if_match=<etag>`. Reads and writes return `etag`.
  Pass it back unchanged: it is not always a number. One from a read that showed only part of a note ends in
  `-partial`, and `write_note` refuses to replace the note with it (`partial_read`). `move_note` without `if_match`
  returns a partial one, and `actual_modified` in a `stale_write` from an edit, move or delete is one too (a string).
- **`set_field`** keeps a numeric or boolean field's type when sent a string.

- **Added later (2026-12-16):** `edit_notes`, an all-or-nothing batch of `edit_note` changes (more tier, so `core` reaches it through `more_tools`). The surface is 11 tools. Host allow-lists that name tools need the new name.
- **Cross-repo links (from 0.45.2):** `graph_neighbors` resolved GitHub-URL links into other vaults; on 1.0 use `query(vaults=[...])` over `links` (`status='foreign'`, `target_vault`, `target`). `target` is a path in the other vault only when that vault is in `vaults`; otherwise it is the lowercase link key without `.md`.
- **Folder-scoped link fields follow moves:** `move_note` now rewrites `under:` / `folder_note:` ids, and refuses a move that takes the note out of the field's folder (`link_rewrite_failed`) instead of leaving the id dangling.
- **`move_note(overwrite=true)`** now keeps the replaced note's history sidecar, merged with the moved note's. Tooling that expected the old sidecar to vanish should read the merged one.

Deploy the vault CLI from the same release: it calls the 1.0 tools.
Migration table and rationale: [docs/mcp-1.0.md](docs/mcp-1.0.md).

### Scoped personas and read-only scopes (D18)

Additive. Nothing changes until you add the fields.
- **Personas** in `mcp-auth.json` accept `vaults`, `default_vault` and
  `read_only_vaults`. Before, a persona saw every vault on the instance.
- **Tokens-file entries** accept `read_only_vaults` (a subset of `vaults`).
- **New refusal:** `read_only_vault` from the mutating tools and `apo_admin`.
  Clients that branch on `vault_out_of_scope` should treat it the same way.
- **Config check:** `read_only_vaults` outside `vaults`, or without `vaults`,
  stops the server at start. A hot-reloaded tokens file with that error keeps
  the previous clients.
- **`ref=` refused for scoped clients** (tokens and personas): `read_note` and
  `search_notes` with `ref=` now fail with `vault_out_of_scope`. Git tip reads
  resolve paths from the repository top and could reach a sibling vault in the
  same repository. Unscoped clients keep `ref=`.
- **Identity tokens:** a persona's `apo_vaults` / `apo_default_vault` /
  `apo_read_only_vaults` claims now come only from `mcp-auth.json`. Any such
  claim in the IdP token is dropped.

- **Stricter scope config (security review, 2026-12-16).** Before, these
  loaded as unscoped clients (every vault); now they stop the server at start
  (a hot-reloaded tokens file keeps the previous clients):
  - `default_vault` without `vaults`;
  - a near-miss scope key in a tokens-file client or persona: `vault`,
    `Vaults`, `readonly_vaults`, `read_only_vault`, `read_only`, `scope`, or
    any other key containing `vault`, `scope` or `readonly` that is not
    `vaults` / `default_vault` / `read_only_vaults`.
  Fix the key name, or delete it to stay unscoped.
- **Refused names (L4).** A token client named `mcp`, `cli` or `apo` (any
  case), a persona `history_name` with one of those values, and a persona
  `history_name` equal to a token client name (when `APO_MCP_TOKENS_FILE` and
  `APO_MCP_AUTH_CONFIG` are both set for the process) are config errors. Those
  names are what history sidecars record for unauthenticated writes, so a
  milestone could not tell them apart. Rename the client or alias.
- **Scoped prefixes:** a `<name>:` prefix that is not a registered vault is now
  refused with `vault_out_of_scope` for scoped clients (was `bad_vault`).
  `search_notes` with `vaults=[...]` and a prefixed folder outside that list is
  refused with `bad_request` for every caller (it used to search that vault too).
- **Token rescope reply** gains `read_only_vaults_dropped` when read-only
  vaults left the scope.
- **Repeat tip:** on an HTTP instance, a call with no conversation id and no
  authenticated caller no longer gets `repeat_of` / `tip`.

Reference: [docs/multi-vault.md](docs/multi-vault.md#vault-scoped-clients-tokens-and-personas).

### Stricter edits and safer tables (2026-12-23)

- `edit_note` and `edit_notes`: each entry in `edits` needs `new` as a string. A missing,
  null or misnamed `new`, an unknown key, or a non-boolean `all` is `bad_request`; it used
  to delete the matched text or write `None`. Send `""` to delete.
- `heading` now also limits `{after, new}` edits, and `position: "start"` without a
  heading puts the text at the top. Both were ignored.
- `frontmatter_patch`: names inside an object are plain keys. `{"meta": {"b.c": 1}}` sets the key `b.c`;
  it used to nest `c` under `b`. Send `{"meta": {"b": {"c": 1}}}` or the top-level path `{"meta.b.c": 1}` for that.
- `frontmatter_patch`: `null` for a missing key and `{}` for an existing mapping do nothing.
- `edit_table`: comparing a column with a number is numeric. Statements that worked around
  text comparison (`CAST(Qty AS INTEGER) > 1`) keep working. Any other text expression
  compared with a number is refused until it is wrapped in `num(...)`.
- `query` with more than 10 indexed vaults needs `vaults=[…]`. A vault without an index is
  skipped unless you name it.
- Notes inside folders whose name starts with a dot (`.obsidian`, `.trash`) are no longer
  indexed. The watcher drops them on its next pass.
- `apo` (CLI): a folder's `.apo/engine.json` no longer receives `APO_MCP_TOKEN` when it
  names another machine. Set `APO_MCP_URL` to use that engine.
- Pull and reinstall together (`uv sync`, or `just setup`), then restart the servers and
  watchers. An install with old metadata now loads the built-in extensions anyway and logs
  a warning.
- Stop every Apo process (watcher, MCP servers, agent-spawned `apo-mcp`) before starting the
  new version. Note locks went from 256 files to 64, so a 0.45.2 process and a newer one do
  not reliably exclude each other: a git-sync commit could catch a half-done batch or move,
  and two writers could overwrite each other's edit to one note.

### Landed on `develop` (1.0.0.devN)

- **D1** `patch_note` is strict by default: one failed op undoes the call, and
  ops that had applied report `status: "rolled_back"`. `strict=false`
  (`apo-local patch --no-strict`) keeps best-effort; `patch_note.partial_default`
  is gone.
- **D2** `write_note` over an existing note (Markdown or JSON) without
  `expected_modified` (`expected_mtime` before D11), a region hash or
  `overwrite=true` is refused: `error: "overwrite_unconfirmed"` with
  `actual_modified` and the file's hashes, so
  a deliberate retry needs no extra read. For a note over 32 KB
  (`APO_FILE_PREVIEW_BYTES`) the refusal carries neither, nor does
  `write_note`'s `stale_write`: read it with `force=true` first. `write_note.blind_overwrite` is gone.
- **D3** `patch_note` has no `place` op: it is out of the published schema, and
  a call that sends one gets `error: "place_removed"`. Move with `move_note`;
  copy in from the host or another vault with `apo_admin invoke import_note`.
  `patch_note` requires `path` and `ops`. Lint `suggested_op` for archive and
  misfiled notes is now `{tool: "move_note", src, dst}`.
- **D4** `vault` is read-only (`readOnlyHint: true`). Its `lint` action drops
  `fix`/`confirm`, and `clone` is gone. Over MCP the published `vault` schema
  has neither, so the host gets a schema `ToolError`; the in-process and CLI
  routes reply `error: "moved_to_admin"`. Use `apo_admin invoke lint_fix` and
  `vault_clone`. `apo_admin delete_note` is gone: use the `delete_note` tool.
  `apo_admin` has 10 capabilities. Hosts may now auto-allow `vault`.
- **D5** The hidden tool aliases `read`, `search`, `write`, `append`, `patch`
  and `filter` are gone, with `APO_MCP_LIST_ALIASES`. A call to one is refused
  with the `*_note` name to use. The vault CLI (`apo`) keeps its own verbs.
- **D6a** Reply keys renamed, see **Reply keys** below.
- **D6b** Keys that carry no information are omitted: `failed: 0`,
  `partial: false`, `enforcement: "off"`; `qualified_path` when only one vault
  is registered; search hits' ISO `modified` (use `mtime`) and `heading_level`;
  toc rows' `chunk_kind` when it is `section`. Read a missing key as its default.
- **D7** A refused call (`ok: false`) also sets the MCP `isError` flag. The
  reply body is unchanged, so its `error`, `message` and recovery fields still
  arrive. `apo-engine call` exits 1 on `isError` after printing the
  reply; the vault CLI reads the reply either way.
- **D8** Unscoped `replace_text` edits the body only. Text found only in the
  frontmatter is `match_not_found` with a pointer to `set_field`;
  `body_only=false` restores whole-file replace. `history(path=)` with
  `since`, `until`, `preview`, `heading`, `exclude` or `fields` is refused
  (`bad_request`), and its reply says `mode: git|modified` (was `source`).
- **D9a** `apo_admin memory_status` (use `status`, 9 capabilities), the
  `memory://vaults` resource (use `apo://vaults`), and the venv-only `apo`
  console script (`apo_engine.cli_apo`) are gone. The `apo` on PATH is the
  vault CLI, as before.
- **D9b** Pre-1.0 environment names are no longer read. An `APO_*` old name
  that is still set stops the process at start with the rename:
  `APO_COLLECTION` → `APO_RUNTIME_COLLECTION`, `APO_COLLECTION_ROOT` →
  `APO_VAULTS_ROOT`, `APO_OKF_PROFILE` → `APO_OKF_CONTRACT`, `APO_MAX_CHARS` →
  `APO_YAML_MAX_CHARS`, `APO_OVERLAP` → `APO_YAML_OVERLAP`. `WATCH_INTERVAL` and
  `WATCH_RECONCILE_INTERVAL` are ignored (use `APO_WATCH_*`). `apo_admin status`
  drops `deprecated_env`.
- **Large notes are previewed.** `read_note(path)` on a note over 32 KB
  (`APO_FILE_PREVIEW_BYTES`) whose body has repeated section headings returns
  the intro plus the newest sections that fit about 8 KB. That is the last ones,
  or the first ones when the titles are dates in descending order. The reply
  carries `preview_truncated: true`, `sections_shown`, `sections_total` and a
  `tip`. It has **no `mtime` or region hashes** and does not count as a read for
  write proofs, so a partial read cannot back a `write_note` that replaces the
  note. Pass `force=true` for the whole body (as before, with `mtime` and hashes).
  The same rule covers a truncated section: a `heading=` or `chunk_hash=` read
  that returns `preview_truncated: true` carries no `modified`, no region hashes
  and no read record. `mode=toc`, line ranges, `max_chars`, `raw` and
  `lint=true` reads are unchanged. Do now: callers that read a large note or
  section in full to rewrite it pass `force=true`.
- **Newer dated sections rank first.** When a search query names no date
  (`YYYY-MM-DD`, `YYYY-MM` or a year), hits from one note whose section titles
  start with a date, and whose score is within 80% of that note's best dated hit,
  are put newest first in the slots they already hold. Each slot keeps its score.
  Other hits keep their places. A query with a date ranks as before. The search
  fetches `k` extra candidates for this. When the per-note diversity cap (`APO_RESULT_DIVERSITY_CAP`, 2) is full and
  the note's newest dated section waited in overflow, that section joins the
  results right after the note's best dated hit (one extra slot per note, same
  80% band), so a short thread's latest restatement is not left out. No reply keys change; only the order
  can. Do now: nothing, unless a caller relies on the oldest dated section coming
  first. Add the date to the query then.
- **Long outlines are paged.** `read_note(mode=toc)` on a note with more than
  60 headings (`APO_TOC_MAX_ENTRIES`; never fewer than 30) returns the first 10
  and last 20 entries in `toc`, plus `toc_total`, a `tip`, and `toc_groups`. Each
  group (`first`, `last`, `count`, `start_line`, `end_line`) stands for up to 50
  of the omitted headings. To get the next page, pass a group's range:
  `read_note(path, mode=toc, start_line=, end_line=)`. That reply lists only the
  headings inside the range and adds `toc_total`. Shorter outlines, and the
  shape of each entry, are unchanged. If a caller needs every heading of a long
  note, it now pages through the groups.
- **D11 One name per concept in replies** (no dual-emit, no warning first):
  - File size is `bytes` everywhere (`read_note`, `search_notes` said `file_bytes`).
  - Modified time is `modified`, a float epoch, everywhere. Writes, reads and
    search said `mtime`; `filter_notes` and `history` rows said `modified` as an
    ISO string, now a float.
  - The write guard parameter is `expected_modified` on every tool and in
    `apo-local` (`--expected-modified`). MCP refuses `expected_mtime` and names
    the new argument. Stale-write replies carry `expected_modified` /
    `actual_modified`.
  - `filter_notes(sort="modified")`; `sort="mtime"` is refused with the new name.
  - Advice is always `tip` (the history-sidecar hint joins it with ` | `).
  - `patch_note` result rows carry `op_index` (int) and `op` (the op name), as
    `patch_table` rows do. They used to carry the index in `op`.
  - `bad_action` is now `bad_request`.
  - Update scripts and prompts that read `mtime` / `file_bytes` or pass
    `expected_mtime`. The vault CLI `apo` from this release reads `modified`.
- **D12 Duplicate surface removed** (1.0 ships the new surface only):
  - `backlinks` (MCP tool, `ops.backlinks`, `apo-local backlinks`): use
    `graph_neighbors(path, direction="in")`. Its edges carry `from`, `kind`,
    `status`, `line` and `text`, and work for links to notes that do not exist
    yet; the source note's title is no longer returned. 13 MCP tools.
  - `patch_note` ops `append`, `prepend`, `append_eof`: use
    `append_note(path, text, heading=…, position="end"|"start")`.
  - The `target` alias for `heading` on `replace_section`.
- **D13 `apo-engine call|tools`** (the Go `apo-remote` until D22) refuses `--server`, `--token`,
  `APO_SERVER_URL` and `APO_TOKEN` with the new name (`--server-url`,
  `--bearer-token`, `APO_MCP_URL`, `APO_MCP_TOKEN`), as the engine does (D9b).
- **Errors that are not `{ok:false}`.** A retired tool name, an argument the
  schema rejects (unknown key, wrong type), the core toolset's `call_more`
  guard and a vault-scoped token's `vault_out_of_scope` refusal fail at the
  protocol level: the host gets a text `ToolError`
  (`isError=true`), not a JSON reply with `error`. Every other refusal is
  `{ok:false, error, message}`.
- **History sidecars** (docs/contracts/history-sidecar.md). Files named
  `*.history.yaml` are engine-managed: the index skips them and the write tools
  refuse them (`engine_managed`). Rename any of your own files that use that
  suffix before upgrading. Writes to notes the contract classes as `living`
  stamp a milestone in `<stem>.history.yaml`; `move_note` and `delete_note`
  carry or remove it; `history(path)` adds `milestones` and `read_note` adds
  a line to `tip`. Only Markdown notes have sidecars. With no `class` in the OKF
  contract nothing is stamped.
- **`patch_table`** publishes `strict=true` as its default (the engine already
  ran table ops strict). `strict=false` now applies the rows that succeed and
  reports `partial`, as `patch_note` does.
- Warnings joined in one reply use ` | ` throughout (the watcher tip used `; `).
- **D14 Links follow moves.** `move_note` rewrites every in-vault link the
  move would break or retarget: wikilinks by path, relative Markdown links,
  link fields in frontmatter and YAML notes, and the moved note's own relative
  links. A link that still resolves (for example `[[name]]` after a folder
  move) is left as written; `#heading`, `|alias`, `\|` in tables, `!` embeds,
  `%20` and `<…>` are kept. If the move makes a name ambiguous, those links get
  the full path. The note, its history sidecar and every rewritten note change
  in one transaction: on any failure nothing changes (`io_error`), and a crash
  is rolled back by the next move or watcher start. If a link cannot be
  rewritten safely the move is refused (`link_rewrite_failed`, with
  `problems`). The reply adds `links_rewritten: [{path, links}]` (omitted when
  none), `links_retargeted` (with `overwrite=true`, links that named the
  replaced note) and `links_not_rewritten` (links from other vaults). Pass
  `rewrite_links=false` for the 0.45 behaviour.
- **Agents can change the OKF type registry, with confirmation.** New admin
  capability `apo_admin invoke okf_types` (`list`, `add_type`, `rename_type`,
  `add_rule` for soft rules), validated and dry-run first, applied in one
  transaction (10 admin capabilities). Contract writes through note tools stay
  refused, and the refusal now names this route. Writes with a type the
  contract does not name get `type.unregistered`; a case-only variant gets
  `type.spelling`. See docs/contracts/okf-types.md.
- **Writers outside the ops layer take note locks.** `lint_fix`, hygiene,
  `okf fix`, `okf linkify` and `contracts migrate` rewrite each note under its
  lock and re-fix it from current text if an agent changed it meanwhile; a note
  still busy after `APO_NOTE_LOCK_WAIT_S` (10 s) is skipped and listed
  (`skipped_busy` on `lint_fix`). Git sync runs merge, rebase and commit under
  every note lock, rolls back crashed move transactions first, and never
  commits engine staging files; if writes do not finish within
  `APO_SYNC_LOCK_WAIT_S` (30 s) it returns `error: "busy"` (not a block) and
  retries. `pull` is now `git fetch` then `git merge --ff-only @{u}`.
- **Git sync rebases after a lost push race and probes blocked vaults.** Both
  are on by default. The first start after upgrading probes any vault that is
  already `blocked`: it commits pending notes, fetches, rebases or
  fast-forwards, and pushes. To keep the old behaviour, set
  `sync.self_heal: false` in the vault's git contract. `doctor` now exits 1
  while a vault is blocked ([docs/contracts/git.md](docs/contracts/git.md#self-heal)).
- **Vault-scoped tokens** (`apo_vaults` claim) can call `move_note` and
  `delete_note`; `src`, `dst` and `path` prefixes are checked against the token's
  vaults. 0.45 scoped clients moved notes with the `place` op, which D3 removed.
  Scoped tokens work with either toolset: a tool run through `call_more` gets the
  same scope checks as a direct call.
- **History milestones name the caller, and can carry a cause (D15–D17).**
  - `author` on a new milestone is the bearer-token client name, or
    `<persona>:<email>` for an OIDC persona, instead of `mcp`. Stdio, loopback
    and the CLI still write `mcp` / `cli`. Same-day edits by two callers now get
    two milestones. Sidecars are often committed to git: to keep emails out of
    them, give the persona a `history_name` in `mcp-auth.json`
    (`"history_name": "Game Master"`), which is written instead.
  - `type_profiles.<T>.history_every: [fields]` (opt-in): a change to a listed
    field always starts a new milestone, so A → B → C keeps B.
  - `write_note`, `edit_note`, `edit_table` and `move_note` take an optional
    `cause` (vault-relative path of a record note, such as an event, or its bare
    title when exactly one note has that name, or `vault:path` for a record in
    another registered vault). The write is refused with `bad_cause` before
    anything changes when it does not resolve or names a living note.
    `query` has `milestones.cause`: a path in the written vault, or
    `vault:path` for another vault. Readers that join `milestones.cause` to
    `notes.path` must split a `vault:` prefix.
  - Sidecar format `"0.2"`: optional milestone keys `cause` and `as_of`
    (reserved; never written in 1.0). 1.0 reads `"0.1"` files and rewrites the
    header on the next stamp, so nothing needs migrating. A 0.45 engine's lint
    reports a `"0.2"` sidecar as `history.sidecar_invalid`: do not run 0.45
    against a vault a 1.0 engine has stamped.
- **D19 Query expansion removed** (no 0.45 warning). `search_notes` no longer
  takes `expand` or `intent`: a call that sends either fails schema validation
  (a protocol-level `ToolError`). `apo-local search --expand/--intent`,
  `APO_QUERY_EXPAND`, `APO_QUERY_EXPAND_MODEL`, `APO_QUERY_EXPAND_TIMEOUT`,
  `APO_QUERY_EXPAND_KEEP_ALIVE` and `just setup-query-expand-model` are gone;
  the env names are ignored. Drop the arguments; plain `search_notes` is the
  same hybrid search. The `apo-query-expand` Ollama model can be removed
  (`ollama rm apo-query-expand`). `search_notes` is 224 chars smaller.
- **D25 Hints.** Replies carry `hints[]` instead of `tip`, `flaws`,
  `flaws_total`, `suggestions` and the query `hint`; there is no dual-emit.
  Each hint has `code` and `why`, and optionally `confidence` (absent means
  `medium`), `source` (absent means `core`), `suggested_op`, `path`, `matches` and
  `status: fixed` (a former flaw's `message` is `why`; its `severity` becomes
  `confidence`). At most `APO_HINTS_MAX` (default
  3) actionable hints per reply, with `hints_more` counting the rest; applied
  fixes are always listed. `vault(action=lint)` lists `hints` with
  `hints_total`. Refusals carry `hints` (`path.did_you_mean` with a `read_note`
  call) instead of `suggestions`; near headings and table columns, which were objects in
  `suggestions`, are the `matches` of one `heading.did_you_mean` or
  `column.did_you_mean` hint. The `read_note` history tip is now the
  `history.recorded` hint, with a `query` `suggested_op` (not on `mode=toc`). Callers that read
  `tip` or `flaws` from replies: read `hints`. The vault CLI already does.
- **D24 Extensions (S6).** No runtime change. Core no longer refuses writes to
  `*.history.yaml` only when history is loaded: it refuses them always, so an
  agent cannot plant a sidecar that history would later read. For test
  authors: mark tests that need an extension with
  `@pytest.mark.extensions(...)`; `just test-core` runs core alone.
- **D24 Extensions (S5).** `history` is an extension. Modules moved:
  `history_sidecar`, `history_stamp`, `history_migrate` →
  `apo_engine.ext.history.*`; core asks through `apo_engine.note_history`.
  Without `history`: nothing is written beside notes, `cause=` refuses with
  `extension_disabled`, `milestones`/`fields_at` are empty, and
  `apo-engine history` is absent. The git extension now contributes the
  instructions' `ref=` sentence (the text is unchanged with it loaded). With
  extensions off, the `query` description and extension-owned parameter
  descriptions are shorter; tools and parameters are unchanged.
- **D24 Extensions (S4).** `okf` is an extension. Modules moved: the
  `apo_engine.okf` package → `apo_engine.ext.okf`; `okf_cli`, `okf_types_admin`,
  `type_registry`, `type_discovery`, `type_profiles` → `apo_engine.ext.okf.*`.
  Core asks about typed notes through `apo_engine.concepts` (`process_concept`,
  `get_contract`, `prepare_ops`, link-field helpers). Without `okf`: no stamping
  or type validation on write, default link fields (the link-field fingerprint
  changes, so the watcher re-extracts links once), empty
  `types`/`within`/`edges` views, `vault(action=types|okf_dry_run)` and
  `apo_admin okf_types` refuse with `extension_disabled`, and `apo-engine okf`
  is absent.
- **D24 Extensions (S3).** `lint` is an extension. Modules moved: `note_lint`,
  `hygiene_apply`, `archival_contract`, `skill_registry` →
  `apo_engine.ext.lint.*`; the `vault(action=lint)` sweep moved from `ops_vault`
  to `apo_engine.ext.lint.vault_lint`. Core keeps `apo_engine.flaws` (`Flaw`,
  `suggest_fields`, `extract_flaws_metrics`), `apo_engine.frontmatter_repair`
  (`apply_invalid_yaml_fix`) and `note_shape`; `note_lint` still re-exports the
  first two. Without `lint`: writes are not auto-formatted and carry no corpus
  `flaws[]` (the frontmatter repair still runs), `vault(action=lint)` and
  `apo_admin lint_fix` refuse with `extension_disabled`, and
  `read_note(lint=true)` adds a `warning`. Write replies now list lint's flaws
  before OKF's unregistered-type and computed-field flaws.
- **D24 Extensions (S2).** `git` and `mermaid` are extensions. Modules moved:
  `git_sync`, `git_contract`, `git_catalog`, `ref_catalog` →
  `apo_engine.ext.git.*`; `mermaid_contract`, `mermaid_index`,
  `mermaid_markdown`, `mermaid_parse`, `mermaid_validate` →
  `apo_engine.ext.mermaid.*`. Without `git`: `ref=` on `read_note` and
  `search_notes`, and `apo_admin` `git_sync` / `list_refs`, refuse with
  `extension_disabled`; the watcher runs no git sync. Without `mermaid`: diagram
  rows are not indexed (reindex after changing it), `.mmd` notes index as plain
  text, `format=node` warns.
- **D24 Extensions (S1).** `auth`, `rerank`, `telemetry` and `projection` are
  extensions, loaded by default. Their modules moved: `apo_engine.mcp_auth`,
  `token_admin`, `token_admin_http` → `apo_engine.ext.auth.*`; `rerank`,
  `search_eval` → `apo_engine.ext.rerank.*`; `tool_metrics`,
  `tool_metrics_middleware`, `metrics_backend`, `otlp_backend`,
  `telemetry_ops`, `telemetry_contract` → `apo_engine.ext.telemetry.*`;
  `host_projection`, `vault_project`, `vault_desk` → `apo_engine.ext.projection.*`.
  The session-id helpers (`conversation_id_from_env`, `active_session_path`)
  moved to `apo_engine.session_context`. With an extension excluded by
  `APO_EXTENSIONS`, its vault actions refuse with `error: "extension_disabled"`
  and `extension: <name>`, its `apo-engine` subcommands are absent, and the HTTP
  server refuses to start if `APO_MCP_AUTH` is set without `auth`.
- **D24 Extensions (S0).** `apo_admin status` gains an `extensions` object
  (`selection`, `loaded`, and `skipped` when any were skipped). New env
  `APO_EXTENSIONS` (`all` default, `none`, or names). Nothing is an extension
  yet, so behavior is unchanged; later steps move features behind it
  ([docs/extensions.md](docs/extensions.md)).
- **D22 Go client removed.** `apo-remote`, `client/`, its Docker image and
  `just client-install` are gone, and `APO_REMOTE_BIN` is not read.
  `apo-engine call <tool> [--args '<json>']` and `apo-engine tools` do the same
  job over stdlib HTTP, with the same flags (`--server-url`, `--bearer-token`),
  env (`APO_MCP_URL`, `APO_MCP_TOKEN`), JSON output and exit 1 on `isError`.
  `apo-remote search|read|append` → `apo search`, `apo read`, `apo insert`, or `apo-engine call`.
  Delete the old binary: `rm ~/.local/bin/apo-remote`.
- **D21 `APO_VAULTS` is supported.** No change to how it loads: it is still
  read only when `APO_VAULTS_ROOT` and `APO_VAULT_PATHS` find nothing. It no
  longer prints a stderr note, and docs stop calling it a legacy shim.
- **D23 Deprecated config removed.** `sync.on_block_command` in a git contract
  is not read (0.45 already ignored it with a warning); set
  `APO_GIT_SYNC_ON_BLOCK_ARGV` in the watcher's environment instead
  ([docs/contracts/git.md](docs/contracts/git.md#block-hook)) and delete the
  key, which contract lint now reports as unknown. `APO_SEARCH_EXCLUDE` is not
  read: a vault with no search contract gets no default exclude, so move the
  globs to that vault's `system/contracts/search-contract.yaml`
  (`default_exclude`).
- The `query` description is up to 52 chars longer (stop rule names an
  evidence budget). Hosts that cap total tool-schema size: the 1.0 surface
  stays under 15,500 chars. No call changes.
- `query` replies: `index_lag` lists only vaults that lag (`{}` when every
  vault is current), so read `index_lag.get(<vault>)` rather than indexing it.
  `cells_cut` appears when text cells were cut (`fm` at 600 chars, other cells
  at 2,000); `read_note` gives the full text.
- `query` has a `fields_at` view (prototype): a field's value on a past date,
  rebuilt from `milestones`. It needs `as_of='YYYY-MM-DD'` in the `WHERE`.
- OKF contracts can mark containment for the `within` view (`contains: true` on
  a `link_fields` entry, or `containment_kinds:`) and declare
  `edge_kinds: [{from, to}]` pairs for the `edges` view. `route_from` /
  `route_to` keep working.
- `read_note` adds `history_hint` when the note has milestones.
- `edit_note`, and a `write_note` overwrite, that change `title` add a
  `warning` counting the in-vault links that used the old title and now
  dangle, with a `tip`. No schema change.
- Refusals carry recovery keys (all optional): `read_note`, `edit_note` and
  `edit_notes` `not_found` (per item) add `tip` and, when a match exists,
  `suggestions` (paths; another vault's as `vault:path`). `read_note(ref=)`
  `not_found` adds `tip`. `query` `sql_error` keeps `hint` with more specific
  text. Callers that compare whole refusal dicts should compare `error`.

### Write defaults

| Today (0.45) | 1.0 | Do now |
|---|---|---|
| `write_note` over an existing note without `expected_mtime` works, warns (`write_note.blind_overwrite`) | Refused (`overwrite_unconfirmed`, with the current mtime) | Pass the mtime from your read, or `overwrite=true` / `apo-local write --overwrite` |
| `patch_note` without `strict` is best-effort; a partial patch warns (`patch_note.partial_default`) | Strict: all ops or none | Pass `strict=false` (`--no-strict`) where best-effort is intended |
| Unscoped `replace_text` also edits frontmatter (`replace_text.frontmatter_default`) | Body only | `body_only=true`, or `scope.heading` |

### Tools

| Old | New (available in 0.45) |
|---|---|
| `patch_note(ops=[{op: place, src, dst}])` (in-vault move) | `move_note(src, dst, overwrite?, expected_modified?, rewrite_links?)` |
| `place` with a host file or another vault | `apo_admin invoke import_note` (`confirm=true`) |
| `apo_admin invoke delete_note` | `delete_note(path, expected_modified?)` |
| `vault(action=lint, fix=true, confirm=true)` | `apo_admin invoke lint_fix` (`confirm=true`) |
| `vault(action=clone)` | `apo_admin invoke vault_clone` |
| `apo_admin invoke memory_status` | `apo_admin invoke status` |
| Hidden aliases `read`, `search`, `write`, `append`, `patch`, `filter` | `read_note`, `search_notes`, … |
| `history(path=, since=…)` (browse params ignored) | `history(path=)` alone, or browse without `path` |
| Resource `memory://vaults` | `apo://vaults` |

In 1.0 `vault` is read-only, and a refused call (`ok: false`) also sets the
MCP `isError` flag.

### Reply keys (1.0)

| Reply | 0.45 key | 1.0 key |
|---|---|---|
| `search_notes` hit (also `ref=` hits) | `source` | `path` |
| `append_note` | `anchor` | `heading` |
| `read_note` (also `ref=`), `search_notes` hits | `size`, `file_bytes` | `bytes` |
| every read, write and hit; `filter_notes` and `history` rows | `mtime` (float), `modified` (ISO) | `modified` (float) |
| `read_note(ref=)` | `git_tip_mtime` | `git_tip_modified` |
| `history(path=)` without git | `mode: "mtime"` | `mode: "modified"` |
| `vault lint`, `apo_admin lint_fix` | `total_flaws` | `flaws_total` |
| `vault stats` `write_habits` | `expected_mtime_set` | `expected_modified_set` (counts `if_match`) |
| `vault stats` `write_habits` | `patch_note_calls` | `edit_calls` (`edit_note`, `edit_notes`, `edit_table`) |

No reply carries both names. `read_note(ref=)`, `search_notes(ref=)` and
`filter_notes(ref=)` replies drop `source: "git_ref"`; `ref` and `tree_oid` mark
them. `history(path)` without git reports the file's own `modified`, not the
index row's. The 1.0 key names live in `engine/src/apo_engine/reply_keys.py`,
with the retired ones a test keeps out of every reply.

### Argument aliases (1.0 policy)

Two kinds, never mixed:

- **Read as the canonical name, silently,** when the canonical name is absent
  and exactly one alias is present. These are common model guesses with one
  meaning: `search_notes`/`filter_notes` `k`, `max_results`, `num_results` →
  `limit`; `patch_note` `operations`, `edits`, `updates` → `ops`; `write_note`
  `body`, `text` → `content`; `append_note` `content`, `body` → `text`. Both
  names together, or two aliases, fail validation.
- **Refused with a pointer** (`ToolError` or `bad_request` naming the 1.0 name):
  every name 1.0 removed or renamed — `expected_mtime`, the `place`,
  `append`/`prepend`/`append_eof` ops, the `target` alias, `backlinks`, the
  hidden tool aliases (`read`, `search`, …).

A new alias goes in `arg_coercion._RENAMES` only if it has one meaning and the
canonical name is not ambiguous with it. Use the 1.0 vault CLI with a 1.0 engine (see step 3). Omitted
default-valued keys: D6b above.

### Host configuration

- Allow-lists: never auto-allow `move_note`, `delete_note`, `vault` (until
  1.0), or `apo_admin`. `move_note` is annotated destructive: `overwrite=true`
  replaces the note at `dst` and its history sidecar, and only `src` is
  checked against `expected_modified`.
- After any upgrade with schema changes, fully quit and reopen MCP hosts.
- Optional, new in 1.0: register everyday agents and small models with
  `apo-mcp --toolset core` (or `APO_MCP_TOOLSET=core`). It lists 7 tools (including
  `delete_note`) plus `more_tools`/`call_more`, at about a third of the tokens of the
  full surface. Keep a separate `full` registration (the default) where you need
  `apo_admin`; `core` never reaches it. `call_more` refuses listed tools, so
  `delete_note` keeps its own permission prompt. Do not auto-allow `call_more`: it runs
  `move_note`, `edit_table` and `edit_notes`, and is published with
  `destructiveHint: true`.

### Vault files

Contract files are renamed `system/contracts/<id>.schema.yaml` →
`<id>.yaml`. Both names are read throughout 1.x, so this is optional and never
urgent. Update plugins that read contract files directly (they should call
`apo_engine.vault_contracts.contract_path`) before running:

```bash
apo-engine contracts migrate --vault-path <vault>            # dry run
apo-engine contracts migrate --vault-path <vault> --apply
```

### Environment and CLI names

0.45 warns once per process for each deprecated `APO_*` name and lists them
under `deprecated_env` in `apo_admin status`; rename them before 1.0 (D9b).
The Go client `apo-remote` is gone (D22): `apo-engine call|tools` and the vault CLI
speak HTTP themselves.

### Rollback

Check out the last 0.45 tag in the clone that serves the install and run
`just setup`. Contract files are dual-read, so vaults need no rollback.
