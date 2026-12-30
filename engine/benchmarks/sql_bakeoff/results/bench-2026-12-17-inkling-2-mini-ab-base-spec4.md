# Agent bench 2026-12-17: inkling-2-mini-ab-base-spec4

Models: inkling-2-mini (http://192.168.2.138:8085/v1). Suites: family. Repeat 1. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| inkling-2-mini | family | reads_pass | 0.0% (0/0, 3 crash(es) excluded) | >= 95% | FAIL |
| inkling-2-mini | family | calls_p90 | 0  | <= 27 | pass |
| inkling-2-mini | family | writes_pass | n/a (no write results) | writes ran | FAIL |

## Compared with the previous summary

Previous summary: `bench-2026-12-16-inkling-2-mini-stop-ab-stop-tip-sample.json` (2026-12-16, label inkling-2-mini-stop-ab-stop-tip-sample).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| inkling-2-mini | family | 83.3% -> 0.0% | 15 -> 0 | n/a | f_maple, f_snow_cause, f_pending |

## Verdict

FAIL: 2 gate(s) failed.
- inkling-2-mini/family/reads_pass: 0.0% (need >= 95%)
- inkling-2-mini/family/writes_pass: n/a (need writes ran)

Tasks with a lower pass rate than the previous summary (informational): inkling-2-mini/family/f_maple, inkling-2-mini/family/f_snow_cause, inkling-2-mini/family/f_pending.

## inkling-2-mini / family / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| f_maple | 0/0 | 0 | 0 | 0 | 0 | 1 |
| f_snow_cause | 0/0 | 0 | 0 | 0 | 0 | 1 |
| f_pending | 0/0 | 0 | 0 | 0 | 0 | 1 |

**Total:** 0/0 passed (crashes excluded: 3); calls p50 0, p90 0; runs with repeated calls 0/0; prompt tokens mean 0.
