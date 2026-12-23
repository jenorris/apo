# Vault data

Apo indexes **arbitrary YAML frontmatter** (Markdown), **standalone YAML mappings**,
and **top-level JSON objects** into sqlite. JSON writes preserve the exact supplied
representation and never receive OKF/frontmatter wrappers. Arrays and scalars stay
on disk but return `unsupported_json_top_level` and are omitted from the catalog.
Invalid JSON is rejected by mutators and omitted by direct/rebuild indexing.
Git-ref catalogs apply the same object-only rule.

## Markdown or YAML

Use **Markdown** for prose, History, session logs, wiki (`edit_note(append=, heading=)`).
Use **`.yaml` / `.yml`** for structure-first atoms (queues, inventories, thin typed
records) — the whole file is the catalog row; patch with
`edit_note(frontmatter_patch=…)` (JSON Merge Patch; `null` deletes). Machine contracts
under `system/config/*-contract.schema.yaml` stay out of the catalog by default.

## Contracts

Apo is convention-agnostic until the **vault** encodes a contract it understands.
Ship `system/contracts/okf-contract.schema.yaml` (or set `APO_OKF_CONTRACT`) for OKF
stamp/soft/hard and `apo-engine okf validate|fix|export|ingest|linkify|indexes`.
Legacy `system/config/` still resolves. Templates: [contracts/](contracts/).
Desk: `vault(request={action: "merge"|"project"})` + `~/.apo/desk.yaml`
([examples/desk.example.yaml](examples/desk.example.yaml)).

## Multi-vault

Set `APO_VAULTS_ROOT` (parent directory of vaults, autoconfigure) and/or
`APO_VAULT_PATHS` (explicit roots) plus `APO_DEFAULT_VAULT`. Tools take `vault=`;
watch runs one thread per vault. Foreign OKF bundles can register as **read-only**
vaults. `APO_VAULTS` (JSON registry) lists roots explicitly and is the only way to mark a vault
`read_only`; it is read only when the two discovery variables find nothing.
See [multi-vault.md](multi-vault.md).
