# Patch ops (`apo-local patch`)

Discriminated union on `op`. Files are source of truth; this document is the
contract for the ops JSON that `apo-local patch PATH OPS` takes. Over MCP, agents
use `edit_note` and `edit_table` instead: see [mcp-1.0.md](mcp-1.0.md#writes).

**Alias freeze:** keep existing aliases: top-level `heading`≡`scope.heading`. Do
**not** add new ones without an agent-success regression and a docs bump.

## Write routing

| Need | CLI | MCP |
|------|-----|-----|
| Prose under a heading / post-search add | `apo-local append` (`--heading`, `--chunk-hash`) | `edit_note(append=, heading=)` |
| One list item or dated log entry | `patch` `add_item` (keeps date order, renumbers, skips duplicates) | `edit_note(append="- …", heading=)` |
| Text after a specific line | `patch` `insert_after` (`after` = a copy of the line) | `edit_note(edits=[{after, new}])` |
| Frontmatter + section change in one call | `patch` (`set_field`, `replace_*`, …) | `edit_note(frontmatter_patch=, edits=)` |
| Create / full overwrite | `apo-local write` (overwrite needs `--expected-modified` or `--overwrite`) | `write_note` (overwrite needs `if_match`) |
| JSON / YAML catalog (`.json`, `.yaml`) | `patch` `set_field` / `delete_field` only | `edit_note(frontmatter_patch=)` |
| Many notes | `patch --items @file.json` | `edit_notes(items=[…])` |
| Table rows | `apo-local patch-table` (see [tables.md](tables.md)) | `edit_table(sql=)` |
| Move within a vault | — | `move_note(src, dst, if_match, overwrite?)` |
| Host promote / cross-vault copy | — | `apo_admin` `import_note` (`confirm=true`): copies a host `.md` or `other_vault:path` into the vault; never moves |
| Status / frontmatter sweeps | `apo-local filter --where … --fields …` | `query` over `notes` |
| Recent changes / file git log | `apo-local history` (`--path` + git contract → commits) | `query` over `notes` / `milestones` |

Pass `modified` from the last read or write as **`--expected-modified`** on the next
one for the same path. When the file's mtime moved because of an *unrelated* edit, a
scoped write still proceeds if **`--expected-frontmatter-hash` / `--expected-body-hash` /
`--expected-content-hash`** match. Reads return those hashes. A search hit's
`content_hash` hashes the chunk text: use it to spot change, not as a section
precondition (take that from `apo-local read`).

## Roles (not one overloaded “anchor”)

| Role | Meaning | Ops | Wire keys |
|------|---------|-----|-----------|
| **heading** | Section identity | `replace_section` | `heading`, **`chunk_hash`** (search hit) |
| **scope** | Search bound for find/replace | `replace_text` | `scope.heading` (canonical), top-level `heading` (alias), **`chunk_hash`** / `scope.chunk_hash` |

Conflicting pairs (`heading` vs `scope.heading`)
raise validation / `invalid_op` errors. Prefer canonical keys in new calls.

`chunk_hash` is resolved to a heading before apply. If the hash is missing from
the index but the op still has `heading` (and the note `path` is known), Apo
retries by heading and returns a soft `tip` to re-search.

## Ops (canonical shapes)

| op | Required | Optional |
|----|----------|----------|
| `set_field` | `field` | `value` |
| `delete_field` | `field` | — |
| `replace_text` | `find` | `replace`, `count`, `scope.heading` / `heading`, `chunk_hash` / `scope.chunk_hash` |
| `replace_section` | `heading` \| `chunk_hash` | `text` |
| `add_item` | `heading`, `item` | `position` (`auto` \| `first` \| `last`) |
| `insert_after` | `after` (a copy of the line), `text` | — |

A heading found only by its words ("log" for "Render log") works for adds,
which return `resolved_heading`. Destructive ops (`replace_section`,
`replace_text` scope, table ops) refuse it with `anchor_inexact` and the
heading to re-send.

```json
{"op": "set_field", "field": "status", "value": "active"}
```

```json
{"op": "set_field", "field": "todos[id=item-resolver].status", "value": "completed"}
```

```json
{"op": "set_field", "field": "todos", "value": [{"id": "a", "content": "…", "status": "pending"}]}
```

```json
{"op": "delete_field", "field": "draft"}
```

```json
{"op": "replace_text", "find": "old", "replace": "new", "scope": {"heading": "## Summary"}}
```

```json
{"op": "replace_section", "heading": "## Summary", "text": "Replacement body\n"}
```

**`text` is body only.** Pass the section via `heading` (or `chunk_hash`). A
leading markdown heading that repeats the anchor title is stripped on
`replace_section`, so callers that copy a section read into `text`
do not write double headers.

To add text (end or start of a section, or the end of the note), use
`apo-local append PATH TEXT --heading … --position end|start`. Apo 1.0 removed the
`append`, `prepend` and `append_eof` patch ops and the `target` alias.

Normalization (`ops_to_dicts` / apply path) strips aliases so the engine sees one
canonical shape per op.

## Frontmatter field paths (`set_field` / `delete_field`)

| Segment | Meaning | Example |
|---------|---------|---------|
| map key | Nested object key | `meta.owner` |
| list index | Element when parent is a list | `todos.0.status` |
| id selector | First list dict with matching field | `todos[id=item-resolver].status` |
| quoted key | Any key, written as a JSON string | `"due-date"`, `meta."b.c"` |

Markdown notes: frontmatter is **parsed → mutated → `yaml.safe_dump`'d** back into
the `---` fence (body unchanged). Multi-line keys like `todos:` update as a
subtree — no orphaned continuation lines. Fence whitespace/comments may be
reformatted. Pass structured `value` as a native list/dict (not a stringified
repr). String scalars stay strings (ISO timestamps are not coerced to dates).

YAML catalog notes use the same path grammar (maps, indices, `[id=…]`).

## `apo-local filter --where` nested match (related)

- `$elemMatch` — at least one list dict satisfies all inner predicates (AND).
- Dotted sugar — `{"todos.status": "pending"}` matches any element's field.
  Multi-field correlation on the **same** element requires `$elemMatch`.
