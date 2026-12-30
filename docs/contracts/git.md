# Contract template: Git (backup / remote)

**Status:** optional template · **Behaviors + machine telegraph + optional sync** · pairs with any layout (PARA, FamilyOS, OKF, llm-wiki)

Use when the vault is (or should be) a **git checkout** with an off-machine remote. Markdown on disk remains the source of truth for agents; the remote is the durable off-machine copy. The Apo **index is rebuildable** — never treat `index.db` as backup.

Encode the live contract in the vault (`system/config/git.md` prose + `system/contracts/git-contract.schema.yaml`). This file is a **template** to copy — not live Apo config.

**Runtime:** Apo loads the YAML to (1) gate the file-level git log (`apo-local history --path`) and (2) optionally run **git sync** when `sync.enabled: true` (write-debounce commit+push; idle scheduled `pull --ff-only`; MCP `git_sync`). Gateway `GitRemote` stays out of scope.

## Stance

| Layer | Role |
|-------|------|
| **Git remote** | Off-machine SoT for the markdown tree (clone/restore) |
| **Vault files** | What humans and agents edit day to day |
| **Apo index** | Rebuildable search cache — not a backup medium |
| **This contract** | Declares remote, never-commit, LFS, restore, optional sync |

## What to encode

| Field | Meaning |
|-------|---------|
| `remote` | Canonical clone URL |
| `host` | `github` \| `forgejo` \| `gitlab` \| `local` |
| `default_branch` | Usually `main` |
| `backup.expectation` / `cadence_hint` | When humans/agents should expect a push |
| `lfs` | Whether Git LFS is in play; `.sha256` sidecars in plain git when binaries exist |
| `never_commit` | Globs that must stay out of the remote |
| `sync` | Opt-in engine sync (`enabled`, debounce, pull interval, message template, block hook) |
| `restore` | Owner + one-line restore drill |

## Machine contract (encode in the vault)

Copy or adapt:

- Prose: `system/config/git.md` (behaviors + pointers)
- YAML: `system/contracts/git-contract.schema.yaml` — starter: [git-contract.schema.yaml](./git-contract.schema.yaml)

Fill `remote` / `host` for *this* vault. Keep `never_commit` aligned with the vault root `.gitignore`.

## Agent behaviors

1. **Never commit** paths matching `never_commit` (especially `*.db`, `.env`, `.apo/`, Passport keys, `*.sqlite`).
2. **Do not** force-push the vault’s default branch.
3. Apo MCP writes update files on disk; with `sync.enabled`, the watcher debounces commit+push. Prefer MCP `git_sync` for status / force run / rebase / heal / clear_block.
4. Tool-triggered `git_sync` `action=run` should pass an agent `message` (subject). Empty message / auto commits use `sync.commit_message_template` with `{iso_local}` → `YYYY-MM-DD HH:MM <tz>` (local zone, or `APO_TIMEZONE`), plus path tokens `{path_count}`, `{top_folders}` / `{paths_summary}`. A capped `Paths:` body trailer is always attached.
5. When binaries are stored: use Git LFS if `lfs.enabled`; keep `.sha256` digest sidecars in **plain** git (not LFS pointers only).
6. After a bare-metal restore: clone → point `APO_VAULTS_ROOT` / `APO_VAULT_PATHS` (or `APO_VAULTS`, or legacy `APO_NOTES_ROOT`) at the checkout → `just index --vault <id>` (or equivalent). Do not copy old `index.db` from backups unless debugging.
7. **History:** recent changes: `query` with `SELECT path, modified FROM notes ORDER BY modified DESC`; what a living note said before: the `milestones` view. **File-level** `git log` commits: `git log` in the vault, or `apo-local history --path <note>` with this contract active (YAML + `.git`).
8. **`ref=` catalog (read-only):** `read_note(path, ref=)`, `search_notes(…, ref=)` and `apo-local filter --ref` project notes from a reachable git tip at the **vault registry root** (`git -C <vault.root>`). Catalog is frontmatter/YAML; search is FTS-only (no embeddings / no `chunk_hash`). Writes never take `ref=`.

## `ref=` semantics

| | |
|--|--|
| **Source** | Exported git ref (branch, bookmark → `refs/heads/*`, or commit OID) |
| **Not source** | Dirty working tree / uncommitted jj workspace files |
| **`apo-local filter --ref`** | Builds/caches `ref_files` by `tree_oid` (LRU 8); `sort=modified` = git last-touch, not the file's modified time |
| **`read_note`** | Blob via `git cat-file`; `mode=toc` from ATX headings (no `chunk_hash`); no worktree `modified` / region hashes (uses `git_tip_modified` for display only); does not poison WT write CAS |
| **`search_notes`** | FTS5 over note bodies at the tip (`ref_fts`, same LRU as catalog); no embeddings / hybrid / `chunk_hash`. Follow up with `read_note(path, ref=)` |
| **Default when omitted** | Indexed **working tree** at the registry root (primary checkout) |

**jj + colocated vaults (e.g. compliance):** commit → bookmark (`feature/COMP-…`) → colocated export makes `refs/heads/feature/COMP-…` visible on the primary `.git` (no fetch). Then:

```text
search_notes("retention", folder=…, ref="feature/COMP-…", vault="compliance")
read_note("policies/….md", ref="feature/COMP-…", vault="compliance")
```

Omit `ref=` only when intentionally querying the indexed primary working tree. After merge + pull + reindex, `ref=` is optional.

**Discover tips:** `apo_admin(action=invoke, name=list_refs, vault=…)` lists `refs/heads/*` at the registry root. Unknown `ref=` errors name a few reachable heads and point at `list_refs` instead of a bare `not_found`.

## Runtime

| Feature | Gate |
|---------|------|
| `apo-local history --path` git log | Contract YAML + work tree |
| `search_notes` / `read_note` `ref=`, `apo-local filter --ref` | Vault root is a git work tree; ref must resolve (`rev-parse`) |
| Auto commit+push | `sync.enabled` + Apo write debounce (watcher) |
| Auto pull | `sync.enabled` + idle schedule (`git pull --ff-only`) |
| MCP `git_sync` | Contract active; `action=status\|run\|pull\|rebase\|clear_block\|heal` |

When another clone pushed first, sync fetches, rebases its local commits onto the new tip and pushes again (twice at most). On a conflict, a refused push or an auth failure: **stop and surface** — status in `.apo/git-sync-status.json` (`state=blocked`), the tool payload and `apo-engine doctor`. No force-push, no auto-resolve.

Remote unreachable (DNS, connect refused/timeout, dropped link) is **not** a block: `state=offline`, local commits continue, and the watcher retries pull + backlog push at 60s × 2^n (capped at `pull_interval_seconds`) until the remote answers. A legacy `blocked` status whose error is a network failure self-heals to `offline`.

Network ops never prompt (`GIT_TERMINAL_PROMPT=0`) and abort stalled transfers (`http.lowSpeedLimit`/`lowSpeedTime`). Every successful idle pull also pushes any local commits that are ahead of upstream. State lives in `<vault>/.apo/git-sync-status.json`; `git_sync action=status` reports it.

| State | Cause | What sync does |
|---|---|---|
| `ok` / `idle` | Last op succeeded | Normal debounce + idle pull |
| `offline` | Remote unreachable (DNS, connect refused/timeout, dropped link) | Keeps committing locally. Retries pull then push of the backlog at 60s × 2^n, capped at `pull_interval_seconds`. Clears itself when the remote answers. Does not run the block hook. |
| `blocked` | Conflict, diverged pull, refused push, auth/permission, unsafe tree | Stops, then probes at 120s × 2^n, capped at an hour (see Self-heal). Runs the block hook once. |

`action=rebase` is the explicit recovery when `pull` (ff-only) blocks because local commits exist the remote doesn't (another session's sync won the race): fetch, then replay local commits onto `origin/<default_branch>` so the follow-up push stays a fast-forward. A lost push race and a self-heal probe do the same rebase by themselves, onto the checked-out branch's upstream. On a rebase conflict, Apo aborts the rebase immediately (working tree never carries `<<<<<<<` markers into a note) and blocks same as any other failure; still no content auto-resolve.

### Self-heal

While `blocked`, scheduled commits and pulls do nothing, but the watcher probes the vault on the backoff above: commit pending writes locally, fetch, fast-forward or rebase, push. If all of that works the vault unblocks, so a repository someone fixed by hand with plain git recovers without `clear_block`. If anything fails it stays `blocked`, keeps the original `blocked_at` and does not run the block hook again. A block written by an older engine is probed at once.

- `git_sync action=heal` runs a probe now (needs `confirm`).
- `sync.self_heal: false` in the contract turns off both the probes and the rebase after a lost push race. A block then lasts until `clear_block` or `heal`.
- `index_health` and `apo-engine doctor` flag `git_sync_blocked`, and `git_sync_offline` after 24 hours offline. A flag makes `doctor` exit 1. Set a block hook to be told sooner.

### Block hook

Set `APO_GIT_SYNC_ON_BLOCK_ARGV` in the watcher's environment (for example in `.env`, which `watch.sh` and `launchd-watch.sh` export). The value is a JSON array: the program and its arguments. Apo runs it without a shell, in the vault root, once per block episode (not per tick, and never for `offline`). It exports `$APO_VAULT_ROOT` and `$APO_SYNC_ERROR` (first 800 characters), stops it after 20 seconds, and ignores its exit status, so a failing hook never masks the block. A malformed value is ignored with a warning.

macOS notification:

```bash
APO_GIT_SYNC_ON_BLOCK_ARGV='["osascript", "-e", "display notification (system attribute \"APO_SYNC_ERROR\") with title \"Apo sync blocked\""]'
```

There is no shell, so `$VAR` inside the array is not expanded. Read the variables from the program itself, as above, or make the array `["sh", "-c", "…"]`.

The vault contract's `sync.on_block_command` is **not read** (removed in 1.0, D23; ignored with a warning on 0.45): a contract is vault data, and vault data must not choose a command for the host to run. Contract lint reports a leftover key as unknown. Move the command to `APO_GIT_SYNC_ON_BLOCK_ARGV` and delete the key.

## Suggested `.gitignore` floor

```gitignore
.obsidian/workspace.json
.obsidian/workspace-mobile.json
.obsidian/workspaces.json
.obsidian/cache/
.trash/
.DS_Store
*.db
*.db-*
.env
.apo/
```

Add vault-specific secrets and local UI state as needed. Match `never_commit` in the YAML.

## Out of scope

- Auto-resolve / stash / reset — and rebase is opt-in via explicit `action=rebase`, never automatic on the idle pull path
- Laravel gateway `GitRemote` drivers, webhooks, or ECS git-sync sidecars
- Pull-before-commit on the write path (pull is idle/scheduled only)
- Choosing a host for you — fill `remote` when the vault has one
- Per-branch embedding indexes / dirty `tree=` worktree catalog
- Auto-inject `ref=` from agent cwd

## Mixing

Ship alongside [para.md](./para.md), [okf-bundle.md](./okf-bundle.md), or FamilyOS. One git contract per vault root. Multi-vault: each named vault has its own remote and live `system/config/git*`.
