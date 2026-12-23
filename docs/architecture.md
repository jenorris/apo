# Architecture

```mermaid
flowchart LR
  Agent["Cursor / Claude Code"]
  MCP["stdio MCP"]
  Queue["Deferred queue"]
  Watch["apo-engine watch"]
  Index["index.db"]
  Vault["Markdown + YAML vault"]
  Embed["llama-server EmbeddingGemma 2"]

  Agent -->|"search · read · write"| MCP
  MCP --> Vault
  MCP --> Queue
  Queue --> Watch
  Watch -->|"chunk · embed"| Embed
  Embed --> Index
  Watch -->|"sole writer"| Index
  MCP -->|"hybrid query"| Index
```

> **Embeddings:** the default path is a local `llama-server --embeddings` serving EmbeddingGemma 2 on `127.0.0.1:8099` (see `.env.example` for the command). Ollama `bge-m3` (`APO_EMBED_BACKEND=ollama`) and ONNX via `fastembed` are still supported; each needs its own index (`index --rebuild`).

Write path (why the watcher matters):

```mermaid
sequenceDiagram
  participant Agent
  participant MCP
  participant Vault as Markdown files
  participant Queue as Deferred queue
  participant Watch as apo-engine watch
  participant Index as index.db

  Agent->>MCP: edit_note / edit_table
  MCP->>Vault: write bytes
  MCP->>Queue: enqueue path
  Queue->>Watch: wake
  Watch->>Vault: read changed note
  Watch->>Index: re-embed chunks
  Agent->>MCP: search_notes
  MCP->>Index: BM25 + vector
  Index-->>Agent: hits with chunk_hash
```

| Layer | Role |
|-------|------|
| **Engine** (`engine/`) | Chunk, embed, hybrid search; cache frontmatter + typed links (wiki, markdown, frontmatter — [links.md](links.md)) |
| **MCP** (`engine/mcp/`) | Tool schema for hosts; never lets the agent write sqlite directly |
| **Watcher** | FS events + deferred queue → sole `index.db` writer |

Indexer and latency internals: [index-concurrency.md](index-concurrency.md).
