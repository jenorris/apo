# Multi-vault (path discovery)

Apo serves **multiple vault roots**, each with its own sqlite index and deferred-queue collection, in one MCP process / one `apo-engine watch`.

Separate indexes are intentional: isolation (no cross-vault ranking bleed), independent rebuild/lock blast radius, and subset search via `vault=` / `vaults=[]` — not one shared database with a vault filter column.

## How vaults are discovered

| Mechanism | Role |
|-----------|------|
| `APO_VAULTS_ROOT` / `--vaults-root` | **Primary autoconfigure** — parent directory of vaults. Each immediate child with a usage-contract `vault_id` is registered. Non-vault siblings (e.g. `Wiki/`) are skipped. |
| `--vault-path PATH` (MCP; `--vault` is a back-compat alias — do not confuse with `apo-engine`/`apo-local`'s unrelated `--vault NAME`) / `APO_VAULT_PATHS` | Explicit roots (colon-separated). Workbench escape hatch for non-sibling trees (e.g. `compliance`). |
| `APO_DEFAULT_VAULT` / `--default-vault` (`--default` back-compat alias) | Default `vault=` when empty (required when more than one vault and no unique `memory.default_vault` claim). |
| `APO_VAULTS` | JSON file/object — **roots only**; object keys and `collection` are ignored. Names come from usage `vault_id`. Optional `index` still honored. Also the only way to register a **read-only** vault (`"read_only": true`) — how `apo-engine okf ingest` mounts a foreign OKF bundle. Prefer `APO_VAULTS_ROOT` / `APO_VAULT_PATHS` for ordinary (writable) registration; using `APO_VAULTS` for that emits a one-shot stderr note. |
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

When more than one vault is registered, successful reads and writes also return **`qualified_path`** (`vault:rel`) for copy-paste, beside relative `path` + `vault`. Search hits carry it only on fan-out (`vaults=` or `folders=`), next to the per-hit `vault`. A single-vault search names the vault once in the envelope.

v1 `patch_note` batches (`items[]`): all prefixed paths must resolve to the **same** vault_id.

Each vault may ship contracts under `system/contracts/` (see [contracts/](./contracts/)).

## Cloning across vaults

`move_note(src, dst)` moves a note within one vault; paths in two different vaults are
rejected (`bad_request: src vault X conflicts with dst vault Y`).

**Clone a single note across vaults:** `apo_admin` capability `import_note`, with **both**
`src` and `dst` carrying a `vault_id:` prefix and no `vault=`. It always **copies** (src is
left untouched), is OKF-validated against the **destination** vault's own contract, honours
`overwrite=`, and takes an optional `fields=` frontmatter merge. It needs `confirm=true`:

```
apo_admin(action="invoke", name="import_note", confirm=true,
          parameters={src: "lyra:areas/comfyui/set-design/foo.md",
                      dst: "peni:areas/comfyui/set-design/foo.md"})
```

**Clone a vault's scaffold** (contracts, config, schemas — not vault content — from one existing
vault into another, e.g. bootstrapping a new persona vault from a template):
`apo_admin(action="invoke", name="vault_clone", vault=<from>, parameters={to: <to>}, confirm=true)`. Copies every file under `from`'s
`system/` into `to`'s `system/`,
preserving relative paths; existing destination files are always skipped (never overwritten —
remove/rename first to replace one). `parameters.dry_run=true` previews the copy/skip list without
writing and needs no `confirm`. Both vaults must already be registered — `vault_clone` does not create or register a
new vault (mkdir the root and add it to the discovery registry first).
