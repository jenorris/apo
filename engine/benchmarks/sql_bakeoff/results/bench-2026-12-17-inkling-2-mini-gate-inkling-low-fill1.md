# Agent bench 2026-12-17: inkling-2-mini-gate-inkling-low-fill1

Models: inkling-2-mini (http://192.168.2.138:8085). Suites: hard. Repeat 1. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| inkling-2-mini | hard | reads_pass | 100.0% (14/14, 0 crash(es) excluded) | >= 95% | pass |
| inkling-2-mini | hard | calls_p90 | 6  | <= 29 | pass |
| inkling-2-mini | hard | writes_pass | n/a (no write results) | writes ran | FAIL |

## Compared with the previous summary

Previous summary: `bench-2026-12-17-inkling-2-mini-think1-n3-hard.json` (2026-12-17, label inkling-2-mini-think1-n3-hard).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| inkling-2-mini | hard | 100.0% -> 100.0% | 12 -> 6 | n/a |  |

## Verdict

FAIL: 1 gate(s) failed.
- inkling-2-mini/hard/writes_pass: n/a (need writes ran)

## inkling-2-mini / hard / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| h8_gull_moved | 1/1 | 5 | 5 | 0 | 23,820 |  |
| h8_met_mira | 1/1 | 2 | 2 | 0 | 8,307 |  |
| h8_route_closed | 1/1 | 2 | 2 | 0 | 19,504 |  |
| h8_route_fast | 1/1 | 2 | 2 | 0 | 9,685 |  |
| h8_route_moon | 1/1 | 4 | 4 | 0 | 18,824 |  |
| h8_together | 1/1 | 2 | 2 | 0 | 8,348 |  |
| h9_census_last | 1/1 | 4 | 4 | 0 | 24,572 |  |
| h9_census_nth | 1/1 | 6 | 6 | 0 | 44,440 |  |
| h9_ledger_last | 1/1 | 2 | 2 | 0 | 9,219 |  |
| h_abstain_between | 1/1 | 2 | 2 | 0 | 9,256 |  |
| h_abstain_session | 1/1 | 6 | 6 | 0 | 28,065 |  |
| h_abstain_story_date | 1/1 | 4 | 4 | 0 | 15,905 |  |
| h_stale_dead | 1/1 | 3 | 3 | 0 | 11,732 |  |
| noise_sefa | 1/1 | 1 | 1 | 0 | 5,189 |  |

**Total:** 14/14 passed (crashes excluded: 0); calls p50 2, p90 6; runs with repeated calls 0/14; prompt tokens mean 16,919.
