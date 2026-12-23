# Glossary

- **Vault:** A filesystem root that contains knowledge files and a usage contract with a stable `vault_id`.
- **Contract:** A machine-readable YAML policy under `system/contracts/` that defines optional vault behavior.
- **Desk projection:** The generated host guidance that merges desk policy with selected vault contracts. It is not vault content.
- **Index:** The rebuildable SQLite database (`index-*.db`) of indexed files, metadata, chunks, links and search data. Only the watcher writes it. ("Catalog" elsewhere means the git ref catalog or a JSON catalog note.)
- **History:** The index-backed mtime browse view, or file-level Git commits when a Git contract enables them. On the CLI only (`apo-local history`), where one note's history also returns its milestones; on MCP use `query` over `notes` and `milestones`.
- **Living note / record note:** The note classes in the OKF contract (`type_profiles.<T>.class`, `path_rules[].class`). A living note states current facts and keeps its past in a sidecar; a record (thread, decision, journal) keeps its own dated log.
- **History sidecar:** The engine-managed `<stem>.history.yaml` beside a living Markdown note. The index skips it and agents never write it. See docs/contracts/history-sidecar.md.
- **Milestone:** One entry in a history sidecar: which surface changed the note's claims (`mcp`, `cli`; `APO_SURFACE`), when, and a one-line summary (`owner: A → B`). It names the surface, not the person or client. Same author, same day merges into one.
- **Collection ID:** An internal stable identifier for one vault root. Apo uses it for index files, queues, and telemetry. It is not the public `vault_id`. Single-vault installs can set it with `APO_RUNTIME_COLLECTION`.
- **Chunk:** One indexed span of a note: a heading section, a table row or header, or a whole short note. Search returns chunks.
- **chunk_hash:** A stable id for one chunk, from search hits; `read_note(chunk_hash=)` reads that section. It is derived from the note path, the chunk's line span, its text and the embedding model, so any edit that changes the section or shifts its lines gives a new one: re-search after edits.
- **content_hash / region hashes:** Hashes of what a read showed (`frontmatter_hash`, `body_hash`, section `content_hash`). A write that passes one is refused if that region changed since.
- **Write guard:** The checks every mutator runs under the note lock: path guards, freshness (`if_match` on MCP; `--expected-modified` or a region hash on the CLI), and refusal of a blind overwrite.
- **Note lock:** A per-note `flock` (striped, outside the vault) that every vault writer holds while it reads, computes and replaces a note. Git sync holds all of them for local git steps.
- **Refusal:** A reply with `ok: false`, an `error` code and a `message` that names the fix. In 1.0 it also sets MCP `isError`.
- **Toolset:** Which tools `apo-mcp` lists: `full` (default) or `core` (7 tools plus `more_tools`/`call_more`).
- **Transaction (note_txn):** A multi-file change applied all-or-nothing with a journal under the runtime dir; `move_note` uses one for the note, its sidecar and every rewritten link.
