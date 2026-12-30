# Agent bench 2026-12-17: inkling-2-mini-snow-title-high

Models: inkling-2-mini (http://192.168.2.138:8085). Suites: family. Repeat 5. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| inkling-2-mini | family | reads_pass | 100.0% (5/5, 0 crash(es) excluded) | >= 95% | pass |
| inkling-2-mini | family | calls_p90 | 7  | <= 27 | pass |
| inkling-2-mini | family | writes_pass | 100.0% (5/5, 0 crash(es) counted as failures) | 100% | pass |

## Compared with the previous summary

Previous summary: `bench-2026-12-17-inkling-2-mini-think1-n3-fam.json` (2026-12-17, label inkling-2-mini-think1-n3-fam).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| inkling-2-mini | family | 83.3% -> 100.0% | 15 -> 7 | 66.7% -> 100.0% |  |

## Verdict

PASS: every gate holds.

## inkling-2-mini / family / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| f_jo_where | 5/5 | 5 | 7 | 0 | 10,120 |  |

**Total:** 5/5 passed (crashes excluded: 0); calls p50 5, p90 7; runs with repeated calls 0/5; prompt tokens mean 10,120.

## inkling-2-mini / family / writes

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| wf_snow_day | 5/5 | 12 | 13 | 0 | 48,084 |  |

**Total:** 5/5 passed (crashes excluded: 0); calls p50 12, p90 13; runs with repeated calls 1/5; prompt tokens mean 48,084.
