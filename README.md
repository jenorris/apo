<div align="center">
  <img src="docs/assets/apo-wordmark.svg" alt="Apo" height="72" />
  <p><strong>Local vault data for agents, and the hints to tend it</strong></p>
  <p>Agents read, query and edit typed Markdown/YAML files in local vaults.<br />
  Files are the source of truth; the index is rebuildable.</p>
  <p>
    <a href="docs/quickstart.md"><strong>Quickstart</strong></a>
    ·
    <a href="docs/onboard-prompt.md"><strong>Onboard</strong></a>
    ·
    <a href="docs/mcp-1.0.md"><strong>MCP tools</strong></a>
    ·
    <a href="#extensions"><strong>Extensions</strong></a>
  </p>
  <p>
    <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white" />
    <img alt="MCP" src="https://img.shields.io/badge/MCP-Cursor%20%7C%20Claude-111827" />
    <img alt="Embeddings" src="https://img.shields.io/badge/embeddings-EmbeddingGemma%202-000000" />
    <img alt="Local-first" src="https://img.shields.io/badge/local--first-no%20cloud-0B3D2E" />
  </p>
</div>

## Why Apo

> **Apo is the data plane for agent-tended knowledge vaults.** It keeps a vault's files queryable and safe to edit, and with every reply it tells the agent what the vault needs next (what is stale, unlinked, misfiled or ready to archive), with the evidence and the exact call to fix it. Apo notices; the agent decides; the files stay the truth.

Most “AI memory” stacks ask you to trust a second database. Apo treats a folder of **Markdown and YAML** you already own as a **local data plane** for agents: typed records, structured query, surgical writes, and hybrid search over the same files.

| Approach | Source of truth | What agents edit | Ops |
|----------|-----------------|------------------|-----|
| Cloud memory APIs | Vendor store | Opaque records | Account, network, retention policy |
| Vector DB + sync job | Vectors (+ maybe files) | Often the DB, not the note | Schema, embeddings pipeline |
| Spreadsheet / SaaS DB + RAG | Proprietary rows | The SaaS UI or a parallel upload | Schema drift, access silos |
| **Apo** | **Your `.md` / `.yaml` files** | **The same files you open in an editor** | One machine, optional watcher |

You keep Obsidian / git / plain-text workflows. Delete `index.db` anytime — rebuild with `just reindex`.

## What it does

- **Query:** `query` runs read-only SQL over the index. Every frontmatter key is a column; `links` gives backlinks. `milestones` gives field history in vaults that turn on [history sidecars](docs/contracts/history-sidecar.md).
- **Edit:** `edit_note` (JSON Merge Patch, `{old,new}` edits, append) and `edit_table` (one SQL statement on a GFM table), guarded by `if_match` etags.
- **Search:** hybrid BM25 + dense vectors over chunked Markdown, for recall when you don't know the exact field.
- **Stay current:** a watcher re-indexes after every write. It is the only process that writes the index.
- **Stay convention-free:** no required folder layout. Vault contracts opt in to stricter rules ([Extensions](#extensions)).

```bash
# every frontmatter key is a notes column ([[links]] unwrapped, case-insensitive)
query(sql="SELECT path, status FROM notes WHERE status IN ('blocked','in-progress')")
query(sql="SELECT source_name FROM links WHERE target_name='Harrow'")            -- backlinks
query(sql="SELECT title, old_value FROM milestones WHERE field='status' AND new_value='done'")  -- history (sidecars)
```

How the pieces fit: [docs/architecture.md](docs/architecture.md). File types and contracts: [docs/vault-data.md](docs/vault-data.md).

## Quick start

**Need:** macOS or Linux, Python 3.11+, [just](https://github.com/casey/just), [llama.cpp](https://github.com/ggml-org/llama.cpp) (`llama-server`) and an EmbeddingGemma 2 GGUF (~0.6 GB), a folder of `.md` notes.

```bash
git clone https://github.com/jenorris/apo.git ~/Code/apo   # or your preferred path
cd ~/Code/apo
brew install llama.cpp just
cp .env.example .env                  # set APO_NOTES_ROOT
just setup
llama-server -hf unsloth/embeddinggemma-2-GGUF:F16 --embeddings --port 8099 -c 16384 -b 4096 -ub 4096 --parallel 4 &
just index
just search "a phrase you know is in your vault"
```

Register MCP for Cursor or Claude Code, install the watcher, and verify tool counts in **[docs/quickstart.md](docs/quickstart.md)**. Then paste the **[onboard prompt](docs/onboard-prompt.md)** so agent write habits match *your* vault.

Command-line tools (`apo`, `apo-local`, `apo-engine`): [docs/cli.md](docs/cli.md). Environment variables: [docs/configuration.md](docs/configuration.md).

## How agents use it

```text
1. query "SELECT … FROM notes WHERE …"     → exact catalog, links, history (SQL)
2. search_notes "quarterly planning"        → semantic/keyword hits + chunk_hash
3. read_note → etag; edit_note(if_match=…)  → frontmatter_patch / edits / append
4. watcher re-embeds                        → next search/query sees the change
```

Prefer `query` for frontmatter/status sweeps, links and history; use `search_notes` for semantic or keyword recall. Prefer `edit_note` over full-file `write_note`.

## MCP tools

| | |
|--|--|
| **MCP surface** | 11 top-level tools + 10 admin capabilities via `apo_admin` |

| Surface | Count | Notes |
|---------|------:|-------|
| Top-level | **11** | `read_note`, `search_notes`, `query`, `write_note`, `edit_note`, `edit_notes`, `edit_table`, `move_note`, `delete_note`, `vault`, `apo_admin` |
| Via `apo_admin` | **10** | `status`, `index_health`, `reindex`, `reload_config`, `git_sync`, `list_refs`, `lint_fix`, `vault_clone`, `import_note`, `okf_types` |

Counts are checked against the live tool registry and admin handlers by
`scripts/check_public_facts.py` — if this table drifts from the code, CI fails.
Full reference and migration from 0.x tools: [docs/mcp-1.0.md](docs/mcp-1.0.md).

## Extensions

Everything below is **off unless you turn it on**, either with a vault contract or a setting. Core Apo works without any of it. Each is an extension behind one registry: `APO_EXTENSIONS=none` runs core alone, and `apo_admin status` lists what is loaded ([docs/extensions.md](docs/extensions.md)).

**Vault contracts** — a schema file in `<vault>/system/contracts/` turns these on for that vault:

| Extension | What it adds | Docs |
|-----------|--------------|------|
| OKF | Stamp and validate [Open Knowledge Format](https://github.com/GoogleCloudPlatform/knowledge-catalog/blob/main/okf/SPEC.md) concepts on write; export and ingest bundles | [okf-bundle.md](docs/contracts/okf-bundle.md) |
| Git sync | Commit and push after writes, idle `pull --ff-only`, `ref=` reads | [git.md](docs/contracts/git.md) |
| History sidecars | `<stem>.history.yaml` milestones behind the `milestones` view (opt in through the OKF contract) | [history-sidecar.md](docs/contracts/history-sidecar.md) |
| Lint and hygiene | `flaws[]` on write, auto-fixes, vault lint sweeps | [library-scribe.md](docs/library-scribe.md) |
| Archival | Suggest archiving finished notes | [archival.md](docs/contracts/archival.md) |
| Mermaid | Validate Mermaid diagrams in notes | [mermaid-notes.md](docs/contracts/mermaid-notes.md) |
| Search, tables, telemetry, layouts | Search exclusions, table rules, usage metrics, PARA / llm-wiki templates | [contracts/](docs/contracts/) |

**Optional features** — a setting or install extra turns these on:

| Extension | What it adds | Docs |
|-----------|--------------|------|
| Multi-vault | Several vaults behind one engine; foreign OKF bundles as read-only vaults | [multi-vault.md](docs/multi-vault.md) |
| HTTP, Docker | One shared server for many clients; containerized engine; `apo-engine call` against either | [transport.md](docs/transport.md) |
| Reranker | Local cross-encoder rescoring (`.[rerank]`) | [search-quality.md](docs/search-quality.md) |
| Other embedders | Ollama `bge-m3` or ONNX `fastembed` instead of EmbeddingGemma | [configuration.md](docs/configuration.md#embeddings) |
| Search eval | Labeled hit@k / MRR harness (`just search-eval`) | [search-quality.md](docs/search-quality.md) |
| Telemetry | OTLP span export (`.[otlp]`), tool-use metrics | [telemetry.md](docs/contracts/telemetry.md) |
| Hermes projection | Desk projection for autonomous hosts | [hermes.md](docs/hermes.md) |

## Docs

| Doc | For |
|-----|-----|
| [docs/quickstart.md](docs/quickstart.md) | Install, MCP registration, verify, troubleshoot |
| [docs/onboard-prompt.md](docs/onboard-prompt.md) | Infer vault rules → propose persistent agent instructions |
| [docs/mcp-1.0.md](docs/mcp-1.0.md) | 1.0 MCP surface: `query` SQL views, `edit_note` / `edit_table`, etags, migration from 0.x tools |
| [docs/architecture.md](docs/architecture.md) | Engine, MCP and watcher; write path |
| [docs/vault-data.md](docs/vault-data.md) | Markdown, YAML and JSON notes; contracts; multi-vault |
| [docs/configuration.md](docs/configuration.md) | Environment variable reference |
| [docs/cli.md](docs/cli.md) | `apo`, `apo-local`, `apo-engine` |
| [docs/agent-throughput.md](docs/agent-throughput.md) | Agent habits that make Apo fast |
| [docs/tables.md](docs/tables.md) | Table row indexing and edits |
| [docs/toc-navigation.md](docs/toc-navigation.md) | `read_note(mode=toc)`, sibling hops, hash staleness, pagination |
| [docs/patch-note-ops.md](docs/patch-note-ops.md) | Patch ops for `apo-local patch`, with the MCP equivalents |
| [docs/glossary.md](docs/glossary.md) | Canonical vocabulary for vaults, contracts, projections, and catalogs |
| [docs/index-concurrency.md](docs/index-concurrency.md) | Indexer / latency internals |
| [VERSIONING.md](VERSIONING.md) | Semver, branch model, git release cut checklist |
| [UPGRADING.md](UPGRADING.md) | What changes per caller between releases, and what to do |

## Boundaries

- **Scope:** agents read, query and edit typed Markdown/YAML files in local vaults. Files are the truth; the index is rebuildable. A feature that does not serve this is an [extension](#extensions), off by default.
- **Hints, not actions:** Apo suggests lifecycle actions and never takes them on its own. Every hint names its evidence and a ready-to-run call, and can be ignored ([docs/hints.md](docs/hints.md)).
- **Runtime:** the engine runs on the machine that holds the vaults. HTTP and Docker share one engine between clients; they are not a cloud service.
- **Embeddings:** the default needs `llama-server` + EmbeddingGemma 2 running locally. Other backends are opt-in, and none is a drop-in for another without a reindex.
- **Conventions:** PARA, OKF and wiki layouts are optional vault contracts, not engine requirements. OKF is a contract Apo honors, not its identity.
