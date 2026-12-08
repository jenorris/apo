# History sidecars: current state in the body, history beside it

**Status:** contract and lint (1.0 plan S0b, S0c). The engine reads the classes (`type_profiles.class_for`) and lints body history and sidecar shape; it does not stamp sidecars yet (S1). Plan: [../plans/1.0-history-sidecar.md](../plans/1.0-history-sidecar.md). File format: [history-sidecar.schema.yaml](./history-sidecar.schema.yaml).

One rule for notes that change over time: the **body says what is true now**, and the history of how it got there lives in `<stem>.history.yaml` next to the note. Search and `read_note` then see one current value instead of a body full of "previously", "Correction:" and "as of" prose.

## Two classes

| Class | Body | Sidecar |
|---|---|---|
| **living** | Current facts in the present tense, rewritten in place when a fact changes. No dated correction notes, no "as of" on settled facts, no History / Changes / Change log section. | Yes, stamped by the engine on each claim change (S1). |
| **record** | Append-only: threads, captures, journals, decisions, ingest. A wrong record is superseded by a newer one; the old one stays as written. | Never. |
| *(no class)* | No rule. | Never. |

A vault opts in through its OKF contract. With no `class` anywhere, nothing changes.

## Where the class comes from

```yaml
# <vault>/system/contracts/okf-contract.yaml
type_profiles:
  Reference:
    class: living
    history_fields: [owner, status]   # optional: a change to these keys stamps a milestone
  Project: { class: living }
  Thread:  { class: record }
path_rules:
  - match: "projects/example/**"
    class: living                     # generic notes in this folder are living
```

1. The **first** path rule whose `match` fits the note decides, when it sets `class`. (Same first-match rule as `okf_type` and `required_fields`; `*` does not cross `/`, use `**`.)
2. Else the note's type profile `class` (`okf_type`, or the legacy type field).
3. Else no class.

`history_fields` applies to living types only. Without it, a change to any frontmatter key except engine-managed ones (`timestamp`, computed fields) counts once the stamper exists.

`vault(request={action: "lint"})` reports a `class` outside `living|record`, a malformed `history_fields`, and `history_fields` on a type that is not living, as advisory `contract.*` findings.

## The sidecar file

- Path: `<dir>/<stem>.history.yaml` beside `<dir>/<stem>.md`, created on the first stamped change.
- Never indexed: `*.history.yaml` is in the default ignore, so sidecars never show up in search. `history(path)` will return the milestones (S1).
- Written by the engine only. Agents do not write sidecars; `move_note` and `delete_note` will carry them (S1).
- Shape: `history_version: "0.1"`, `document` (vault-relative path of the note), `milestones` oldest first. Each milestone: `id`, `source` (`apo` for engine stamps), `version`, `date`, `author`, `reviewer` (empty for engine stamps), `summary` (one sentence on what changed in the note's claims), `git_anchor` (null for `source: apo`).

The format matches the history-sidecar contract used by other Markdown corpora, so one renderer reads both.

## Lint

`vault(request={action: "lint"})` and `read_note(lint=true)` report:

| Code | Severity | When |
|---|---|---|
| `history.in_body` | warn | A **living** note's body has a `History`, `Changes`, `Change log` or `Revision history` heading (levels 2–6), or a dated `**Correction YYYY-MM-DD` note. Fenced code is skipped. Records and unclassed notes are never flagged, so thread logs under `## History` stay quiet. |
| `history.sidecar_invalid` | error | A sidecar does not parse, is not a mapping, has the wrong `history_version`, a `document` that does not match its sibling, `milestones` that is not a list, a milestone without `id` or with a duplicate `id`, a `source` outside the enum, or a `version` that does not increase. |
| `history.sidecar_orphan` | error | A sidecar has no sibling note. |

A sidecar gets only the sidecar checks, never the note detectors (OKF, format, links). For a baseline, read `counts_by_code` from a folder lint.
