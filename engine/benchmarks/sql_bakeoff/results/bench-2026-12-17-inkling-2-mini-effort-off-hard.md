# Agent bench 2026-12-17: inkling-2-mini-effort-off-hard

Models: inkling-2-mini (http://192.168.2.138:8085). Suites: hard. Repeat 2. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| inkling-2-mini | hard | reads_pass | 95.0% (19/20, 0 crash(es) excluded) | >= 95% | pass |
| inkling-2-mini | hard | calls_p90 | 7  | <= 29 | pass |
| inkling-2-mini | hard | writes_pass | n/a (no write results) | writes ran | FAIL |

## Compared with the previous summary

Previous summary: `bench-2026-12-17-inkling-2-mini-think1-n3-hard.json` (2026-12-17, label inkling-2-mini-think1-n3-hard).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| inkling-2-mini | hard | 100.0% -> 95.0% | 12 -> 7 | n/a |  |

## Verdict

FAIL: 1 gate(s) failed.
- inkling-2-mini/hard/writes_pass: n/a (need writes ran)

## inkling-2-mini / hard / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| h1_moon_restore | 2/2 | 3 | 3 | 0 | 11,930 |  |
| h1_stone_count | 1/2 | 3 | 7 | 0 | 26,230 |  |
| h8_gull_moved | 2/2 | 7 | 8 | 0 | 34,200 |  |
| h8_route_fast | 2/2 | 3 | 5 | 0 | 17,866 |  |
| h9_census_last | 2/2 | 6 | 10 | 0 | 51,737 |  |
| h9_census_nth | 2/2 | 5 | 6 | 0 | 38,054 |  |
| h_abstain_between | 2/2 | 3 | 3 | 0 | 12,168 |  |
| h_abstain_session | 2/2 | 4 | 6 | 0 | 16,958 |  |
| h_abstain_story_date | 2/2 | 5 | 6 | 0 | 21,808 |  |
| h_stale_dead | 2/2 | 2 | 2 | 0 | 8,176 |  |

**Total:** 19/20 passed (crashes excluded: 0); calls p50 5, p90 7; runs with repeated calls 0/20; prompt tokens mean 23,913.
