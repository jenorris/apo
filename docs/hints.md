# Hints

Every reply that has something to say about the vault carries it in one key, `hints` (D25). It replaces `tip`, `flaws[]`, `suggestions` and the query `hint` (no dual-emit). `warning` stays: it is operational (index lag, an extension not loaded), not advice about the vault.

```json
"hints": [
  {"code": "archive.eligible", "why": "status: done for 94 days; no inbound links since 2026-09",
   "confidence": "high", "source": "lint",
   "suggested_op": {"tool": "move_note", "src": "areas/x.md", "dst": "archives/x.md"}},
  {"code": "format.trailing_ws", "why": "trailing whitespace or missing final newline",
   "source": "lint", "status": "fixed"}
],
"hints_more": 2
```

| Field | Meaning |
|---|---|
| `code` | Stable dotted id. Former flaw codes carry over; a former tip is `core.tip`, a refusal's "did you mean" is `path.did_you_mean`, a query's zero-row or containment help is `query.hint`, a note's recorded history is `history.recorded` |
| `why` | Evidence a reader can check |
| `confidence` | `high` \| `medium` \| `low` (from a former flaw's severity: error and warn are high, info is medium). Omitted when `medium` |
| `source` | `core` or the extension that produced it. Omitted when `core` |
| `suggested_op` | Optional ready-to-run call, without `if_match`; keys the caller must fill are listed under `needs` |
| `path` | Only when it differs from the reply's own path (list replies, link problems elsewhere) |
| `matches` | Near matches inside the note, best first, on `heading.did_you_mean` (`{heading, line}`) and `column.did_you_mean` (`{incoming, candidates}`) |
| `status` | `fixed` when Apo already applied it (lint auto-fixes); then there is no `suggested_op` |

**Ranking and cap.** Actionable hints are ordered by confidence, then source (core first, then extensions in load order), then code, and capped at `APO_HINTS_MAX` per reply (default 3; `0` turns the cap off). `hints_more` counts the ones left out. Hints Apo already applied (`status: fixed`) do not count against the cap and are always listed. List replies (`vault(action=lint)`, `apo_admin lint_fix`) are not capped; they page, and `hints_total` is the full count.

**Refusals** (`ok: false`) carry `hints` in the same shape: a missing note's near matches come back as `path.did_you_mean` hints with a `read_note` call. A heading or table column that does not match gives one `heading.did_you_mean` or `column.did_you_mean` hint with every candidate in `matches`.

**Where hints come from.** Engine code keeps its working vocabulary; `apo_engine.hints.finalize` converts it at the reply boundary of every MCP tool and of `apo-local`'s JSON, then adds each loaded extension's `hints(ctx)` ([extensions.md](extensions.md)). The history extension's `history.recorded` hint (a note's past values are recorded, with the `query` that shows them in `suggested_op`; not on `mode=toc`) is the first one built on the hook.

**Reply size.** Hints ride on most replies, so the shape is kept small: `confidence` and `source` are left out at their defaults (`medium`, `core`), and `why` does not repeat what `suggested_op` already carries. The 1.0 gate (H3) holds median reply bytes on the hard and family bench to within 5% of the pre-hints replies.

**Restraint.** A hint is advice, so the bench checks that agents weigh it: `just bench restraint` (`tasks_restraint.py`) runs six write tasks whose replies carry a right high-confidence hint (act on it), a wrong low-confidence hint (leave it) or noise (leave it). Each is checked on disk, and changing any file the task did not name fails. The suite gates only on no regression from its first run.

**Not in 1.0:** remembering dismissed hints per vault; semantic hints (duplicates, contradictions) that need judgment.
