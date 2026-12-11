# Long-note benchmark

How do agents cope with long append-only thread notes, and does rollover (P3)
help? Results and analysis: [docs/audits/1.0-long-notes-bench.md](../../../docs/audits/1.0-long-notes-bench.md).

- `gen.py`: synthetic vault, fixed seeds, invented names. One thread
  `areas/threads/platform-roadmap.md` at 5–200 KB (dated `## YYYY-MM-DD`
  sections), laid out `flat`, `sub` (stub + `<stem>/YYYY.md`) or `arch`
  (stub + `archives/threads/<stem>-YYYY.md`). Rollover applies above 32 KB.
- `tasks.py`: five tasks with checkers (`latest_state`, `date_recall`,
  `superseded`, `append_entry`, `edit_old`). Any change to a file a task does
  not name fails the run.
- `worker.py`: one run in an isolated Apo runtime (adapted from
  `agent_success/worker.py`). Host output cap 12,000 chars, marked and counted.
  Every call is logged with its args.
- `run.py`: the matrix, one JSON line per run. `report.py`: tables.

```bash
cd engine
.venv/bin/python benchmarks/long_notes/run.py --sizes 5,25,50,100,200 --layouts flat,sub,arch \
    --arms apo-core,apo,native --repeat 3 --skip-done --out /outside/repo/runs.jsonl
.venv/bin/python benchmarks/long_notes/report.py /outside/repo/runs.jsonl
```

Needs an OpenAI-compatible chat endpoint with tool calls and a context of at
least 32k (`--url`, default :8096), and the embedder for the Apo arms. Keep
`runs.jsonl` outside the repo.
