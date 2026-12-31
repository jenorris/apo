# Apo 1.0 MCP surface

The 1.0 MCP surface is **11 tools, about 14k chars** of descriptions and schemas. In 0.45 it was 13 tools and 24k chars.

- **Reads:** one read-only SQL tool.
- **Writes:** two tools built on universal syntaxes, plus `edit_notes` for an all-or-nothing batch.
- **Concurrency:** one `etag`.

Evidence for each choice is the 2026-12 bake-off: `engine/benchmarks/sql_bakeoff/` and the
report in its results folder.

| Tool | Job |
|---|---|
| `query(sql, vaults?, limit?)` | Read-only SQLite over the index of every vault you may read |
| `search_notes(query, …)` | Hybrid meaning + keyword search; hits carry `chunk_hash` |
| `read_note(path \| chunk_hash, …)` | Note or section text from disk; reply carries `etag` |
| `write_note(path, content?, frontmatter?, if_match?)` | Create a note, or replace one whole (needs `if_match`) |
| `edit_note(path, if_match, frontmatter_patch?, edits?, append?, heading?, position?)` | Change part of a note |
| `edit_notes(items, vault?)` | Up to 500 `edit_note` changes, all or nothing |
| `edit_table(path, sql, if_match, heading?)` | One `UPDATE` / `INSERT` / `DELETE` on a note's GFM table |
| `move_note`, `delete_note` | Move/rename with link rewrite; delete |
| `vault(request={action})` | Registry, contracts, stats, lint, export, `schema` |
| `apo_admin` | Engine admin |

## `query`

The tool description is generated at server start. It holds one `view(columns);` entry per view, with
the live frontmatter keys (most used first, cut to fit about 1,140 characters; the rest are still columns and are in `schema()`) as `notes` columns, plus four rules. It has no example queries: the
bake-off found that examples cost tokens and did not help.

| View | Columns |
|---|---|
| `notes` | `path, vault, okf_type, title, modified, bytes, fm`, plus every frontmatter key. `fm` is the whole frontmatter as JSON, cut at 600 characters (`cells_cut` in the reply; use `json_extract(fm,'$.key')` or the key's column). Other text cells cut at 2,000 |
| `props` | `path, vault, key, value`: one row per scalar or list item |
| `links` | `source, vault, target, target_name, source_name, kind, status, target_vault, heading, line, text`. A cross-vault row (`status='foreign'`) has `target` resolved to a path in `target_vault` when that vault is in the query |
| `chunks` | `path, title, vault, heading, chunk_hash, ord, start_line, text` |
| `fts` | `path, title, vault, heading, chunk_hash, text, rank`. Needs `WHERE q='fts5 query'` |
| `milestones` | `path, title, vault, id, version, date, author, source, summary, field, old_value, new_value, change`. `change` is `set`, `added` or `removed`; a removed list item is in `old_value`. Every change has a row, including those a long `summary` leaves out as `(+N more)` |
| `types` | `vault, okf_type, registered, class, history_fields, notes`: the OKF contract's type registry plus every type a note uses (`registered=0`: no contract defines it) |
| `link_fields` | `vault, key, kind`: frontmatter keys whose links are graph edges. In `schema()`, not in the tool description |
| `within` | `vault, path, name, ancestor, ancestor_name, depth`: containment at any depth over `part_of`, `located_at`, `located_in`, `contained_in` and `inside` links, plus any kind the contract marks as containment (see below) |
| `edges` | `vault, path, name, from_name, to_name`: notes with `route_from` and `route_to` links (routes), plus any pair the contract declares (see below). Join `notes` for their fields |
| `fields_at` | `path, vault, field, value, as_of`: a note's frontmatter as it stood on a date, rebuilt from `milestones`. Needs `WHERE as_of='YYYY-MM-DD'` (a literal; up to 4 dates). In `schema()`, not in the tool description (see below) |

Contract settings for `within` and `edges` (OKF contract, top level):

```yaml
link_fields:
  - {key: place, kind: held_at, contains: true}   # this kind counts as containment in `within`
containment_kinds: [hosted_by]                     # more kinds, without a link field entry
edge_kinds:                                        # extra (from, to) kind pairs for `edges`
  - {from: departs, to: arrives}
```

`within` uses the built-in kinds plus every kind marked `contains: true` or listed in `containment_kinds` (top level or a path rule's `link_fields`). `edges` always includes `route_from`/`route_to` and adds each declared pair. With several vaults the declarations of all attached vaults apply to the query. `vault(contracts)` flags bad slugs or shapes.

`fields_at` (prototype). It starts from the current frontmatter in the index and undoes every `milestones` change dated after `as_of`, newest first: `set` puts back `old_value`, `added` drops the item, `removed` restores it. One row per scalar, or per list item. Limits:
- Only as accurate as the sidecar. Same-day edits coalesce into one milestone, so only the end-of-day state is known and intermediate states are lost (unless the contract sets `history_every`).
- Dates are the real write dates, not note dates; notes with no history show today's value.
- Milestone summaries cut values at 40 characters, so a longer past value comes back cut.
- Only fields in a living note's `history_fields` are recorded; for other fields the row shows today's value.
- Dict-valued fields are skipped. Cost grows with notes x fields x dates.

```sql
SELECT path FROM fields_at WHERE as_of='2026-11-05' AND field='status' AND value='wounded';
```

Repeated calls: if a session repeats a `query`, `read_note` or `search_notes` call with the same arguments and gets the same result, and nothing has written to the vault since (same-session writes, or any change to an index file), the reply gains `repeat_of: <n>` (the earlier call's number in the session) and a short `tip`. Nothing else in the reply changes. Session = the client's conversation id (`_apo.conversation_id`), else the stdio process; memory is the last 64 calls per session, in process only.

Rules:
- Frontmatter values have `[[links]]` unwrapped.
- Text compares ignore case.
- Columns named after SQL words are quoted: `"from"`, `"to"`.
- Every reply reports `index_lag`. While the index lags, a `warning` names the lagging paths that can matter: a returned row may hold old values, or a lagging note left out of the rows changed a field the query filters on, so it may now match. Confirm those notes with `read_note`, which reads the disk.
- The warning checks returned rows against every lagging note and says how many more lag. `index_lag` lists at most 5 per vault.
- Without `vaults=`, a vault that has no index yet is skipped and named in `warning`. Asked for by name, it is an error (`no_index`).
- One query reads at most 10 vaults. With more registered, pass `vaults=[…]` (`too_many_vaults` otherwise).
- History recorded before 1.0 kept only `(+N more)` for changes a summary had no room for. When such a note is in the rows, `warning` says its history is incomplete.
- A 0-row reply that compares frontmatter columns adds `hint`: the values those columns actually hold.

Safety:
- each index is attached `mode=ro`;
- an authorizer allows `SELECT` over the views only;
- row and time caps apply;
- vault-scoped tokens and personas see only their vaults (see [multi-vault.md](multi-vault.md#vault-scoped-clients-tokens-and-personas)).

```sql
SELECT title FROM notes WHERE okf_type='character' AND status='dead';
SELECT n.title FROM notes n JOIN props p USING (vault, path) WHERE p.key='tags' AND p.value='spy';
SELECT source_name, kind FROM links WHERE target_name='Harrow';                         -- backlinks
WITH RECURSIVE inside(name) AS (SELECT 'Harrow' UNION SELECT l.source_name FROM links l
  JOIN inside i ON l.target_name=i.name AND l.kind='part_of') SELECT * FROM inside;    -- graph walk
SELECT title, old_value FROM milestones WHERE field='status' AND new_value='dead';      -- history
SELECT path FROM notes ORDER BY modified DESC LIMIT 10;                                 -- recent
SELECT name FROM within WHERE ancestor_name='Harrow';                                   -- nested containment
WITH RECURSIVE r(at, h) AS (SELECT 'Harrow', 0 UNION ALL SELECT e.to_name, r.h + n.hours FROM r
  JOIN edges e ON e.from_name=r.at JOIN notes n USING (vault, path) WHERE n.status='open' AND r.h < 48)
  SELECT min(h) FROM r WHERE at='Greyspire Tower';                                      -- shortest route
```

Not in the engine: geometry (coordinates, distances, polygons, point-in-area) and travel-time routing. Notes may hold a `coords:` field or link a GeoJSON file, but the math belongs in a helper outside the engine; `query` covers topology only (`part_of` containment, route notes and their fields).

## Writes

**`etag` / `if_match`.**
- `read_note` and every write return `etag`.
- Changing an existing note needs `if_match=<etag>`. A stale etag returns `stale_write`: re-read and retry.
- A read that shows only part of a note (`heading`, `chunk_hash`, `mode=toc`, `max_chars`, a line
  range, or `fields` that hide keys) returns an etag ending in `-partial`.
  - Every tool but `write_note` takes it, and the etag that edit returns is partial too.
  - `write_note` on an existing note refuses it (`partial_read`), because replacing the note could
    drop text the caller never saw. Use `edit_note`, or `read_note(path, force=true)` first.
- One opaque value replaces `expected_modified` and the three `expected_*_hash` params.

**`edit_note`** does everything below in one call:
- `frontmatter_patch`: a JSON Merge Patch ([RFC 7386](https://www.rfc-editor.org/rfc/rfc7386)).
  - Keys set values, `null` deletes, nested objects merge, and lists are replaced whole.
  - `null` for a key the note lacks does nothing, and `{}` leaves an existing mapping as it is. A patch with nothing to change succeeds with `noop: true`.
  - Names inside an object are plain keys: `{"meta": {"b.c": 1}}` sets the key `b.c` in `meta`.
  - A top-level name is the note's key of that name if it has one. Otherwise it may be a field path
    (`meta.owner`, `todos[id=x].status`, `meta."b.c"` with a quoted key), and any other name is a new key.
  - Name a key as `read_note` shows it: YAML `2024:` is `"2024"`, and a bare `on:` is `"true"`.
  - JSON types are kept: `6` stays an integer.
  - Also, a numeric or boolean string sent for a numeric or boolean field keeps that field's type.
- `edits`: body edits.
  - `[{old, new}]` replaces `old`, which must match exactly once (`edit_not_unique` / `edit_not_found`).
  - `{old, new, all: true}` replaces every occurrence.
  - `{after, new}` inserts after the one line containing `after`. After a list item, the insert becomes the next item and numbered lists are renumbered.
  - With `heading`, all edits, `{after, new}` included, are scoped to that section.
  - `new` is required and must be a string; `""` deletes `old`. An unknown key is refused (`bad_request`).
- `append`: added at the end (`position: "start"` for the start) of the note, or of the `heading` section.
  A single list item or table row under a heading joins that section's list or table in its order; dated lists stay sorted.

A retitle is a frontmatter change, and links can name a note by its title. When
`edit_note` or a `write_note` overwrite changes `title`, and in-vault links reached the
note by the old title (not by its file name), the reply carries `warning` with how many
of those links no longer resolve, plus a `tip`: set the title back, `move_note` the file
(links follow), then retitle; or rewrite the links. Resolution follows the link index:
a path wins, and a bare name resolves when exactly one note has that stem or title.

**`edit_notes`** (more tier, not in `core`) applies many `edit_note` changes as one write.
- `items: [{path, if_match, frontmatter_patch?, edits?, append?, heading?, position?}]`:
  each item means exactly what the same `edit_note` call means. Up to 500 items, one
  vault, each path once.
- All or nothing. Every item's `if_match` is checked under the note locks before
  anything is computed or written; then every new text (and history stamp) is computed
  in memory; then all notes and sidecars commit in one transaction (the D14 move journal).
- Any failure writes nothing. The reply has `error: "batch_failed"` and `failed:
  [{index, path, error, message}]` for every item that failed its check.
- A crash mid-commit is rolled back on the next batch, move or watcher start. A note
  changed after the crash is kept as it is and named in `warning`; the text it had before
  the interrupted change is saved in `txn/kept/` in the engine's runtime folder.
- Success: `{ok, written, results: [{path, etag, noop?, warning?, tip?}]}`.
- There is no shared `cause` yet; the batch will take one when single-note writes do.

**`move_note(overwrite=true)`** over a note that has history keeps it: the replaced
note's milestones stay first, the moved note's follow (renumbered), and one milestone
records the merge, all inside the move's transaction. An orphan sidecar (no note at
`dst`) is still dropped.

**`edit_table`** runs one SQL statement on an in-memory copy of the note's single GFM table, named `t`, with the header cells as columns.
- Anything except `INSERT` / `UPDATE` / `DELETE` on `t` is refused.
- Cells are text and are written back as they were (`007`, `2.50`), but a comparison with a number is numeric: `Qty > 1`, `Qty = 1`, `Qty IN (1, 2)`. A blank or non-number cell never matches `<`, `>` or `BETWEEN`. Two columns (`Stock < Min`) compare as numbers when both cells hold one.
- `num(x)` is the number a text holds, or NULL. Other expressions compared with a number need it: `num(replace(Price, '$', '')) > 100` (refused without it, with the fix in the message).
- Deleting every row keeps the header.
- Limits: 2 seconds, 4 MB per value, 10,000 rows (`timeout`, `bad_sql`, `too_large`). Nothing is written when one is hit.
- The result is written back through the guarded `replace_table` op, so contracts, history and indexing behave as before.
- If the note has several tables, pass `heading=`.

## Migration from 0.45 tool names

Calling a removed tool returns `unknown tool '<old>': use <new> (<hint>)`.

| 0.45 | 1.0 |
|---|---|
| `filter_notes(where={status: "open"}, folder="p/")` | `query(sql="SELECT path FROM notes WHERE status='open' AND path LIKE 'p/%'")` |
| `graph_neighbors(path, direction="in")` | `query(sql="SELECT source FROM links WHERE target_name='X'")` |
| `history()` browse | `query(sql="SELECT path, modified FROM notes ORDER BY modified DESC")` |
| `history(path=)` milestones | `query(sql="SELECT * FROM milestones WHERE path='…'")` |
| `patch_note set_field / delete_field` | `edit_note(frontmatter_patch={field: value, gone: null})` |
| `patch_note replace_text` (`count="all"`, `scope.heading`) | `edit_note(edits=[{old, new, all: true}], heading=)` |
| `patch_note replace_section` | `edit_note(edits=[{old: <section body>, new}], heading=)` |
| `patch_note insert_after` | `edit_note(edits=[{after, new}])` |
| `patch_note add_item` | `edit_note(append="- item", heading=, position=)` |
| `append_note(text, heading, position)` | `edit_note(append=, heading=, position=)` |
| `patch_table` ops | `edit_table(sql="UPDATE t SET … WHERE …")` |
| `expected_modified` / `expected_*_hash` | `if_match=<etag>` |
| `vault(request={action: query})` | `query(sql=)` |

Not on MCP any more: `history(path=)` git commit log. Use `git log` in the vault, or `apo-local history`.
The vault CLI (`apo`) and `apo-engine call` use the 1.0 tools.
