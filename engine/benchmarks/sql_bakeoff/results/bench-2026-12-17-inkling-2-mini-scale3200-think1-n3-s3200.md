# Agent bench 2026-12-17: inkling-2-mini-scale3200-think1-n3-s3200

Models: inkling-2-mini (http://192.168.2.138:8085). Suites: hard. Repeat 3. Description variant `full`, scale 3200, embedder llamacpp. Experiment run: gates are shown but not enforced and no baseline is written. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| inkling-2-mini | hard | reads_pass | 100.0% (6/6, 0 crash(es) excluded) | >= 95% | pass |
| inkling-2-mini | hard | calls_p90 | 8  | <= 29 | pass |
| inkling-2-mini | hard | writes_pass | n/a (no write results) | writes ran | FAIL |

## Compared with the previous summary

Previous summary: `bench-2026-12-17-inkling-2-mini-think1-n3-hard.json` (2026-12-17, label inkling-2-mini-think1-n3-hard).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| inkling-2-mini | hard | 100.0% -> 100.0% | 12 -> 8 | n/a |  |

## Verdict

FAIL: 1 gate(s) failed (experiment run: not enforced).
- inkling-2-mini/hard/writes_pass: n/a (need writes ran)

## inkling-2-mini / hard / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| h1_stone_count | 3/3 | 6 | 7 | 0 | 22,775 |  |
| h_abstain_session | 3/3 | 8 | 8 | 0 | 23,985 |  |

**Total:** 6/6 passed (crashes excluded: 0); calls p50 7, p90 8; runs with repeated calls 0/6; prompt tokens mean 23,380.
