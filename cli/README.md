# apo — the vault CLI

A small, vault-scoped prose toolset over a running apo-engine, for people at a
shell and for small local models in an agent harness. One stdlib Python file;
it reaches the engine through the Go client `apo-remote` (`just client-install`).

| command | backed by | does |
|---|---|---|
| `apo search QUERY` | `search_notes` | find passages by meaning |
| `apo read PATH [--heading H] [--outline]` | `read_note` | a note, one section, or its headings |
| `apo replace PATH FIND REPLACE [-i] [--first] [--heading H]` | `patch_note` `replace_text` | exact wording swaps; counts occurrences itself (the engine has no replace-all) |
| `apo insert PATH [--heading H] [--position start\|end] --text T` | `append_note` | add text under a heading or at the end; never removes anything |
| `apo rewrite PATH HEADING --text T` | `patch_note` `replace_section` | replace one section's body; refuses empty text or a stray heading line |
| `apo vault` | | which vault apo would use here, and why |

`--text -` (or omitting `--text`) reads stdin. Deliberately absent: whole-note
overwrite, moves, deletes, frontmatter, tables, graph and admin; those are
`apo-local` (in-process note verbs) and `apo-engine` (admin, plus raw MCP via
`apo-engine call|tools`).

Every write reads the note first, passes its mtime as `expected_mtime` (a
concurrent edit fails rather than being clobbered), reads it back, and prints
the **actual** body diff (frontmatter bumps stripped), or `NO CHANGE`.

## Which vault

1. `--vault NAME`
2. `$APO_VAULT`
3. the registered vault whose root contains the current directory (deepest
   match, symlinks resolved), like git finding its repo

Otherwise `apo` refuses and lists the known vaults. It never falls back to
the engine's server-wide default vault, which belongs to whatever agent that
server was set up for. Relative paths resolve from the current directory, or
from the vault root when `--vault`/`$APO_VAULT` names a vault you are not in.

```sh
cd ~/Documents/Vaults/Grid/changelog
apo vault                      # grid  /home/…/Grid  (from current directory)
apo read 2026-11-14-ollama-replacement-eval.md --outline
apo replace notes.md "northwest bed" "Cedar bed" -i
echo "New body." | apo rewrite notes.md "Watering"
APO_VAULT=atlas apo search "quarterly planning"   # from anywhere
```

## For agents: `apo mcp`

A stdio MCP server exposing the same five operations as tools (`search`,
`read`, `replace_text`, `insert`, `rewrite_section`) with flat schemas. It is
pinned to one vault (`--vault` or `$APO_VAULT`, never guessed from cwd), with
writes confined to `--write-prefix` folders (`.` = whole vault) and reads to
`--read-prefix` (default whole vault). For omp, in a project's
`.omp/mcp.json` or `~/.omp/agent/mcp.json`:

```json
{
  "mcpServers": {
    "apo": {
      "type": "stdio",
      "command": "/home/jeremy/.local/bin/apo",
      "args": ["--vault", "grid", "mcp", "--write-prefix", "scratch/omp-trial", "--read-prefix", "scratch/omp-trial"]
    }
  }
}
```

Then `omp --only-mcp apo --tools read`. When scripting `omp -p`, pass
`< /dev/null`: it reads piped stdin as extra prompt input and hangs otherwise.

Measured 2026-12-04 with Gemma 4 26B A4B QAT (Ollama, 32K ctx) on a
rename-across-3-notes + add-a-summary task:

| tools | time | result |
|---|---|---|
| omp built-ins (read/edit/write/grep/bash) | 1m30s | renames right; deleted two headings, didn't say so |
| built-ins minus `write` | 4m31s | duplicated summary and paragraph; claimed "verified" |
| these five, run 1 | 48s | correct except one lowercase "the" at a sentence start |
| these five, run 2 | 34s | correct; report matched the diffs |

## Compatibility

`apo call` / `apo tools` (the old Go client's commands under this name) still
forward to `apo-remote`, with a deprecation notice on stderr. Use `apo-engine
call|tools`.

## Tests

```sh
just cli-test      # offline: scope, vault resolution, diffs, MCP protocol, the call shim
```
