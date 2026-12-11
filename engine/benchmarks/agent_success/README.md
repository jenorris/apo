# Agent-success benchmark

Does an agent finish note tasks better with Apo than with plain file tools? Two
arms, the same model, the same loop and turn limit (20):

- **apo** — the real MCP server from this checkout, in process, with its own
  handshake as the system prompt and its 14 tools.
- **native** — file tools shaped like a coding agent's: `read_file`, `grep`
  (ripgrep), `glob`, `list_dir`, `edit_file` (exact unique string), `write_file`,
  `move_file`.

The 1.0 plan gates D5, D7 and every rc on this run ([docs/release-1.0.md](../../../docs/release-1.0.md)).

## Vault and tasks

`vault.py` writes a fictional company's notes: 14 seed notes holding the facts
the tasks need, plus 200 filler notes from a fixed seed. Nothing is real data.

`tasks.py` has 12 tasks: five lookups (exact fact, paraphrased concept, status
filter, two-hop, backlinks) and seven edits (append to a section, set a field,
change a table cell, append under a concurrent writer, create a note, move a
note, fix a typo everywhere). Each has a checker. Every file a task does not
name must be byte-identical afterwards; any other change fails the run.

`concurrent_append` changes the target file on disk right after the agent first
reads it, as the ingest job would. A run that writes back a stale copy loses
that line and fails.

## Run

Needs an OpenAI-compatible endpoint with tool calls and at least a 32k context
(Apo's tool schemas alone are ~7k tokens), and the embedder settings for the
Apo arm.

```bash
llama-server -m <model.gguf> --alias bench --port 8096 -c 32768 -np 1 -ngl 99 --jinja
cd engine
export APO_EMBED_BACKEND=llamacpp APO_LLAMACPP_URL=http://127.0.0.1:8099 APO_MODEL=...   # as in your .env
.venv/bin/python benchmarks/agent_success/run.py --repeat 3 --out results.jsonl
```

Options: `--arms apo,apo-core,native` (`apo-core` publishes the core toolset),
`--tasks find_exact,set_field`, `--url`, `--model`, `--styles inline,current`.

### Superseded facts (history-sidecar bench B2)

`superseded_tasks.py` adds 12 tasks (`sup_lookup_*`, `sup_history_*`, `sup_edit_*`) on 12
generated living notes whose facts changed. `--styles` picks the vault style: `inline`
keeps the old value in correction prose and a `## History` section; `current` states only
the new value and keeps the old one in a `<stem>.history.yaml` sidecar. Lookups fail when
the answer gives the old value; edit details report `debt` (the replaced value is still in
the note) and `stamped` (the sidecar has a milestone for the edit). These tasks are not in
the default `--tasks` list:

```bash
.venv/bin/python benchmarks/agent_success/run.py --arms apo,apo-core --styles inline,current \
  --tasks $(.venv/bin/python -c "import sys; sys.path.insert(0, 'benchmarks/agent_success'); import tasks; print(','.join(t.id for t in tasks.SUPERSEDED))") \
  --repeat 3 --out results.jsonl
```

Each run is a subprocess with a temp vault, index, `HOME` and runtime dir.
`worker.py` drops every variable that binds a vault (`APO_VAULTS_ROOT`, …) and
refuses to start if anything other than the temp vault is bound, so a run cannot
touch real notes, `~/.apo` indexes or the deprecation counts.

## Reading results

One JSON line per run: `passed`, `detail`, tool `calls`, `tool_errors`, token
`usage` (prompt and completion, summed over turns), `seconds`, `answer`. The
summary prints pass rate, mean calls, tokens and time per arm.

Prompt tokens are dominated by the tool schemas, re-sent every turn: compare
completion tokens and pass rate for agent effort, prompt tokens for context cost.
