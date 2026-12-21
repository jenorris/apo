# Agent bench 2026-12-16: inkling-2-mini-ab-base-sample

Models: inkling-2-mini (http://192.168.2.138:8085). Suites: family. Repeat 2. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| inkling-2-mini | family | reads_pass | 83.3% (5/6, 0 crash(es) excluded) | >= 95% | FAIL |
| inkling-2-mini | family | calls_p90 | 14  | <= 27 | pass |
| inkling-2-mini | family | writes_pass | n/a (no write results) | writes ran | FAIL |

## Compared with the previous summary

No earlier bench-*.json to compare with (first run).

## Verdict

FAIL: 2 gate(s) failed.
- inkling-2-mini/family/reads_pass: 83.3% (need >= 95%)
- inkling-2-mini/family/writes_pass: n/a (need writes ran)

## inkling-2-mini / family / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| f_pending | 1/2 | 5 | 7 | 0 | 15,456 |  |
| f_maple | 2/2 | 8 | 12 | 0 | 38,776 |  |
| f_snow_cause | 2/2 | 14 | 22 | 0 | 92,021 |  |

**Total:** 5/6 passed (crashes excluded: 0); calls p50 8, p90 14; runs with repeated calls 0/6; prompt tokens mean 48,751.
