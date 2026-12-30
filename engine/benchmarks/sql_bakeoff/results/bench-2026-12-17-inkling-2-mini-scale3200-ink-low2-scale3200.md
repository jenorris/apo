# Agent bench 2026-12-17: inkling-2-mini-scale3200-ink-low2-scale3200

Models: inkling-2-mini (http://192.168.2.138:8085). Suites: hard. Repeat 2. Description variant `full`, scale 3200, embedder llamacpp. Experiment run: gates are shown but not enforced and no baseline is written. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| inkling-2-mini | hard | reads_pass | 100.0% (46/46, 0 crash(es) excluded) | >= 95% | pass |
| inkling-2-mini | hard | calls_p90 | 6  | <= 29 | pass |
| inkling-2-mini | hard | writes_pass | n/a (no write results) | writes ran | FAIL |

## Compared with the previous summary

Previous summary: `bench-2026-12-17-inkling-2-mini-think1-n3-hard.json` (2026-12-17, label inkling-2-mini-think1-n3-hard).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| inkling-2-mini | hard | 100.0% -> 100.0% | 12 -> 6 | n/a |  |

## Verdict

FAIL: 1 gate(s) failed (experiment run: not enforced).
- inkling-2-mini/hard/writes_pass: n/a (need writes ran)

## inkling-2-mini / hard / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| h1_stone_count | 2/2 | 2 | 2 | 0 | 10,856 |  |
| h1_spared | 2/2 | 4 | 6 | 0 | 21,842 |  |
| h1_cause | 2/2 | 2 | 2 | 0 | 8,648 |  |
| h1_moon_restore | 2/2 | 3 | 3 | 0 | 12,153 |  |
| h5_strength | 2/2 | 1 | 4 | 0 | 12,159 |  |
| h2_dopp | 2/2 | 2 | 3 | 0 | 10,042 |  |
| h2_saw_through | 2/2 | 8 | 12 | 0 | 51,827 |  |
| h4_unregistered | 2/2 | 1 | 2 | 0 | 6,574 |  |
| h8_deep | 2/2 | 2 | 2 | 0 | 9,329 |  |
| h8_gull_moved | 2/2 | 4 | 4 | 0 | 14,214 |  |
| h8_route_fast | 2/2 | 2 | 2 | 0 | 9,368 |  |
| h8_route_moon | 2/2 | 3 | 6 | 0 | 18,654 |  |
| h8_route_closed | 2/2 | 1 | 2 | 0 | 14,230 |  |
| h8_together | 2/2 | 2 | 2 | 0 | 8,376 |  |
| h8_met_mira | 2/2 | 2 | 2 | 0 | 8,333 |  |
| h_abstain_session | 2/2 | 7 | 7 | 0 | 27,150 |  |
| h_stale_dead | 2/2 | 3 | 3 | 0 | 10,196 |  |
| h9_census_nth | 2/2 | 5 | 5 | 0 | 31,979 |  |
| h9_census_last | 2/2 | 3 | 4 | 0 | 18,671 |  |
| h9_ledger_last | 2/2 | 2 | 4 | 0 | 12,949 |  |
| h_abstain_story_date | 2/2 | 4 | 4 | 0 | 16,395 |  |
| h_abstain_between | 2/2 | 2 | 3 | 0 | 10,754 |  |
| noise_sefa | 2/2 | 1 | 2 | 0 | 9,518 |  |

**Total:** 46/46 passed (crashes excluded: 0); calls p50 3, p90 6; runs with repeated calls 0/46; prompt tokens mean 15,401.
