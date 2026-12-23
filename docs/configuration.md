# Configuration

Minimum to boot: set `APO_NOTES_ROOT` (and usually `APO_INDEX`) in `.env`. Everything else has a default.

## Core

| Var | Default | Meaning |
|-----|---------|---------|
| `APO_NOTES_ROOT` | (required) | Absolute path to the vault root |
| `APO_INDEX` | `engine/index.db` | sqlite-vec database path — recommend `~/.apo/index.db` (survives clean checkouts; multi-vault defaults there) |
| `APO_RUNTIME_COLLECTION` | `notes_global` | Deferred-queue / runtime namespace |
| `APO_SURFACE` | `apo` | Author recorded on history milestones (the MCP server sets `mcp`, the CLIs `cli`) |
| `APO_DEFERRED_DIR` | `~/.apo` | Runtime dir for queues + tool metrics (tests/sandboxes override) |
| `APO_MCP_TOOLSET` | `full` | `core` publishes 7 everyday tools (incl. `delete_note`) + `more_tools`/`call_more` (−66% schema tokens); `--toolset` overrides. See [UPGRADING.md](../UPGRADING.md) |
| `APO_NOTE_LOCK_WAIT_S` | `10` | How long a bulk writer (`lint_fix`, hygiene, `okf fix`/`linkify`, contract migrate) waits for one note's lock before skipping it as busy |

## Embeddings

| Var | Default | Meaning |
|-----|---------|---------|
| `APO_EMBED_BACKEND` | `llamacpp` | `llamacpp` (llama-server), `ollama`, or `fastembed` (ONNX) |
| `APO_MODEL` | `embeddinggemma-2` | Label for llamacpp; `bge-m3` default for `ollama`; a FastEmbed id for `fastembed` |
| `APO_LLAMACPP_URL` | `http://127.0.0.1:8099` | `llama-server --embeddings` endpoint |
| `APO_DOC_PREFIX` / `APO_QUERY_PREFIX` | EmbeddingGemma's `title: none \| text: ` / `task: search result \| query: ` for `embeddinggemma*` models, else empty | Passage / query prefixes |
| `APO_EMBED_DIM` | `0` (native) | Matryoshka truncation (EmbeddingGemma 2: 128/256/512/768) |
| `OLLAMA_KEEP_ALIVE` | `5m` | Ollama backend only: keep the embed model warm; `0` = unload when idle |

Optional ONNX: `APO_EMBED_BACKEND=fastembed`, `APO_MODEL=BAAI/bge-large-en-v1.5`, then `just reindex`. Vectors are not interchangeable across models.

## Watcher

| Var | Default | Meaning |
|-----|---------|---------|
| `APO_WATCH_EVENTS` | `1` | `apo-engine watch` uses filesystem events (`0`/`false`/`no`/`off` falls back to poll-only) |
| `APO_WATCH_INTERVAL` | `30` | Periodic mtime scan (seconds); the pre-1.0 name `WATCH_INTERVAL` is no longer read |
| `APO_WATCH_RECONCILE_INTERVAL` | `300` | Full-vault reconcile interval with filesystem events; the pre-1.0 `WATCH_RECONCILE_INTERVAL` is ignored |
| `APO_WATCH_DEBOUNCE` | `2` | Quiet seconds before re-embedding a path |

Tuning: [index-concurrency.md](index-concurrency.md).

## Optional features

| Var | Default | Meaning |
|-----|---------|---------|
| `APO_TOOL_METRICS` | `1` | Record MCP tool-use events in `~/.apo/metrics.sqlite` (SQLite, WAL) (`0`/`false`/`no`/`off` disables) |
| `APO_SEARCH_EXCLUDE` | (empty) | **Deprecated** desk-wide fallback when a vault has no search-contract; prefer `system/contracts/search-contract.schema.yaml` |
| `APO_RERANK` | `0` | Opt-in local cross-encoder reranker (`pip install -e '.[rerank]'`) |
| `APO_RERANK_MODEL` | `Xenova/ms-marco-MiniLM-L-6-v2` | fastembed cross-encoder id |
| `APO_RERANK_POOL` | `24` | Fused candidates rescored before the cut to `k` |
| `APO_QUERY_EXPAND` | `0` | Opt-in typed lex/vec/hyde query expansion (adds an Ollama call) — `search_notes(expand=true)`. One-time model setup: `just setup-query-expand-model` ([models/qmd-query-expansion.md](models/qmd-query-expansion.md)) |
| `APO_QUERY_EXPAND_MODEL` | `apo-query-expand` | Ollama model for expansion — qmd's own fine-tuned model, see above |
| `APO_QUERY_EXPAND_TIMEOUT` | `20` | Seconds — covers a cold model load, not just inference |
| `APO_QUERY_EXPAND_KEEP_ALIVE` | `5m` | Per-request Ollama `keep_alive` for the expansion call only |
| `APO_MCP_TRANSPORT` | `stdio` | `http` runs a shared server (`just mcp-http`) instead of one subprocess per client — see [transport.md](transport.md) |
| `APO_MCP_HOST` / `APO_MCP_PORT` | `127.0.0.1` / `8878` | HTTP transport bind address |
| `APO_MCP_ALLOWED_HOSTS` / `APO_MCP_ALLOWED_ORIGINS` | (empty) | Comma-separated additions to the loopback allowlist (HTTP transport) |
| `APO_INGEST_DIR` | `resources/wiki` | Advisory convention for wiki ingest paths |
| `APO_SEND_ALLOW_ROOTS` | (empty) | Colon-separated host roots `import_note` may read. Unset allows no host path. |
| `APO_SEND_MAX_BYTES` | `5242880` | Max size for host-source `.md` copies (`import_note`) |
| `APO_GIT_SYNC_ON_BLOCK_ARGV` | (empty) | JSON array run once when git sync enters `blocked` (no shell) — see [contracts/git.md](contracts/git.md#block-hook) |
| `APO_SYNC_LOCK_WAIT_S` | `30` | How long git sync waits for in-flight note writes before a merge, rebase or commit; on timeout it reports `busy` and retries next cycle |

Multi-vault variables (`APO_VAULTS_ROOT`, `APO_VAULT_PATHS`, `APO_DEFAULT_VAULT`): [multi-vault.md](multi-vault.md).
