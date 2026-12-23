# Agent throughput (Apo)

Habits that cut MCP round-trips more than further embed latency work. Desk agents should treat these as defaults.

## Decision tree (before any Apo call)

1. **Catalog / status / `okf_type`** → `query` over the `notes` view, e.g. `SELECT path, status FROM notes WHERE okf_type='Task' AND path LIKE 'projects/%'` — works for MD frontmatter **and** `.yaml` / `.yml` catalog notes. For oldest/newest-by-field pages (e.g. cold threads): `ORDER BY last_activity LIMIT n`; do not re-sort client-side or use OKF `timestamp` as age.
2. **Known path** → `read_note` / `edit_note` / `write_note` (skip search)
3. **Meaning recall** → `search_notes` with **`folder=`** or **`folders=[]`** when PARA bucket is known
4. **Need more than a snippet** → `read_note(chunk_hash=)` (not full-file `read_note`)
5. **Append/edit from a hit** → `read_note(chunk_hash=…)` for that section and its `etag`, then `edit_note(path, if_match, heading=…)` — do **not** read the whole note
6. **Dual-write** → parallel tools in one turn, same `vault=`
7. **Multi-path edit** → one `edit_note` call per path, same `vault=`; `edit_notes(items=[…])` when all of them must land or none (scripted batches: `apo-local patch --items @file.json`)
8. **Structure-only atom** → prefer `write_note` / `edit_note(frontmatter_patch=)` on a `.yaml` or `.json` path (no `append` / headings; `.json` is written raw — no OKF wrapper)

## Hard defaults

- Require **`folder=`** or **`folders=[]`** whenever the PARA bucket is known; unscoped search is a smell.
- Pass **`if_match`** on every write to an existing note: the `etag` from the last read or
  write of that path. Each write returns the next one.
- Cap full-file `read_note` (no `heading` / `max_chars`) unless doing a full rewrite.
- Dual-write must be **parallel** MCP calls; end-of-turn gate fails if only one side landed.
- `edit_note` wire: **`frontmatter_patch={field: value}`** sets fields (null deletes, lists are replaced whole); **`edits=[{old, new}]`** replaces text that matches exactly once (`all: true` for every match), **`[{after, new}]`** inserts after a line. One path per call.
- Body keys on MCP: **`edit_note` → `append=`**; **`write_note` → `content=`** only. Never pass `heading=` to `write_note`.
- Move/archive: **`move_note(src, dst)`**. Copy in from the host or another vault: `apo_admin` `import_note`.

## Fast path (cheat card)

```
query(notes) → search(+folder|folders) → read_note(chunk_hash) → edit_note(append, heading) + if_match
                                                               ↘ edit_note(frontmatter_patch | edits, heading) + if_match
YAML atoms: query(notes) → read_note → edit_note(frontmatter_patch) + if_match
# Coldest-N: query("SELECT path, last_activity FROM notes WHERE … ORDER BY last_activity LIMIT n")
```

## Soft engine tips

Successful responses may include a non-fatal **`tip`** field:

- `search_notes` without `folder=` / `folders=` → tip to pass scope (includes top-level dir names when known)
- Follow-up `apo-local` write to a path read earlier in the same process without `--expected-modified` → tip with the value to pass (MCP refuses instead: `if_match` is required)
- Stale `chunk_hash` with path+heading fallback → tip to re-search for a fresh hash

## Corpus `flaws[]` (library scribe)

Successful write / `vault(request={action: "lint"})` / opt-in `read_note(lint=true)` responses may include **`flaws[]`** (corpus quality — **not** habits):

| Field | Meaning |
|-------|---------|
| `tip` | Agent habits only |
| `warning` | Ops / degraded mode only |
| `flaws` | Deterministic corpus defects |

- Branch on `flaws[].code` + `remediation` (`auto` \| `llm` \| `human`), not `message`
- `remediation: llm` → apply `suggested_op` once per finding per turn (`needs` = keys you must write a value for). Stop if the same `code`+`path`+`evidence` reappears
- `remediation: human` → surface; do not invent taxonomy
- Soft OKF may **dual-emit** prose `warnings` and structured `flaws` during the compat window — prefer `flaws`
- `format.trailing_ws` is auto-fixed on write (`status: fixed`); `apo_admin` `lint_fix` (`confirm=true`) for mechanical fixes only
- `vault(request={action: "lint", folder: …, limit: …, offset: …})` for backlog — do not unbounded lint→fix loops

See [library-scribe.md](library-scribe.md).

Search hits include **`bytes`** and **`section_bytes`** — check before expand; never bare `read_note(heading=)` after search (duplicate headings). Anchor via **`chunk_hash`** only.

Do not treat `tip` as failure; `warning` remains for watcher / path issues. Search hits include float **`modified`** for threading into writes.

## Tables + ToC flow (0.6)

Structured content follows the same anchor-first discipline as prose:

```
read_note(mode=toc) → read_note(chunk_hash=)               # outline, then one section
search(natural language) → row hit (chunk_kind=table_row)   # path, heading, row_key
read_note(chunk_hash=row, format=row) → etag → edit_table(path, if_match, sql="UPDATE t SET … WHERE …")
```

- **Orient with `mode=toc`** before dumping a big note — the outline carries a `chunk_hash` per heading with no bodies.
- **Address rows with `WHERE`** on the key column; pass `heading=` when the note has more than one table.
- **Row edits require `if_match`** — the note's `etag` from the read; a stale one is refused. (`apo-local patch-table` ops take `expected_content_hash` or `expected_row_hash` per row.)
- **After a row/table write, re-search** (or wait for the watcher) before reading by `chunk_hash` — the response returns `reembed: pending`, not a live searchable hash. A write is on disk immediately but reaches the index only after the watcher runs; the bound is `APO_WATCH_DEBOUNCE` (default 2s) with a live watcher, unbounded without one. **Poll for the content — do not sleep for the bound.** See [index-concurrency.md](index-concurrency.md#read-after-write-visibility-bound) and `ops.index_visibility()`.
- **Bulk ingest**: `apo-local write --sections` with `content_type: csv|json` for a new note; `apo-local patch-table` `replace_table` with `merge=upsert` for an existing one — fuzzy header mapping rejects ambiguous columns unless `allow_new_columns=true`.

## Diagrams + Mermaid (0.7)

Standalone `.mmd` files and fenced ` ```mermaid ` blocks in markdown index as **`mermaid_*`** chunks (table analog — flattened embed text, not raw syntax):

```
query(sql="SELECT path, title FROM notes WHERE okf_type='Diagram' AND path LIKE 'diagrams/mermaid-catalog/%'")
search_notes(query, folder="diagrams/mermaid-catalog") → mermaid_node hit
read_note(chunk_hash=…, format=node)   # structured node payload
```

- **Catalog join** on `diagrams/mermaid-catalog/<slug>/diagram.mmd` — `diagram_id` := catalog slug; see [mermaid-notes.md](contracts/mermaid-notes.md).
- **Fenced-md** in `.md` notes uses the same chunk kinds; breadcrumb = note title + section heading.
- **Eval**: `search-eval-mermaid-compliance.yaml` + `expect_chunk_kind` / `expect_entity` scoring.

See [mermaid-notes.md](contracts/mermaid-notes.md).

## Tables (0.6+)

- **Column renames/adds/drops** go through the `alter_table_schema` op of `apo-local patch-table` with `confirm=true` (they re-embed every row).

See [tables.md](tables.md) and [toc-navigation.md](toc-navigation.md) for the full contract.

## Habit KPI gate (optional)

Agents may self-check via **`vault(request={action: "stats", days: 7})`** (habit rollups from embedded `~/.apo/metrics.sqlite`).

Targets (rolling 7d, primary collection):

| Metric | Target |
|--------|--------|
| `folder_set` / `search_notes` calls | ≥ 80% |
| `query` calls vs `search_notes` | rising share for status/catalog work |
| `write_habits.expected_modified_set` / `write_habits.edit_calls` (`vault stats`) | 100% on MCP (`if_match` is required) |
| `edit_note` ValidationError rate | near zero |
| `read_note(chunk_hash=)` / search | > 0 when search→section is common |

**Operator traces:** Cursor OTel hooks → otlp-mcp + Jaeger (`just telemetry ui` on Workbench). Disable Apo habit recording: `APO_TOOL_METRICS=0`. Paths when vault ships [telemetry contract](docs/contracts/telemetry.md).

## End-of-turn checklist

Before the final reply on an Apo turn:

1. `folder=` / `folders=` on search/filter when known?
2. Only the columns you need in a status `query`?
3. Parallel dual-write same `vault=`?
4. Last `etag` → `if_match` on follow-up writes?
5. Regenerating a whole JSON/YAML blob? Prefer `edit_note(frontmatter_patch=)` on the `.json` / `.yaml` path.
