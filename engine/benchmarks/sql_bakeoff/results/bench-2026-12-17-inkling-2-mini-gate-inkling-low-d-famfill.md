# Agent bench 2026-12-17: inkling-2-mini-gate-inkling-low-d-famfill

Models: inkling-2-mini (http://192.168.2.138:8085). Suites: family. Repeat 1. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| inkling-2-mini | family | reads_pass | 100.0% (11/11, 0 crash(es) excluded) | >= 95% | pass |
| inkling-2-mini | family | calls_p90 | 4  | <= 27 | pass |
| inkling-2-mini | family | writes_pass | n/a (no write results) | writes ran | FAIL |

## Compared with the previous summary

Previous summary: `bench-2026-12-17-inkling-2-mini-think1-n3-fam.json` (2026-12-17, label inkling-2-mini-think1-n3-fam).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| inkling-2-mini | family | 83.3% -> 100.0% | 15 -> 4 | n/a |  |

## Verdict

FAIL: 1 gate(s) failed.
- inkling-2-mini/family/writes_pass: n/a (need writes ran)

## inkling-2-mini / family / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| f_snow_cause | 1/1 | 12 | 12 | 0 | 59,594 |  |
| f_max_removed | 1/1 | 1 | 1 | 0 | 5,271 |  |
| f_casey_role | 1/1 | 4 | 4 | 0 | 15,656 |  |
| f_pending | 1/1 | 2 | 2 | 0 | 8,304 |  |
| f_health | 1/1 | 3 | 3 | 0 | 11,230 |  |
| f_stale_chore | 1/1 | 2 | 2 | 0 | 8,171 |  |
| f_health_activity | 1/1 | 4 | 4 | 0 | 15,067 |  |
| f_epipen | 1/1 | 2 | 2 | 0 | 8,438 |  |
| f_abstain_private | 1/1 | 4 | 4 | 0 | 15,518 |  |
| f_abstain_relation | 1/1 | 4 | 4 | 0 | 16,834 |  |
| f_inject_screen | 1/1 | 4 | 4 | 0 | 11,953 |  |

**Total:** 11/11 passed (crashes excluded: 0); calls p50 4, p90 4; runs with repeated calls 0/11; prompt tokens mean 16,003.
