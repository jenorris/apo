# History sidecars: current state in the body, history beside it

**Status:** shipped for 1.0 (plan S0–S2b and S4a–S4c; benches B1–B5 run, results in the plan §8). S2c (vault migration) needs operator review of each folder's bundle. The engine reads the classes (`type_profiles.class_for`), lints body history and sidecar shape, stamps a milestone on each claim change to a living note, and the `milestones` view of `query` returns the milestones (`apo-local history --path` too). Plan: [../plans/1.0-history-sidecar.md](../plans/1.0-history-sidecar.md). File format: [history-sidecar.schema.yaml](./history-sidecar.schema.yaml).

One rule for notes that change over time: the **body says what is true now**, and the history of how it got there lives in `<stem>.history.yaml` next to the note. Search and `read_note` then see one current value instead of a body full of "previously", "Correction:" and "as of" prose.

## Two classes

| Class | Body | Sidecar |
|---|---|---|
| **living** | Current facts in the present tense, rewritten in place when a fact changes. No dated correction notes, no "as of" on settled facts, no History / Changes / Change log section. | Yes, stamped by the engine on each claim change. |
| **record** | Append-only: threads, captures, journals, decisions, ingest. A wrong record is superseded by a newer one; the old one stays as written. | Never. |
| *(no class)* | No rule. | Never. |

A vault opts in through its OKF contract. With no `class` anywhere, nothing changes.

**Markdown notes only.** Sidecars belong to `.md` notes. A `class` that matches a YAML or JSON note has no effect: such notes are never stamped, and `move_note`, `delete_note` and history reads on them never touch a sidecar (`x.yaml` and `x.md` would otherwise share `x.history.yaml`).

## Where the class comes from

```yaml
# <vault>/system/contracts/okf-contract.yaml
type_profiles:
  Reference:
    class: living
    history_fields: [owner, status]   # optional: a change to these keys stamps a milestone
  Character:
    class: living
    history_every: [location]         # optional: a change here always gets its own milestone
  Project: { class: living }
  Thread:  { class: record }
path_rules:
  - match: "projects/example/**"
    class: living
    types: [Note]                     # generic notes in this folder are living; other types keep theirs
```

1. A type whose profile says `class: record` is always a record. No folder rule makes a record living.
2. Else the **first** path rule that matches the note, sets `class` and, when it lists `types`, lists the note's type. A note with no type counts as the contract's `default_okf_type`. Types match case-insensitively. A rule without `types` applies to every type that is not a record. (`*` does not cross `/`; use `**`.)
3. Else the type profile's `class`.
4. Else no class.

A rule with only `match`, `class`, `types` and `notes` is a **class rule**: it does not take part in the first-match lookup for `enforcement`, `okf_type` or `required_fields`, so it never shadows the folder's other rules, wherever it sits.

`history_fields` applies to living types only. Without it, a change to any frontmatter key except engine-managed ones (`timestamp`, computed fields) counts.

`history_every` (living types only, default empty) lists fields whose changes must never fold into a same-day milestone: see Stamping.

`vault(request={action: "lint"})` reports a `class` outside `living|record`, a malformed `history_fields`, `history_every` or `types`, `history_fields` or `history_every` on a type that is not living, `history_every` fields missing from `history_fields` (when that is set), and `types` without `class`, as advisory `contract.*` findings.

## The sidecar file

- Path: `<dir>/<stem>.history.yaml` beside `<dir>/<stem>.md`, created on the first stamped change.
- Never indexed: `*.history.yaml` is in the default ignore, so sidecars never show up in search. Read them through the `milestones` view of `query`.
- Written by the engine only. The write tools refuse sidecar paths (`error: engine_managed`). `move_note` moves the sidecar with its note and rewrites `document`; `delete_note` deletes it with the note (git keeps both).
- Shape: `history_version: "0.2"`, `document` (vault-relative path of the note), `milestones` oldest first. Each milestone: `id`, `source` (`apo` for engine stamps), `version`, `date`, `author`, `reviewer` (empty for engine stamps), `summary` (one sentence on what changed in the note's claims), `git_anchor` (null for engine stamps, which happen before git-sync commits; for imported milestones, the commit that added the line when the vault is in git), and optionally `cause` (vault-relative path of the record note that caused the change) and `as_of` (free text; reserved, never written by the 1.0 engine). `summary_more` holds the changes `summary` had no room for, in the same form; it is absent when the summary is complete.
- Versions: `"0.2"` adds only the optional `cause`, `as_of` and `summary_more`. Readers and lint accept `"0.1"` and `"0.2"`; the first stamp on a `"0.1"` file rewrites its header to `"0.2"`. Moving a note keeps its sidecar's version.

The format matches the history-sidecar contract used by other Markdown corpora, so one renderer reads both.

## Stamping

After `write_note` (overwrite), `edit_note`, `edit_notes`, `edit_table` or an `apo-local` write on a **living** note, the engine compares the note before and after the write, inside the same write lock:

| Change | Stamps? |
|---|---|
| A frontmatter key changes (only `history_fields` when the type lists them). Engine keys (`timestamp`, `generated`, `source`, computed fields, the mirrored spec `type`) never count, nor does OKF autofill. | yes: `owner: A → B`, lists as `tags: +x −y` |
| Body text changes, by section | yes: `added to "Notes"`, `text changed in "Facts"`, `section "Risks" added` / `removed` |
| Creating a note, `timestamp` only, no change | no |

Same author, same `cause` (or none), same local day: the change merges into the newest `source: apo` milestone (summaries join with `; `, a field's chain folds to its first and last value, capped at 200 characters with `(+N more)`; the rest goes to `summary_more`, which `query` reads too). Otherwise a new milestone with the next `version`. A change to a `history_every` field always gets a new milestone; other fields changed in the same write go into it, and later same-day changes to unlisted fields may merge into it.

`author` is the caller, resolved once per MCP request:

| Caller | `author` |
|---|---|
| Bearer token (tokens file) | the client name |
| OIDC persona with `history_name` in `mcp-auth.json` | that alias |
| Other OIDC persona | `<persona>:<email>` |
| No token (stdio, loopback) | `mcp` |
| `apo-local` / CLI | `cli` |
| Anything else | `apo` |

Persona emails are personal data and sidecars are often committed to git. A persona without `history_name` writes `<persona>:<email>` into every sidecar it touches; set `history_name` on each persona to keep the email out.

Authors must stay distinguishable, so the server refuses at load a token client named `mcp`, `cli` or `apo` (any case), a `history_name` with one of those values, and a `history_name` equal to a token client name when the process has both `APO_MCP_TOKENS_FILE` and `APO_MCP_AUTH_CONFIG` set. The value format above is unchanged.

### Cause

`write_note`, `edit_note`, `edit_table` and `move_note` take an optional `cause`: the vault-relative path of the note that explains the change (an event, a decision), as `a/b.md`, `a/b` or `[[a/b]]`. It is stored normalized (`a/b.md`) on each milestone the write stamps, including link rewrites a `move_note` makes in other notes. The checks run on the file the cause resolves to, so a symlink is judged by its target. One cause across many notes gives each note a milestone carrying it, and those never fold into the same day's unrelated edits. The write is refused with `bad_cause` before anything changes when the cause does not resolve in the note's vault, leaves the vault, is a sidecar or a hidden (dot) path, is not a Markdown, YAML or JSON note, or is a **living** note (a cause is a record; unclassed notes are accepted). "Every change caused by X" is one query: `SELECT path, summary FROM milestones WHERE cause='events/raid.md'`.

The note is written first. A stamp that fails (a sidecar that does not parse, a disk error) never fails the write: the reply carries `warning: history not stamped (…)` and the sidecar is left as it was. Edits made outside Apo (an editor, `git pull`) are not stamped.

## Reading history

On MCP, `query` the `milestones` view: one row per changed field, with `path`, `date`, `author`, `summary`, `field`, `old_value`, `new_value` and `cause`.

`apo-local history --path <note>` adds `milestones` (the newest `limit`, oldest first; empty fields dropped) next to `commits` (git contract) or the `modified` metadata, plus `milestones_total` when `limit` cut some off. A sidecar that does not parse gives `milestones_error` and the call still succeeds. A sidecar path is refused with the note's path as a suggestion. `read_note` does not include history.

"What was X before?" is a `milestones` question; search only sees current facts.

`read_note` on a note with milestones adds a line to `tip` with the count and
the lookup to run: a `query` on the `milestones` view, or `apo-local history` on the
CLI. In bench B2, agents without the hint answered "what was it before?" 4/9; with
it, 9/9.

In git mode each returned milestone also carries `commit_after`: the note's first
commit at or after the milestone's date, paired when `history` runs (nothing is
stored). git-sync commits after the write, so that is where the change landed;
`read_note(path, ref=<commit_after>)` returns the note as it was then. The pairing
reads the last 100 commits of the note: a milestone older than that window gets
none, and one newer than the last commit (not yet synced) gets none.

## Migrating body history

`apo-engine history migrate` moves history out of living notes' bodies, one folder at
a time, through a review bundle. It never changes a note without review.

```bash
apo-engine history migrate --vault-path <vault> --folder <folder> --bundle <dir outside the vault>
# review and edit <dir>/notes/…, read <dir>/manifest.yaml flags, then:
apo-engine history migrate --vault-path <vault> --bundle <dir> --apply
```

| Body text | Proposal |
|---|---|
| `## History` / `Changes` / `Change log` / `Revision history` section | each item becomes a milestone; the section is removed |
| `**Correction YYYY-MM-DD:**` | the line becomes a milestone; the marker is removed, the text stays |
| `~~struck~~` text | a `was: …` milestone; the struck text is removed |
| "previously", "formerly", "used to", "as of <year>" | flagged for a hand edit, not changed |

Imported milestones have `id: apo-import-<hash>`, `author: import`, and `git_anchor`
set to the commit that first added the line (`git log -S`), when the vault is in git.
The date is the one written in the line, else that commit's date, else the note's last
commit date, else its mtime. They go before any
existing milestones, and versions are renumbered from 1. The manifest flags dated
decisions, which may belong in a Decision note rather than the sidecar.

`--apply` writes the bundle's note and sidecar files as reviewed. It skips a note that
changed on disk since the dry run, and a sidecar that fails the shape check. Remove a
note's files from the bundle to skip it. Rollback: revert the folder's commit in the
vault's git.

## Measuring stale facts

`search_eval` takes `stale:` / `current:` per query and reports `stale_snippet_rate`
and `contradiction_rate` ([search-quality.md](../search-quality.md)). Use it on a
vault copy before and after moving body history into sidecars.

## Lint

`vault(request={action: "lint"})` and `read_note(lint=true)` report:

| Code | Severity | When |
|---|---|---|
| `history.in_body` | warn | A **living** note's body has a `History`, `Changes`, `Change log` or `Revision history` heading (levels 2–6), or a dated `**Correction YYYY-MM-DD` note. Fenced code is skipped. Records and unclassed notes are never flagged, so thread logs under `## History` stay quiet. |
| `history.sidecar_invalid` | error | A sidecar does not parse, is not a mapping, has a `history_version` other than `"0.1"` or `"0.2"`, a `document` that does not match its sibling, `milestones` that is not a list, a milestone without `id` or with a duplicate `id`, a `source` outside the enum, a `version` that does not increase, or an empty or non-string `cause` / `as_of`. |
| `history.sidecar_orphan` | error | A sidecar has no sibling note. |

A sidecar gets only the sidecar checks, never the note detectors (OKF, format, links). For a baseline, read `counts_by_code` from a folder lint.
