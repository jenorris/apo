# Agent bench 2026-12-17: inkling-2-mini-ab-base-spec4b

Models: inkling-2-mini (http://192.168.2.138:8085). Suites: family. Repeat 1. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| inkling-2-mini | family | reads_pass | 100.0% (3/3, 0 crash(es) excluded) | >= 95% | pass |
| inkling-2-mini | family | calls_p90 | 11  | <= 27 | pass |
| inkling-2-mini | family | writes_pass | n/a (no write results) | writes ran | FAIL |

## Compared with the previous summary

Previous summary: `bench-2026-12-17-inkling-2-mini-ab-base-spec4.json` (2026-12-17, label inkling-2-mini-ab-base-spec4).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| inkling-2-mini | family | 0.0% -> 100.0% | 0 -> 11 | n/a |  |

## Verdict

FAIL: 1 gate(s) failed.
- inkling-2-mini/family/writes_pass: n/a (need writes ran)

## inkling-2-mini / family / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| f_pending | 1/1 | 6 | 6 | 0 | 19,962 |  |
| f_maple | 1/1 | 10 | 10 | 0 | 47,271 |  |
| f_snow_cause | 1/1 | 11 | 11 | 0 | 49,465 |  |

**Total:** 3/3 passed (crashes excluded: 0); calls p50 10, p90 11; runs with repeated calls 0/3; prompt tokens mean 38,899.
