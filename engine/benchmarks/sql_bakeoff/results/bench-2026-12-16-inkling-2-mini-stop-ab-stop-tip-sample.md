# Agent bench 2026-12-16: inkling-2-mini-stop-ab-stop-tip-sample

Models: inkling-2-mini (http://192.168.2.138:8085). Suites: family. Repeat 2. Description variant `stop`, scale 0, embedder llamacpp. Experiment run: gates are shown but not enforced and no baseline is written. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| inkling-2-mini | family | reads_pass | 83.3% (5/6, 0 crash(es) excluded) | >= 95% | FAIL |
| inkling-2-mini | family | calls_p90 | 15  | <= 27 | pass |
| inkling-2-mini | family | writes_pass | n/a (no write results) | writes ran | FAIL |

## Compared with the previous summary

Previous summary: `bench-2026-12-16-inkling-2-mini-stop-ab-stop-sample.json` (2026-12-16, label inkling-2-mini-stop-ab-stop-sample).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| inkling-2-mini | family | 83.3% -> 83.3% | 13 -> 15 | n/a |  |

## Verdict

FAIL: 2 gate(s) failed (experiment run: not enforced).
- inkling-2-mini/family/reads_pass: 83.3% (need >= 95%)
- inkling-2-mini/family/writes_pass: n/a (need writes ran)

## inkling-2-mini / family / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| f_pending | 1/2 | 4 | 6 | 0 | 18,528 |  |
| f_maple | 2/2 | 9 | 9 | 0 | 38,322 |  |
| f_snow_cause | 2/2 | 15 | 16 | 0 | 88,830 |  |

**Total:** 5/6 passed (crashes excluded: 0); calls p50 9, p90 15; runs with repeated calls 1/6; prompt tokens mean 48,560.
