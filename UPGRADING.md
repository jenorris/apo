# Upgrading Apo

What changes for each caller, and what to do about it. Release notes are in
[CHANGELOG.md](CHANGELOG.md); the 1.0 plan is [docs/release-1.0.md](docs/release-1.0.md).

## Who is affected

- **MCP agents and hosts** (Claude, Cursor, local models over HTTP or stdio)
- **Scripts calling `apo-local`**
- **The vault CLI `apo`** (and harnesses using `apo mcp`)
- **Plugin authors** importing `apo_engine` (for example apo-optima)

## 0.45 → 1.0 (in progress)

### Move to the 1.0 names on 0.45.2 first

From 0.45.2 the engine accepts and sends the 1.0 names next to the 0.45 ones,
so callers can switch before the engine does instead of on the same day:

| Do now (works on 0.45.2 and 1.0) | Instead of (refused or gone in 1.0) |
|---|---|
| `expected_modified=` / `--expected-modified` | `expected_mtime=` / `--expected-mtime` |
| read `modified` (float) from read and write replies | `mtime` |
| read `bytes` | `size`, `file_bytes` |
| read `actual_modified` from `stale_write` | `actual_mtime` |
| `filter_notes(sort="modified")` | `sort="mtime"` |
| `graph_neighbors(path, direction="in")` | `backlinks(path)` |
| `append_note(path, text, heading=, position=)` | `patch_note` ops `append`, `prepend`, `append_eof` |
| `heading=` on section ops | `target=` |

Each old name is counted (`write_guard.expected_mtime`, `filter_notes.sort_mtime`,
`mcp.backlinks`, `patch_note.append_ops`, `patch_note.target_alias`), so the
zero-deprecations week below now covers them, and `APO_STRICT_DEPRECATIONS=1`
refuses them. Reading `mtime` from a reply cannot be counted: search your
callers for it. Nested keys (search hits, `filter_notes` and `history` rows)
keep their 0.45 names until 1.0.

0.45 adds every new name and warns on every old one. 1.0 removes and flips.

### Before upgrading to 1.0

1. Run 0.45 with `APO_STRICT_DEPRECATIONS=1` for your launchd jobs and agents.
   Every deprecated call then behaves as 1.0 will (refused, or strict).
2. Watch `vault(request={action: "stats"})` → `deprecations`. When it shows zero
   for a week across MCP and CLI, you are ready.
3. Deploy the 0.45 vault CLI (`cli/apo.py`) to every machine first: it reads
   both the 0.45 and 1.0 reply shapes.

### Write defaults

| Today (0.45) | 1.0 | Do now |
|---|---|---|
| `write_note` over an existing note without `expected_mtime` works, warns (`write_note.blind_overwrite`) | Refused (`overwrite_unconfirmed`, with the current mtime) | Pass the mtime from your read, or `overwrite=true` / `apo-local write --overwrite` |
| `patch_note` without `strict` is best-effort; a partial patch warns (`patch_note.partial_default`) | Strict: all ops or none | Pass `strict=false` (`--no-strict`) where best-effort is intended |
| Unscoped `replace_text` also edits frontmatter (`replace_text.frontmatter_default`) | Body only | `body_only=true`, or `scope.heading` |

### Tools

| Old | New (available in 0.45) |
|---|---|
| `patch_note(ops=[{op: place, src, dst}])` (in-vault move) | `move_note(src, dst, overwrite?, expected_mtime?)` |
| `place` with a host file or another vault | `apo_admin invoke import_note` (`confirm=true`) |
| `apo_admin invoke delete_note` | `delete_note(path, expected_mtime?)` |
| `vault(action=lint, fix=true, confirm=true)` | `apo_admin invoke lint_fix` (`confirm=true`) |
| `vault(action=clone)` | `apo_admin invoke vault_clone` |
| `apo_admin invoke memory_status` | `apo_admin invoke status` |
| Hidden aliases `read`, `search`, `write`, `append`, `patch`, `filter` | `read_note`, `search_notes`, … |
| `history(path=, since=…)` (browse params ignored) | `history(path=)` alone, or browse without `path` |
| Resource `memory://vaults` | `apo://vaults` |

In 1.0 `vault` is read-only, and a refused call (`ok: false`) also sets the
MCP `isError` flag.

### Reply keys (1.0)

To be filled in as `develop` lands them (D6a/D6b): `source` → `path` on search
hits, backlinks `target` → `path`, `anchor` → `heading`, `size` → `file_bytes`,
`total_flaws` → `flaws_total`, and default-valued keys omitted.

### Host configuration

- Allow-lists: add `move_note` if you want it auto-approved. Never auto-allow
  `delete_note`, `vault` (until 1.0), or `apo_admin`.
- After any upgrade with schema changes, fully quit and reopen MCP hosts.

### Vault files

Contract files are renamed `system/contracts/<id>.schema.yaml` →
`<id>.yaml`. Both names are read throughout 1.x, so this is optional and never
urgent. Update plugins that read contract files directly (they should call
`apo_engine.vault_contracts.contract_path`) before running:

```bash
apo-engine contracts migrate --vault-path <vault>            # dry run
apo-engine contracts migrate --vault-path <vault> --apply
```

### Environment and CLI names

Deprecated `APO_*` environment names warn once per process and are listed under
`deprecated_env` in `apo_admin status`; rename them to the canonical name shown.
`apo-remote` (Go) is optional for the vault CLI, which talks HTTP itself.

### Rollback

Check out the last 0.45 tag in the clone that serves the install and run
`just setup`. Contract files are dual-read, so vaults need no rollback.
