# YAML catalog notes

**Status:** shipped (engine) · optional vault habit

Standalone `.yaml` / `.yml` files are first-class Apo notes alongside Markdown.

## Model

| Format | Catalog | Body / search | Writes |
|--------|---------|---------------|--------|
| `.md` | YAML frontmatter fence | Heading chunks + hybrid search | `edit_note`: `append`, `edits`, `heading`, `frontmatter_patch` |
| `.yaml` / `.yml` | **Whole file** (must be a mapping) | Embeds `title` / `description` / `okf_type` / `status` / `resource` | `write_note`, `edit_note` `frontmatter_patch` (`apo-local patch` `set_field` / `delete_field` also take dotted paths, list indices, `[id=…]`) |

Machine contracts (`system/contracts/*-contract.schema.yaml`, legacy `system/config/`) are **ignored** by the indexer by default.

## Agent habits

1. Structure-only atoms (queues, inventories, thin OKF trackers) → `.yaml` under a clear folder (`records/`, `inbox/*-state.yaml`, …).
2. Prose, History, daily session log → stay Markdown + `edit_note(append=)`.
3. Status work: `query` the `notes` view → `read_note` → `edit_note(frontmatter_patch=)` + `if_match`.
4. Nested updates: `frontmatter_patch={"meta": {"owner": "alice"}}` merges into `meta`; lists are replaced whole. `apo-local patch` reaches list items: `{"op":"set_field","field":"meta.owner","value":"alice"}` or list paths `todos.0.status` / `todos[id=x].status`.
5. Do not pass `append` or `heading` on YAML — expect `unsupported_format`.
6. Successful field patches may return **`flaws[]`** (e.g. usage `frontmatter_floor`) — correct via `frontmatter_patch`, do not ignore. Soft OKF dual-emits `warnings` + `flaws` during the compat window.

See [okf-bundle.md](./okf-bundle.md), [agent-throughput.md](../agent-throughput.md), and [library-scribe.md](../library-scribe.md).
