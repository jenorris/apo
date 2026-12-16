# OKF types: discover, decide, register

A vault's types live in its OKF contract (`system/contracts/okf-contract.yaml`):
`type_profiles` (per-type behaviour) and `path_rules` (which folder gets which
type, and how strictly). Contract files are host-controlled: no note tool can
write them (`protected_control_plane`). Agents change the **type registry** through
one confirmed capability; everything else in the contract stays with the operator.

## The loop

1. **See what exists.** `apo_admin invoke okf_types op=list` (no confirm), or
   `vault(action=contracts, vault=…, full=true)` for the whole contract and its warnings.
2. **Find types forming.** `vault(action=types)` reports untyped groups
   (`type.candidate`), spelling drift (`type.spelling`, `type.case`) and notes whose
   type disagrees with their folder rule (`type.off_rule`). `full=true` adds a
   draft contract with placeholder names (`Proposed1`…): a person or agent names them.
3. **Simulate.** `vault(action=okf_dry_run, contract=<yaml>)` shows notes that
   would be retyped, notes that would gain a violation, and dead (shadowed) rules.
4. **Register.** `apo_admin invoke okf_types` with `dry_run=true` returns the
   contract diff and the dry-run report; the same call with `confirm=true` applies it.

## What `okf_types` can do

| op | Changes | Notes |
|---|---|---|
| `list` | nothing | registered types, profiles, folder rules |
| `add_type` | `type_profiles.<T>`: `class` (living/record), `history_fields` (living only), `field_types` (number/text/list), `dated_lists` | `computed` templates are host-only |
| `rename_type` | the profile key, every rule `okf_type` / `types` entry, `legacy_type_map` values, `default_okf_type`, and the type field (`okf_type`, spec `type`) of every note that carries it | one transaction: all files or none |
| `add_rule` | a **soft** folder rule for a registered type (`match`, `required_fields`, `notes`) | hard and exempt rules are host-only |

Every change is validated (`check_contract`, only errors the edit introduces
block it) and simulated (`okf_dry_run`) before it is written. The contract is
edited with the comment-preserving round trip, so the operator's comments and
layout stay. The host's confirm prompt is the approval; `apo_admin` is denied to
vault-scoped tokens.

Host-only, by design: enforcement levels other than soft, `computed`, link
fields, `core_required`, the git and other contracts, merging two types, and
creating the contract (`apo-engine okf init`).

## Signals on write

Once the contract names any type, a write whose `okf_type` is not registered
gets `type.unregistered` (listing the registered types and the route above);
a case-only variant (`character` for `Character`) gets `type.spelling` with a
`set_field` fix. Neither refuses the write.
