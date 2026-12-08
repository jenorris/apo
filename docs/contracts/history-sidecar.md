# History sidecars: current state in the body, history beside it

**Status:** contract only (1.0 plan S0b). The engine reads the classes (`type_profiles.class_for`); it does not stamp sidecars yet (S1). Plan: [../plans/1.0-history-sidecar.md](../plans/1.0-history-sidecar.md). File format: [history-sidecar.schema.yaml](./history-sidecar.schema.yaml).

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
