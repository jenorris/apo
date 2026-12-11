# Glossary

- **Vault:** A filesystem root that contains knowledge files and a usage contract with a stable `vault_id`.
- **Contract:** A machine-readable YAML policy under `system/contracts/` that defines optional vault behavior.
- **Desk projection:** The generated host guidance that merges desk policy with selected vault contracts. It is not vault content.
- **Catalog:** The rebuildable SQLite view of indexed files, metadata, chunks, links, and search data.
- **History:** The index-backed mtime browse view, or file-level Git commits when a Git contract enables them. For one note, `history(path)` also returns its milestones.
- **Living note / record note:** The note classes in the OKF contract (`type_profiles.<T>.class`, `path_rules[].class`). A living note states current facts and keeps its past in a sidecar; a record (thread, decision, journal) keeps its own dated log.
- **History sidecar:** The engine-managed `<stem>.history.yaml` beside a living Markdown note. The index skips it and agents never write it. See docs/contracts/history-sidecar.md.
- **Milestone:** One entry in a history sidecar: who changed the note's claims, when, and a one-line summary (`owner: A → B`). Same author, same day merges into one.
- **Collection ID:** An internal stable identifier for one vault root. Apo uses it for index files, queues, and telemetry. It is not the public `vault_id` and is not configurable.
