# CLI entry points

`just setup` runs `uv sync --locked --extra mcp --extra dev --extra otlp`,
reinstalls the [apo-optima](https://github.com/jenorris/apo-optima) watch-hook
plugin (editable, from `APO_OPTIMA_DIR`, default `../optima`) when that checkout
exists, links `apo-engine`, `apo-local` and `apo-mcp` from `engine/.venv/bin`
and the vault CLI `cli/apo.py` as `apo` into `~/.local/bin`, and builds the Go
client `apo-remote` when `go` is on PATH. Ensure `~/.local/bin` is on `PATH`.
`apo-engine call|tools` need `apo-remote`; the vault CLI uses it when present
and otherwise talks to the server over HTTP itself (`APO_MCP_URL`).

## Which command does what

- **`apo`**: the vault CLI ([cli/](../cli/README.md)). Prose operations (search, read,
  insert, replace, rewrite, add, lines, field, ls) against the vault containing the current directory (or
  `--vault` / `$APO_VAULT`; it never falls back to the server's default vault). Every
  write returns the actual diff. `apo mcp` serves the same ops to agent harnesses.
- **`apo-engine`**: admin and index ops, plus raw MCP access to the running server
  (`apo-engine tools`, `apo-engine call <tool> --args '<json>'`, via the Go client
  `apo-remote` from `just client-install`).
- **`apo-local`**: the full note-verb set in-process, JSON out, no server needed.

```bash
cd ~/vault/areas && apo search "quarterly planning"   # vault from cwd
apo-engine stats                                       # == just stats
apo-engine call search_notes --args '{"query":"quarterly planning","vault":"atlas"}'
apo-local search "quarterly planning"                  # in-process, JSON (== just search)
```

`apo-local`'s exit codes (for scripting): `0` ok, `2` not found, `1` any other error — the JSON payload's `error`/`message` fields have the specifics either way.
