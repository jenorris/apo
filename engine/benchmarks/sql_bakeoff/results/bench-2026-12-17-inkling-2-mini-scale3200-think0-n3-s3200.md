# Agent bench 2026-12-17: inkling-2-mini-scale3200-think0-n3-s3200

Models: inkling-2-mini (http://192.168.2.138:8085). Suites: hard. Repeat 3. Description variant `full`, scale 3200, embedder llamacpp. Experiment run: gates are shown but not enforced and no baseline is written. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| inkling-2-mini | hard | reads_pass | 83.3% (5/6, 0 crash(es) excluded) | >= 95% | FAIL |
| inkling-2-mini | hard | calls_p90 | 5  | <= 29 | pass |
| inkling-2-mini | hard | writes_pass | n/a (no write results) | writes ran | FAIL |

## Compared with the previous summary

Previous summary: `bench-2026-12-17-inkling-2-mini-think0-n3-hard.json` (2026-12-17, label inkling-2-mini-think0-n3-hard).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| inkling-2-mini | hard | 100.0% -> 83.3% | 3 -> 5 | n/a |  |

## Verdict

FAIL: 2 gate(s) failed (experiment run: not enforced).
- inkling-2-mini/hard/reads_pass: 83.3% (need >= 95%)
- inkling-2-mini/hard/writes_pass: n/a (need writes ran)

## inkling-2-mini / hard / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| h1_stone_count | 2/3 | 3 | 3 | 0 | 16,236 |  |
| h_abstain_session | 3/3 | 5 | 6 | 0 | 18,617 |  |

**Total:** 5/6 passed (crashes excluded: 0); calls p50 3, p90 5; runs with repeated calls 0/6; prompt tokens mean 17,426.
