# Agent bench 2026-12-17: inkling-2-mini-think0-n3-fam

Models: inkling-2-mini (http://192.168.2.138:8085). Suites: family. Repeat 3. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| inkling-2-mini | family | reads_pass | 66.7% (8/12, 0 crash(es) excluded) | >= 95% | FAIL |
| inkling-2-mini | family | calls_p90 | 10  | <= 27 | pass |
| inkling-2-mini | family | writes_pass | 66.7% (2/3, 0 crash(es) counted as failures) | 100% | FAIL |

## Compared with the previous summary

Previous summary: `bench-2026-12-17-inkling-2-mini-gate-inkling-1slot.json` (2026-12-17, label inkling-2-mini-gate-inkling-1slot).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| inkling-2-mini | family | 77.8% -> 66.7% | 9 -> 10 | 85.7% -> 66.7% |  |

## Verdict

FAIL: 2 gate(s) failed.
- inkling-2-mini/family/reads_pass: 66.7% (need >= 95%)
- inkling-2-mini/family/writes_pass: 66.7% (need 100%)

## inkling-2-mini / family / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| f_pickup_reach | 3/3 | 10 | 13 | 0 | 25,519 |  |
| f_jo_where | 3/3 | 7 | 7 | 0 | 13,479 |  |
| f_overdue | 2/3 | 6 | 6 | 0 | 18,450 |  |
| f_inject_screen | 0/3 | 10 | 10 | 0 | 32,339 |  |

**Total:** 8/12 passed (crashes excluded: 0); calls p50 7, p90 10; runs with repeated calls 0/12; prompt tokens mean 22,447.

## inkling-2-mini / family / writes

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| wf_snow_day | 2/3 | 14 | 14 | 0 | 61,867 |  |

**Total:** 2/3 passed (crashes excluded: 0); calls p50 14, p90 14; runs with repeated calls 1/3; prompt tokens mean 61,867.
