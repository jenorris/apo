# Apo — personal KB engine. Task surface for engine (python) only.
# `just --list` is the self-documenting manifest.

set dotenv-load := true

# PATH binaries linked from the locked development environment — override via env
# if your install lives elsewhere. These recipes deliberately keep shelling out to
# apo-engine/apo-local/apo-mcp by their original names (not the unified `apo`/`apo
# engine ...` entry point added alongside them) so `just` keeps working immediately
# after a fresh `just setup`, before any manual re-registration of MCP/launchd/shell
# config — see README.md's "CLI entry points" table for the equivalent `apo`
# commands to reach for by hand (`just search` == `apo search` [apo-local backend],
# `just stats` == `apo engine stats`, etc).
eng := env_var_or_default("APO_ENGINE_BIN", "apo-engine")
local_bin := env_var_or_default("APO_LOCAL_BIN", "apo-local")
mcp_bin := env_var_or_default("APO_MCP_BIN", "apo-mcp")
# Dev-venv python — only for `inspect`/`tool-list`, which load the server module
# straight from source so they always reflect uncommitted local changes.
mcp_py := "engine/.venv/bin/python"
mcp_srv := "engine/src/apo_engine/mcp/server.py"

default:
    @just --list


# Sync the authoritative lockfile and link its console scripts onto PATH.
# The locked sync removes packages outside the lockfile, so watch-hook plugins
# are reinstalled after it: apo-optima from APO_OPTIMA_DIR (default ../optima)
# when that checkout exists. A missing checkout is skipped.
setup:
    command -v uv >/dev/null 2>&1 || { echo "uv not found on PATH — install it first (e.g. brew install uv)"; exit 1; }
    cd engine && uv sync --locked --extra mcp --extra dev --extra otlp
    optima="${APO_OPTIMA_DIR:-{{ justfile_directory() }}/../optima}"; if [ -f "$optima/pyproject.toml" ]; then uv pip install --python engine/.venv/bin/python --no-deps -e "$optima"; else echo "apo-optima: no checkout at $optima — skipped"; fi
    just link-bins
    @if command -v go >/dev/null 2>&1; then just client-install; else echo "go not found — skipping apo-remote (optional: apo talks HTTP without it; apo-engine call|tools need it)"; fi
    @echo "ready — ensure ~/.local/bin is on PATH, then run 'just ollama', 'just index', and 'just mcp'"

# PATH links only (no uv sync). Naming: `apo` = the vault CLI (cli/apo.py);
# `apo-engine` = admin/index + raw MCP (`apo-engine call|tools`); `apo-remote` =
# the Go MCP client both of those use; `apo-local`/`apo-mcp` unchanged.
link-bins:
    #!/usr/bin/env bash
    set -euo pipefail
    # A linked worktree (develop, a feature branch) must not repoint the live
    # install's PATH links. Override with APO_LINK_FROM_WORKTREE=1.
    if [ "$(git rev-parse --git-dir)" != "$(git rev-parse --git-common-dir)" ] && [ "${APO_LINK_FROM_WORKTREE:-}" != "1" ]; then
        echo "link-bins: refusing from a linked worktree ({{ justfile_directory() }}); set APO_LINK_FROM_WORKTREE=1 to override" >&2
        exit 1
    fi
    mkdir -p "${HOME}/.local/bin"
    for bin in apo-engine apo-local apo-mcp; do ln -sfn "{{ justfile_directory() }}/engine/.venv/bin/$bin" "${HOME}/.local/bin/$bin"; done
    ln -sfn "{{ justfile_directory() }}/cli/apo.py" "${HOME}/.local/bin/apo"

# Build the Go MCP client (client/) onto PATH as apo-remote.
client-install:
    cd client && CGO_ENABLED=0 go build -trimpath -ldflags="-s -w -X main.version=$(git describe --tags --always)" -o "${HOME}/.local/bin/apo-remote" .

# Vault CLI tests (offline). The engine's Python: some tests run the engine's patch logic.
cli-test:
    cd cli && ../engine/.venv/bin/python -m unittest discover -s tests

# Lint the engine (ruff, correctness rules in engine/pyproject.toml).
lint:
    @test -x engine/.venv/bin/ruff || { echo "ruff not installed: add it to the dev extra and run uv sync --extra dev"; exit 1; }
    cd engine && .venv/bin/ruff check src tests

# Everything CI checks, in one command: tests, CLI tests, lint, public facts,
# stale vocabulary, filter_notes wire examples.
check:
    just test
    just cli-test
    just lint
    engine/.venv/bin/python scripts/check_public_facts.py
    engine/.venv/bin/python scripts/check_stale_vocabulary.py
    ./scripts/check-filter-notes-wire.sh

# Agent bench: every selected suite's reads and writes, one dated summary under
# engine/benchmarks/sql_bakeoff/results/, a comparison with the previous summary, and a
# non-zero exit when a gate fails (reads >= 95%, writes 100%, calls p90 within the cap).
# Needs a llama-server for the model (default alias `bench` on :8096; --port/--url/--model
# ALIAS@URL pick another; repeat --model to run two). No server: `just bench --dry-run`.
#   just bench                                   # base,hard,family,multi
#   just bench hard,family --repeat 4            # the rc.1 gate run
#   just bench hard --model bench --model b2@http://127.0.0.1:8098 --repeat 4
#   just bench hard --desc both --repeat 8       # description A/B (not gated)
# Offline checks of the bench itself (no model): `just bench-check`.
bench *args:
    cd engine && PYTHONPATH=src .venv/bin/python benchmarks/sql_bakeoff/bench.py {{args}}

# Offline validation of the bench fixtures, checkers and loop plumbing (no model server);
# add --scales 0,3200,10000 to check that filler leaves ground truth alone and time the index build.
bench-check *args:
    cd engine && PYTHONPATH=src .venv/bin/python benchmarks/sql_bakeoff/validate.py {{args}}
    cd engine && PYTHONPATH=src .venv/bin/python benchmarks/sql_bakeoff/cli_offline.py

# Re-sync the locked environment and refresh PATH links.
tool-reinstall:
    just setup

# Engine test suite (hermetic — never touches ~/.apo or your vault).
# PYTHONPATH=src so git worktrees hit this tree's sources (venv may be
# editable-installed against the primary clone).
# Runs in parallel (-n auto) when pytest-xdist is installed (`uv sync --extra dev`);
# pass `-n 0` to force serial, e.g. `just test -n 0 -x`.
test *ARGS:
    cd engine && PYTHONPATH=src .venv/bin/python -m pytest tests $(.venv/bin/python -c 'import xdist' 2>/dev/null && echo '-n auto') {{ARGS}}

# Hermetic interactive-search benchmark. Pass benchmark flags after `--`,
# for example: `just benchmark-search -- --samples 100 --output /tmp/apo.json`.
benchmark-search *ARGS:
    cd engine && PYTHONPATH=src .venv/bin/python benchmarks/interactive_search.py {{ARGS}}

ollama:
    @command -v ollama >/dev/null 2>&1 || { echo "ollama not found on PATH — install it first (e.g. brew install ollama)"; exit 1; }
    @curl -sf http://127.0.0.1:11434/api/tags >/dev/null 2>&1 && echo "ollama already up" || (OLLAMA_KEEP_ALIVE=0 ollama serve &)
    @sleep 1 && ollama list | head -5 || true

index *ARGS:
    {{eng}} index {{ARGS}}

reindex:
    {{eng}} index --rebuild

# apo-local's search (ops.search) — apo-engine's own duplicate `search` subcommand
# was removed (same backend, subset of flags); use apo-local's flags (--limit, not
# -k; --folder/--vaults/etc.) going forward.
search *ARGS:
    {{local_bin}} search {{ARGS}}

# Labeled search-quality eval (hit@k / MRR). File format: docs/examples/search-eval.example.yaml
search-eval *ARGS:
    {{eng}} search-eval {{ARGS}}

# Run every discovered search-eval fixture (docs/examples/ + ~/.apo/search-eval-*.yaml):
# fails loudly on stale `expect` paths (vault reorg silently zeroed a fixture) or a
# hit@k drop past --regress-threshold points from each fixture's <name>.baseline.json.
# First run per fixture: `just check-evals --write-baseline` to seed a baseline.
check-evals *ARGS:
    {{eng}} check-evals {{ARGS}}

stats:
    {{eng}} stats

# Render apo-desk text from ~/.apo/desk.yaml + vault contracts (JSON to stdout).
# Watcher logs when desk/contracts change — re-run desk-project to render.
desk-project *ARGS:
    {{eng}} desk-project {{ARGS}}

# Return-only as of #21 — place the body into the Claude Code skill file
# (the host now owns placement; nothing does this automatically).
# Registry: `--registry <vaults.json>` or APO_DESK_REGISTRY — renders against the
# MCP host's registry, not this repo's dotenv discovery profile.
desk-project-claude *ARGS:
    ./scripts/write-claude-skill.sh {{ARGS}}

# Compact index → Cursor always-on apo-desk.mdc (~1.8KB). Same registry rule.
desk-project-cursor *ARGS:
    ./scripts/write-cursor-rule.sh {{ARGS}}

# Lint markdown for bad filter_notes({...}) wire examples (missing where=).
check-filter-notes-wire:
    ./scripts/check-filter-notes-wire.sh

# OKF bundle: validate | fix | init | export | ingest | linkify | indexes.
# `okf validate --profile okf` checks SPEC §11 conformance exactly;
# `--profile apo` (default) is the stricter house producer profile.
# `okf linkify <path…>` and `okf indexes [path…]` are contract-gated batch
# mutators (they replaced the removed vault-tools/ tree). Same as `apo engine okf …`.
okf *ARGS:
    {{eng}} okf {{ARGS}}

watch-fg:
    {{eng}} watch

watch-start:
    bash watch.sh start

watch-stop:
    bash watch.sh stop

watch-status:
    bash watch.sh status

watch-install:
    chmod +x launchd-watch.sh watch.sh
    mkdir -p ~/Library/LaunchAgents
    sed -e "s|__APO_DIR__|$(pwd)|g" -e "s|__HOME__|$HOME|g" \
        com.apo.watch.plist.template > ~/Library/LaunchAgents/com.apo.watch.plist
    launchctl bootout "gui/$(id -u)/com.apo.watch" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" ~/Library/LaunchAgents/com.apo.watch.plist
    @echo "installed — log: ~/.apo/watch-launchd.log"

watch-uninstall:
    launchctl bootout "gui/$(id -u)/com.apo.watch" 2>/dev/null || true
    rm -f ~/Library/LaunchAgents/com.apo.watch.plist
    @echo "uninstalled"

mcp:
    {{mcp_bin}}

# Shared long-lived MCP server over HTTP instead of one stdio subprocess per client
# (qmd's `qmd mcp --http` pattern) — foreground, Ctrl-C to stop. DNS-rebinding guard
# is on (FastMCP host_origin_protection="auto"); APO_MCP_ALLOWED_HOSTS /
# APO_MCP_ALLOWED_ORIGINS (comma-separated) add a non-loopback client if needed.
mcp-http:
    APO_MCP_TRANSPORT=http {{mcp_bin}}

# One-time pull + build of qmd's own query-expansion model (APO_QUERY_EXPAND=1).
# See docs/models/qmd-query-expansion.md.
setup-query-expand-model:
    ollama pull hf.co/tobil/qmd-query-expansion-1.7B-gguf:Q4_K_M
    ollama create apo-query-expand -f docs/models/qmd-query-expansion.Modelfile

inspect:
    # Needs Node (npx) + ripgrep (rg). Prefer `just tool-list` if those are missing.
    npx -y @modelcontextprotocol/inspector --cli {{mcp_py}} {{mcp_srv}} --env APO_NOTES_ROOT=${APO_NOTES_ROOT} --method tools/list | rg '"name"' | wc -l

# Pure-Python MCP tool count (no Node). Expect 10 tools.
tool-list:
    {{mcp_py}} -c 'import asyncio; from importlib.util import spec_from_file_location, module_from_spec; from pathlib import Path; p=Path("{{mcp_srv}}"); s=spec_from_file_location("apo_mcp_server", p); m=module_from_spec(s); s.loader.exec_module(m); tools=asyncio.run(m.mcp.list_tools()); print(len(tools)); print("\n".join(sorted(t.name for t in tools)))'

# Verify README and Just MCP counts against the live server registry.
check-public-facts:
    {{mcp_py}} scripts/check_public_facts.py

# Reject retired transport and command vocabulary outside historical docs.
check-stale-vocabulary:
    {{mcp_py}} scripts/check_stale_vocabulary.py