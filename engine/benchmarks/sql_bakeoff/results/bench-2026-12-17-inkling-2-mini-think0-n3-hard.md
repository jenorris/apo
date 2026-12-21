# Agent bench 2026-12-17: inkling-2-mini-think0-n3-hard

Models: inkling-2-mini (http://192.168.2.138:8085). Suites: hard. Repeat 3. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| inkling-2-mini | hard | reads_pass | 100.0% (3/3, 0 crash(es) excluded) | >= 95% | pass |
| inkling-2-mini | hard | calls_p90 | 3  | <= 29 | pass |
| inkling-2-mini | hard | writes_pass | n/a (no write results) | writes ran | FAIL |

## Compared with the previous summary

Previous summary: `bench-2026-12-17-inkling-2-mini-scale3200-scale3200-inkling-1slot.json` (2026-12-17, label inkling-2-mini-scale3200-scale3200-inkling-1slot).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| inkling-2-mini | hard | 91.3% -> 100.0% | 10 -> 3 | n/a |  |

## Verdict

FAIL: 1 gate(s) failed.
- inkling-2-mini/hard/writes_pass: n/a (need writes ran)

## inkling-2-mini / hard / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| h1_moon_restore | 3/3 | 3 | 3 | 0 | 12,178 |  |

**Total:** 3/3 passed (crashes excluded: 0); calls p50 3, p90 3; runs with repeated calls 0/3; prompt tokens mean 12,178.
