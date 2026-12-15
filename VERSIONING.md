# Versioning & release

Semver for `apo-engine` (`MAJOR.MINOR.PATCH`). Tags are `vX.Y.Z`; pre-releases
`vX.Y.Z-rc.N` (Python version `X.Y.ZrcN`). The changelog is the source of truth
for what shipped; GitHub Releases are the public cut notes.

## When to bump

| Bump | Use when |
|------|----------|
| **MAJOR** | Breaking MCP tool, schema or reply changes agents cannot ignore |
| **MINOR** | New capabilities, deprecations, or intentional behaviour shifts (compat preserved) |
| **PATCH** | Fixes, docs-only follow-ups you want tagged, small ergonomics |

Docs-only commits may land on `main` without a bump. Tag when you want a named
install/upgrade checkpoint.

## Branches

| Branch | Holds | Version |
|--------|-------|---------|
| `main` | Always releasable. Fixes, additions, deprecation warnings. | `0.4x.y` |
| `develop` | The next major: removals, default flips, and features that depend on them. | `1.0.0.devN` |
| `release/X.Y` | Stabilization of a major cut from `develop`; rc tags. Merged to `main` at `X.Y.0`. | `X.Y.0rcN` |
| `maint/X.Y` | Critical fixes for the previous minor after a major ships (30 days). | `X.Y.z` |

Rules:

- **Expand on `main`, contract on `develop`.** A new name ships on `main` beside
  the old one; the old one works and carries a `deprecated` code for one minor;
  `develop` deletes it. Aim for nothing breaking without a warning first; when
  an operator decision removes a name with no `main` warning (1.0: D11, D12),
  record it in the release plan and in `UPGRADING.md`, and say how the soak
  gate covers it.
- Fixes land on `main` first. After every `main` tag, merge `main` into `develop`
  (`chore/sync-main-into-develop`). Never cherry-pick `develop` to `main`.
  `CHANGELOG.md` uses `merge=union` on `develop`.
- Feature work: one branch per change, one PR, into `main` (expand) or `develop`
  (contract). Stacked PRs are fine; GitHub retargets them as the base merges.
- Plan for the current major: [docs/release-1.0.md](docs/release-1.0.md).

## Files that must stay in sync

1. [`engine/pyproject.toml`](engine/pyproject.toml) — `[project].version`
2. [`engine/src/apo_engine/__init__.py`](engine/src/apo_engine/__init__.py) — `__version__`
3. [`cli/apo.py`](cli/apo.py) — `VERSION` (vault CLI and `apo mcp` serverInfo)
4. [`CHANGELOG.md`](CHANGELOG.md) — move `## [Unreleased]` under `## [X.Y.Z] — YYYY-MM-DD`
5. [`engine/uv.lock`](engine/uv.lock) — `cd engine && uv lock` after the bump (only the `apo-engine` line changes)

## Cut checklist (git)

Work in a worktree, never in the clone that serves a live install (an editable
install makes a pull live at once):

```bash
git -C <clone> fetch origin
git -C <clone> worktree add ../apo-release-X.Y.Z -b release/X.Y.Z origin/main
cd ../apo-release-X.Y.Z/engine && uv sync --locked --extra mcp --extra dev   # never `just setup` here
```

1. **Changelog** — promote Unreleased to `## [X.Y.Z] — YYYY-MM-DD` (Added /
   Changed / Fixed), keep an empty `## [Unreleased]`. Note upgrade cues when MCP
   schemas change, and link `UPGRADING.md` for anything deprecated or removed.
2. **Bump** — the files above; `cd engine && uv lock`.
3. **Check** — `just test`, `just cli-test`, `scripts/check_public_facts.py`,
   `scripts/check_stale_vocabulary.py`. A reply-shape change needs a regenerated
   `engine/tests/fixtures/reply_shapes.json` and a changelog line.
4. **PR** — `Release Apo X.Y.Z: <one-line why>` into `main` (or `release/X.Y` for an rc). Merge when CI is green.
5. **Tag + release**

```bash
git tag -a vX.Y.Z -m "Apo X.Y.Z" origin/main && git push origin vX.Y.Z
gh release create vX.Y.Z --repo jenorris/apo --title "vX.Y.Z" --latest --notes-file <changelog section>
```

6. **Deploy** — stop the jobs that run from the live clone, check out the tag
   there, `just setup`, restart. `just link-bins` refuses to run from a linked
   worktree (`APO_LINK_FROM_WORKTREE=1` overrides).

## Pre-releases

`release/X.Y` is cut from `develop` when the soak criterion holds (for 1.0: seven
days of zero deprecation counts in `vault(action=stats)`, launchd jobs under
`APO_STRICT_DEPRECATIONS=1`). The gate sees only names that carry a warning
code on `main`; see the release plan for removals it does not cover. Tag `vX.Y.0-rc.N` from it, dogfood, fix on the
release branch (and back-merge), then tag `vX.Y.0` and merge to `main`.

## Hygiene

- After an upgrade with schema changes, fully quit MCP hosts so tool schemas reload.
- Keep personal or employer absolute paths out of tracked release notes.
- Do not move a published tag unless you intend to retag.
