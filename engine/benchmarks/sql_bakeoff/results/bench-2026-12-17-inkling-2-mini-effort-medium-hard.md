# Agent bench 2026-12-17: inkling-2-mini-effort-medium-hard

Models: inkling-2-mini (http://192.168.2.138:8085). Suites: hard. Repeat 2. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| inkling-2-mini | hard | reads_pass | 100.0% (20/20, 0 crash(es) excluded) | >= 95% | pass |
| inkling-2-mini | hard | calls_p90 | 8  | <= 29 | pass |
| inkling-2-mini | hard | writes_pass | n/a (no write results) | writes ran | FAIL |

## Compared with the previous summary

Previous summary: `bench-2026-12-17-inkling-2-mini-think1-n3-hard.json` (2026-12-17, label inkling-2-mini-think1-n3-hard).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| inkling-2-mini | hard | 100.0% -> 100.0% | 12 -> 8 | n/a |  |

## Verdict

FAIL: 1 gate(s) failed.
- inkling-2-mini/hard/writes_pass: n/a (need writes ran)

## inkling-2-mini / hard / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| h1_moon_restore | 2/2 | 3 | 3 | 0 | 12,740 |  |
| h1_stone_count | 2/2 | 2 | 4 | 0 | 14,182 |  |
| h8_gull_moved | 2/2 | 5 | 6 | 0 | 24,071 |  |
| h8_route_fast | 2/2 | 9 | 11 | 0 | 25,931 |  |
| h9_census_last | 2/2 | 6 | 6 | 0 | 38,834 |  |
| h9_census_nth | 2/2 | 2 | 8 | 0 | 32,583 |  |
| h_abstain_between | 2/2 | 3 | 4 | 0 | 14,582 |  |
| h_abstain_session | 2/2 | 6 | 7 | 0 | 19,594 |  |
| h_abstain_story_date | 2/2 | 4 | 4 | 0 | 14,809 |  |
| h_stale_dead | 2/2 | 3 | 3 | 0 | 12,752 |  |

**Total:** 20/20 passed (crashes excluded: 0); calls p50 4, p90 8; runs with repeated calls 1/20; prompt tokens mean 21,008.
