# apo — the vault CLI

A small, vault-scoped prose toolset over a running apo-engine, for people at a
shell and for small local models in an agent harness. One stdlib Python file;
it reaches the engine over HTTP (`$APO_MCP_URL`, a vault's `.apo/engine.json`, else
`http://127.0.0.1:8878/mcp`).

| command | backed by | does |
|---|---|---|
| `apo search QUERY` | `search_notes` | find passages by meaning |
| `apo read PATH [--heading H] [--outline]` | `read_note` | a note, one section, or its headings |
| `apo replace PATH FIND REPLACE [-i] [--first] [--heading H]` | `edit_note` `edits` | exact wording swaps; counts occurrences itself |
| `apo insert PATH [--heading H] [--position start\|end] --text T` | `edit_note` `append` | add text under a heading or at the end; never removes anything |
| `apo rewrite PATH HEADING --text T` | `write_note` | replace one section's body; refuses empty text or a stray heading line |
| `apo read PATH -n [--heading H]` | `read_note` | fields, numbered body lines (for `lines`), and each dated list's direction |
| `apo lines PATH START [END] --text T` / `--delete` | `write_note` | replace or delete body lines by number (frontmatter kept byte-identical) |
| `apo insert PATH --after LINE --text T` | `edit_note` `edits` (`after`) | add text after the one line matching LINE, no heading needed (after a list item it becomes the next item, renumbered) |
| `apo add PATH HEADING --text ITEM [--position auto\|first\|last]` | `edit_note` `append` | add an item to the list or table under HEADING; dated lists keep their order (see below) |
| `apo field PATH [NAME [VALUE]] [--add] [--remove]` | `edit_note` `frontmatter_patch` | show fields; set one (VALUE parsed as JSON when it can be); `--add` appends to a list |
| `apo ls FOLDER [QUERY] [-f FIELD ...]` | `query` | list a folder's notes (recursively), grouped by folder, with chosen fields |
| `apo vault` | | which vault apo would use here, and why |

`--text -` (or omitting `--text`) reads stdin. Deliberately absent: whole-note
overwrite, moves, deletes, frontmatter, tables, graph and admin; those are
`apo-local` (in-process note verbs) and `apo-engine` (admin, plus raw MCP via
`apo-engine call|tools`).

Every write reads the note first, passes its `etag` as `if_match` (a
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
apo vault                      # grid  /home/…/Grid  (from current directory)  engine …
apo read 2026-11-14-ollama-replacement-eval.md --outline
apo replace notes.md "northwest bed" "Cedar bed" -i
echo "New body." | apo rewrite notes.md "Watering"
APO_VAULT=atlas apo search "quarterly planning"   # from anywhere
```

## Which engine

`apo` talks to one apo-engine, picked once per run:

1. `$APO_MCP_URL`
2. the `mcp_url` in `.apo/engine.json` at or above the current directory
   (nearest first; your home directory's `~/.apo` is engine state and is skipped)
3. `http://127.0.0.1:8878/mcp`

A vault served by a second engine, say a develop-branch engine on its own
port with its own registry, says so in that host-local file at its root, so
`apo` works there with no environment set:

```sh
echo '{"mcp_url": "http://127.0.0.1:8890/mcp"}' > ~/ComfyUI/models/.apo/engine.json
cd ~/ComfyUI/models && apo vault
# comfyui  /home/…/models  (from current directory)  engine http://127.0.0.1:8890/mcp (from …/.apo/engine.json)
```

`engine.json` comes with the folder, so it cannot send your token elsewhere:
`$APO_MCP_TOKEN` goes to an address from this file only when that address is this
machine (`localhost`, `127.0.0.1`, `::1`). For an engine on another machine, set
`APO_MCP_URL` yourself.

A choice on this machine is exported as `$APO_MCP_URL`, so a forwarded
`apo-engine call` talks to the same engine. `apo mcp` does not look for the file: set `$APO_MCP_URL` for it.

## For agents: `apo mcp`

A stdio MCP server exposing the same operations as tools (`search`, `read`,
`add_item`, `insert`, `edit_lines`, `replace_text`, `rewrite_section`, `set_field`,
`list_notes`) with
flat schemas. `read` always numbers lines here, and a line edit is refused
until the model has read the note's current state, so it never edits by stale
line numbers. `--lock-field NAME` (repeatable) keeps fields another tool
maintains out of `set_field`, along with what is inside it, any change to an
object that holds it, and list edits that would change what the lock points at.
Name the field as `apo read` shows it. It is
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

`apo call` / `apo tools` still forward to `apo-engine call|tools`, with a
deprecation notice on stderr. Use `apo-engine call|tools`.

## Tests

```sh
just cli-test      # offline: scope, vault resolution, diffs, MCP protocol, the call shim
```

## Finding types: `apo types`

`apo types` reads the whole vault and reports, without changing anything:

- types forming: untyped notes collected in one folder, or notes sharing a shape
  (frontmatter keys, `##` headings, dated filenames) with no type or mixed types;
- drift: a type spelled two ways, a legacy `type` disagreeing with `okf_type`, a
  note whose type doesn't match its folder's rule (with a suggested retype or
  move, and the links a move would break), one concept under several date keys;
- inferred profiles: required fields, a `dated_lists` direction, computed fields
  such as `lora = {_path|strip:loras/}`;
- frontmatter that isn't valid YAML (fixed on the next write when quoting a value
  is enough).

Names and folder layout are left to you: proposed types are called `Proposed1`,
and spelling variants are counted without picking one. `apo types --contract`
prints a draft contract with the proposed rules and profiles (already checked
with `okf_dry_run`); `apo types --json` prints the full report.

## Dated lists

`add_item` (and `apo add`) decide where an item goes, so a model never has to:

- An item's date is the first date anywhere in it: `2026-12-04` (optionally with
  a time), `Dec 4, 2026` or `4 December 2026`.
- A list's direction is the majority of its neighbouring dated pairs. Items
  outside the longest run already in that order are reported as out of order;
  `read` reports every dated list's direction and its out-of-order lines.
- When a list has too few dates to tell, the default comes from the note's OKF
  type profile, then the vault's OKF contract, then oldest first:

  ```yaml
  # system/contracts/okf-contract.schema.yaml
  dated_lists: oldest_first          # vault default: oldest_first | newest_first
  type_profiles:
    Changelog:
      dated_lists: newest_first
  ```

- A same-day item goes on the newest side. A month-name date added to a list
  whose dates are all ISO is rewritten as ISO.
- In MCP mode, `insert` refuses list items and dated lines where a list
  exists, and names the section to give `add_item`.

Every MCP tool name also works as a CLI command (`apo add_item`, `apo set_field`, ...).

## Computed fields and field types

A type profile in the vault's OKF contract can declare fields built from
others, and field types. `set_field` refuses to set a computed field, and
recomputes it, and the section that mirrors it, whenever an input changes:

```yaml
type_profiles:
  lora:
    computed:
      activation:
        template: "<lora:{lora}:{weight|float}>[ <trigger:{trigger}>]"   # [...] only if its fields are set
        section: Activate                                                # keep this section equal to it
    field_types:
      weight: number     # "0.8" is stored as 0.8; non-numbers are refused
      trigger: text      # a list is joined with ", "
```
