# Agent bench 2026-12-17: inkling-2-mini-snow-hint-high

Models: inkling-2-mini (http://192.168.2.138:8085). Suites: family. Repeat 5. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| inkling-2-mini | family | reads_pass | 100.0% (5/5, 0 crash(es) excluded) | >= 95% | pass |
| inkling-2-mini | family | calls_p90 | 17  | <= 27 | pass |
| inkling-2-mini | family | writes_pass | 60.0% (3/5, 0 crash(es) counted as failures) | 100% | FAIL |

## Compared with the previous summary

Previous summary: `bench-2026-12-17-inkling-2-mini-think1-n3-fam.json` (2026-12-17, label inkling-2-mini-think1-n3-fam).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| inkling-2-mini | family | 83.3% -> 100.0% | 15 -> 17 | 66.7% -> 60.0% | wf_snow_day |

## Verdict

FAIL: 1 gate(s) failed.
- inkling-2-mini/family/writes_pass: 60.0% (need 100%)

Tasks with a lower pass rate than the previous summary (informational): inkling-2-mini/family/wf_snow_day.

## inkling-2-mini / family / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| f_pickup_reach | 5/5 | 14 | 17 | 0 | 30,875 |  |

**Total:** 5/5 passed (crashes excluded: 0); calls p50 14, p90 17; runs with repeated calls 0/5; prompt tokens mean 30,875.

## inkling-2-mini / family / writes

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| wf_snow_day | 3/5 | 14 | 18 | 0 | 56,620 |  |

**Total:** 3/5 passed (crashes excluded: 0); calls p50 14, p90 18; runs with repeated calls 1/5; prompt tokens mean 56,620.
