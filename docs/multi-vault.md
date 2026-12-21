# Multi-vault (path discovery)

Apo serves **multiple vault roots**, each with its own sqlite index and deferred-queue collection, in one MCP process / one `apo-engine watch`.

Separate indexes are intentional: isolation (no cross-vault ranking bleed), independent rebuild/lock blast radius, and subset search via `vault=` / `vaults=[]` — not one shared database with a vault filter column.

## How vaults are discovered

| Mechanism | Role |
|-----------|------|
| `APO_VAULTS_ROOT` / `--vaults-root` | **Primary autoconfigure** — parent directory of vaults. Each immediate child with a usage-contract `vault_id` is registered. Non-vault siblings (e.g. `Wiki/`) are skipped. |
| `--vault-path PATH` (MCP; `--vault` is a back-compat alias — do not confuse with `apo-engine`/`apo-local`'s unrelated `--vault NAME`) / `APO_VAULT_PATHS` | Explicit roots (colon-separated). Workbench escape hatch for non-sibling trees (e.g. `compliance`). |
| `APO_DEFAULT_VAULT` / `--default-vault` (`--default` back-compat alias) | Default `vault=` when empty (required when more than one vault and no unique `memory.default_vault` claim). |
| `APO_VAULTS` | JSON file/object — **roots only**; `collection` is ignored. Names come from usage `vault_id`; a root with **no** usage contract takes its JSON key as the name. Optional `index` still honored. Optional `remote` (`owner/repo` or a GitHub URL) overrides the git `origin` used for [cross-repo links](#cross-repo-links-github-urls). Optional `contracts` names a [contracts overlay](#contracts-overlay) directory. Also the only way to register a **read-only** vault (`"read_only": true`) — how `apo-engine okf ingest` mounts a foreign OKF bundle. Prefer `APO_VAULTS_ROOT` / `APO_VAULT_PATHS` for ordinary (writable) registration; using `APO_VAULTS` for that emits a one-shot stderr note. |
| `APO_NOTES_ROOT` | Legacy single-root when nothing above is set. |

A path is a vault iff it has a readable usage contract with non-empty `vault_id` and is not marked `system/contracts/.apo-disabled`. Duplicate `vault_id` across roots → hard fail.

**Migration:** `APO_COLLECTION_ROOT` / `--collection-root` remains a deprecated
alias for one window. Matching dual values are accepted. Conflicts fail.
The internal deferred/telemetry collection ID is derived
(`compute_collection_id`) from the vault’s git root commit (or a cached random id).

### Default vault resolution

1. `APO_DEFAULT_VAULT` / `--default-vault` if set (must match a loaded `vault_id`)
2. Compat `default` field from `APO_VAULTS` when it matches a loaded `vault_id`
3. Exactly one vault → that vault
4. Exactly one loaded usage-contract with `memory.default_vault` uniquely naming a loaded vault
5. Otherwise **fail at process start** (no silent sorted-first pick)

### Indexes

Default path: `~/.apo/index-{collection_id}.db`. If that file is missing but a legacy `~/.apo/index-{vault_id}.db` exists, the legacy path is used (cutover). Soft-removing a vault keeps its index and deferred queue on disk.

There is no per-vault-name alias table — the collection-id / vault-id-name fallback above is the whole rule. (An earlier migration-era alias table for a few renamed personal vaults was removed once every registered vault resolved cleanly through the rule above; the old index files it existed to catch are long gone.)

## Desk recipes

**Personal (all Notes children that are vaults):**

```bash
export APO_VAULTS_ROOT="$HOME/Notes"
export APO_DEFAULT_VAULT=atlas   # or rely on a unique memory.default_vault claim
```

**Workbench (subset — never collection-root on all of Notes):**

```bash
export APO_VAULT_PATHS="$HOME/Notes/Work:$HOME/Notes/Contracts:$HOME/Workbench/compliance"
export APO_DEFAULT_VAULT=work
```

MCP argv equivalent:

```bash
apo-mcp \
  --vault-path ~/Notes/Work \
  --vault-path ~/Notes/Contracts \
  --vault-path ~/Workbench/compliance \
  --default-vault work
```

(`--vault` / `--default` still work as back-compat aliases for `--vault-path` /
`--default-vault` here, but don't confuse `--vault` with `apo-engine`/`apo-local`
subcommands' own `--vault NAME` — that one takes a registered `vault_id`, not a
filesystem path.)

**Hard gate:** MCP and `apo-engine watch` / launchd must use the **same** discovery env. Mismatch is a support footgun.

```bash
just index --vault work
just watch-fg   # one thread per vault; soft-remove + hot-add without full restart
```

`search_notes` accepts `vaults=["work", "contracts"]` to fan out across those indexes, merge hits by score, and return top `limit` (each hit stamped with `vault`). Do not pass `vault=` and `vaults=` together.

## Qualified paths (`vault_id:rel`)

Tool path / folder args accept an optional **`vault_id:relative/path`** prefix (same grammar as desk citation pointers). Examples:

| Input | Meaning |
|-------|---------|
| `areas/threads/x.md` | Vault from `vault=` or process default |
| `work:areas/threads/x.md` | Vault `work`, path `areas/threads/x.md` |

**Writability gate:** the prefix (and `vault=`) must name a vault in **this MCP/watch process registry** — the live bindings from `APO_VAULTS_ROOT` / `APO_VAULT_PATHS` / `--vault` for that process — not every folder under `~/Notes` and not `desk.yaml`. Unknown prefix → `bad_vault` (no fall-through to the default vault). Prefix disagreeing with `vault=` → `bad_request`.

Workbench example: registry = work, contracts, compliance → `atlas:areas/…` is denied; `work:areas/threads/…` is allowed.

Successful reads and writes also return **`qualified_path`** (`vault:rel`) for copy-paste, while keeping relative `path` / `source` + `vault`. Search hits carry it only on fan-out (`vaults=` or `folders=`), next to the per-hit `vault`. A single-vault search names the vault once in the envelope.

v1 `patch_note` batches (`items[]`): all prefixed paths must resolve to the **same** vault_id.

Each vault may ship contracts under `system/contracts/` (see [contracts/](./contracts/)).

## Cross-repo links (GitHub URLs)

When several vaults are git repos, notes often link to each other with GitHub
URLs. Apo reads those as links between vaults.

- **Remote map.** Each registered vault gets a remote: `git remote get-url origin`
  on its root, normalized to `owner/repo` (or the `remote` field of its
  `APO_VAULTS` entry). The vault's path prefix is its root relative to the git
  toplevel: empty for a repo root, `docs/` for a vault rooted at `<repo>/docs`.
- **Matching.** A markdown link or a link-field value of the form
  `https://github.com/<owner>/<repo>/(blob|tree)/<ref>/<prefix><path>`, where
  `<path>` ends in a note suffix, becomes a `foreign` link with `target_vault`.
  The ref is ignored, `#anchor` is the heading, and the longest prefix wins.
  A URL to the note's own vault is an ordinary path link. Any other URL keeps
  the old behavior: dropped from the body, `external` in link fields. Bare URLs
  and URLs inside code are not links.
- **Backfill.** The remote map is part of `links_schema_version`. A registry
  change re-extracts links on the next scan without re-embedding.
- **Reading.** `graph_neighbors` resolves `foreign` outlinks in the target
  vault's index (exact path, else a unique stem or title: `resolved`,
  `ambiguous` or `dangling`). Inbound, it opens every other registered index
  read-only and fans in the rows that point at the note. Notes in other vaults
  are named `vault:path` and are not traversed further. Nothing is written
  across indexes.

Legacy single-root mode has no remote map; links behave as before.

## Contracts overlay

A vault you mount read-only (another team's repo) may need contracts it does not
ship, such as OKF `link_fields`. Set `contracts` on its `APO_VAULTS` entry to a
directory outside the vault:

```json
"product": {"root": "~/repos/product", "read_only": true,
            "contracts": "~/apo-contracts/product"}
```

The directory holds contract files under their usual names
(`okf-contract.yaml`, `search-contract.yaml`, …). For each contract id the
overlay file wins; ids it does not have still come from the vault's own
`system/contracts/` (then legacy `system/config/`). `vault(contracts)` lists an
overlay file with `source: overlay` and `overrides: <repo path>` when it
replaces one. The watcher does not watch the overlay directory: an overlay edit
reaches the index on the next reconcile scan, or on `apo-engine index
--links-only`.

## Cloning across vaults

Two vault-relative paths in different vaults are rejected by default
(`patch_note(ops=[{op:place, src, dst}])` → `bad_request: src vault X conflicts with dst vault Y`) —
`place` moves/copies within one vault only unless you opt in.

**Clone a single note across vaults:** pass `allow_cross_vault=true` on the `place` op, with
**both** `src` and `dst` carrying an explicit `vault_id:` prefix (leave `vault=` empty — a prefix
that disagrees with `vault=` is always rejected, prefix vs. prefix is how the two sides differ).
This is always a **copy** (src is left untouched — never a cross-vault move), OKF-validated
against the **destination** vault's own contract, with the usual `overwrite=` / `expected_mtime=`
guards applied to the destination and an optional `fields=` frontmatter merge on the way in (e.g.
retarget `vault_id`-scoped fields on the clone):

```
patch_note(ops=[{op: place, src: "lyra:areas/comfyui/set-design/foo.md",
                 dst: "peni:areas/comfyui/set-design/foo.md",
                 allow_cross_vault: true}])
```

**Clone a vault's scaffold** (contracts, config, schemas — not vault content — from one existing
vault into another, e.g. bootstrapping a new persona vault from a template):
`vault(request={action: "clone", vault: <from>, to: <to>})`. Copies every file under `from`'s
`system/` into `to`'s `system/`,
preserving relative paths; existing destination files are always skipped (never overwritten —
remove/rename first to replace one). `dry_run=true` previews the copy/skip list without writing.
Both `vault=` and `to=` must already be registered vaults — `clone` does not create or register a
new vault (mkdir the root and add it to the discovery registry first).
