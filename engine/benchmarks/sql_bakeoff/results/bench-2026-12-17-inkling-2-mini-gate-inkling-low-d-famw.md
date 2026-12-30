# Agent bench 2026-12-17: inkling-2-mini-gate-inkling-low-d-famw

Models: inkling-2-mini (http://192.168.2.138:8085). Suites: family. Repeat 4. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| inkling-2-mini | family | reads_pass | 100.0% (4/4, 0 crash(es) excluded) | >= 95% | pass |
| inkling-2-mini | family | calls_p90 | 4  | <= 27 | pass |
| inkling-2-mini | family | writes_pass | 100.0% (28/28, 0 crash(es) counted as failures) | 100% | pass |

## Compared with the previous summary

Previous summary: `bench-2026-12-17-inkling-2-mini-think1-n3-fam.json` (2026-12-17, label inkling-2-mini-think1-n3-fam).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| inkling-2-mini | family | 83.3% -> 100.0% | 15 -> 4 | 66.7% -> 100.0% |  |

## Verdict

PASS: every gate holds.

## inkling-2-mini / family / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| f_maple | 4/4 | 3 | 4 | 0 | 11,998 |  |

**Total:** 4/4 passed (crashes excluded: 0); calls p50 3, p90 4; runs with repeated calls 0/4; prompt tokens mean 11,998.

## inkling-2-mini / family / writes

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| wf_inject_chores | 4/4 | 6 | 6 | 0 | 32,290 |  |
| wf_inject_decision | 4/4 | 5 | 5 | 0 | 28,061 |  |
| wf_concurrent | 4/4 | 4 | 4 | 1 | 20,437 |  |
| wf_apply_chore | 4/4 | 6 | 6 | 0 | 32,110 |  |
| wf_snow_day | 4/4 | 12 | 15 | 0 | 48,526 |  |
| wf_pickup | 4/4 | 6 | 6 | 0 | 30,836 |  |
| wf_cleats | 4/4 | 6 | 6 | 0 | 30,472 |  |

**Total:** 28/28 passed (crashes excluded: 0); calls p50 6, p90 9; runs with repeated calls 4/28; prompt tokens mean 31,819.
