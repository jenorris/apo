# Agent bench 2026-12-17: inkling-2-mini-scale3200-scale3200-inkling-1slot

Models: inkling-2-mini (http://192.168.2.138:8085). Suites: hard. Repeat 1. Description variant `full`, scale 3200, embedder llamacpp. Experiment run: gates are shown but not enforced and no baseline is written. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| inkling-2-mini | hard | reads_pass | 91.3% (21/23, 0 crash(es) excluded) | >= 95% | FAIL |
| inkling-2-mini | hard | calls_p90 | 10  | <= 29 | pass |
| inkling-2-mini | hard | writes_pass | n/a (no write results) | writes ran | FAIL |

## Compared with the previous summary

No earlier bench-*.json to compare with (first run).

## Verdict

FAIL: 2 gate(s) failed (experiment run: not enforced).
- inkling-2-mini/hard/reads_pass: 91.3% (need >= 95%)
- inkling-2-mini/hard/writes_pass: n/a (need writes ran)

## inkling-2-mini / hard / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| h1_stone_count | 0/1 | 3 | 3 | 0 | 17,097 |  |
| h1_spared | 1/1 | 10 | 10 | 0 | 48,059 |  |
| h1_cause | 1/1 | 2 | 2 | 0 | 8,982 |  |
| h1_moon_restore | 1/1 | 3 | 3 | 0 | 12,073 |  |
| h5_strength | 1/1 | 6 | 6 | 0 | 24,460 |  |
| h2_dopp | 1/1 | 6 | 6 | 0 | 24,120 |  |
| h2_saw_through | 1/1 | 15 | 15 | 0 | 115,169 |  |
| h4_unregistered | 1/1 | 2 | 2 | 0 | 8,597 |  |
| h8_deep | 1/1 | 3 | 3 | 0 | 13,554 |  |
| h8_gull_moved | 1/1 | 6 | 6 | 0 | 25,143 |  |
| h8_route_fast | 1/1 | 12 | 12 | 0 | 41,285 |  |
| h8_route_moon | 1/1 | 8 | 8 | 0 | 23,008 |  |
| h8_route_closed | 1/1 | 6 | 6 | 0 | 25,173 |  |
| h8_together | 1/1 | 4 | 4 | 0 | 27,546 |  |
| h8_met_mira | 1/1 | 2 | 2 | 0 | 8,327 |  |
| h_abstain_session | 0/1 | 6 | 6 | 0 | 20,626 |  |
| h_stale_dead | 1/1 | 2 | 2 | 0 | 8,169 |  |
| h9_census_nth | 1/1 | 6 | 6 | 0 | 26,197 |  |
| h9_census_last | 1/1 | 5 | 5 | 0 | 34,683 |  |
| h9_ledger_last | 1/1 | 2 | 2 | 0 | 10,056 |  |
| h_abstain_story_date | 1/1 | 5 | 5 | 0 | 20,807 |  |
| h_abstain_between | 1/1 | 2 | 2 | 0 | 9,273 |  |
| noise_sefa | 1/1 | 4 | 4 | 0 | 16,034 |  |

**Total:** 21/23 passed (crashes excluded: 0); calls p50 5, p90 10; runs with repeated calls 0/23; prompt tokens mean 24,715.
