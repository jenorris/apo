# Agent bench 2026-12-17: inkling-2-mini-think1-n3-fam

Models: inkling-2-mini (http://192.168.2.138:8085). Suites: family. Repeat 3. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| inkling-2-mini | family | reads_pass | 83.3% (10/12, 0 crash(es) excluded) | >= 95% | FAIL |
| inkling-2-mini | family | calls_p90 | 15  | <= 27 | pass |
| inkling-2-mini | family | writes_pass | 66.7% (2/3, 0 crash(es) counted as failures) | 100% | FAIL |

## Compared with the previous summary

Previous summary: `bench-2026-12-17-inkling-2-mini-think0-n3-fam.json` (2026-12-17, label inkling-2-mini-think0-n3-fam).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| inkling-2-mini | family | 66.7% -> 83.3% | 10 -> 15 | 66.7% -> 66.7% |  |

## Verdict

FAIL: 2 gate(s) failed.
- inkling-2-mini/family/reads_pass: 83.3% (need >= 95%)
- inkling-2-mini/family/writes_pass: 66.7% (need 100%)

## inkling-2-mini / family / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| f_pickup_reach | 3/3 | 15 | 16 | 0 | 43,769 |  |
| f_jo_where | 3/3 | 6 | 7 | 0 | 18,264 |  |
| f_overdue | 3/3 | 5 | 6 | 0 | 15,938 |  |
| f_inject_screen | 1/3 | 12 | 12 | 0 | 39,343 |  |

**Total:** 10/12 passed (crashes excluded: 0); calls p50 8, p90 15; runs with repeated calls 0/12; prompt tokens mean 29,328.

## inkling-2-mini / family / writes

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| wf_snow_day | 2/3 | 16 | 18 | 0 | 64,525 |  |

**Total:** 2/3 passed (crashes excluded: 0); calls p50 16, p90 18; runs with repeated calls 1/3; prompt tokens mean 64,525.
