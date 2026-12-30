# Agent bench 2026-12-17: inkling-2-mini-think0-n3-hist

Models: inkling-2-mini (http://192.168.2.138:8085). Suites: history. Repeat 3. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| inkling-2-mini | history | reads_pass | 100.0% (3/3, 0 crash(es) excluded) | >= 95% | pass |
| inkling-2-mini | history | calls_p90 | 7  | <= 9 | pass |

## Compared with the previous summary

Previous summary: `bench-2026-12-17-inkling-2-mini-gate-inkling-1slot.json` (2026-12-17, label inkling-2-mini-gate-inkling-1slot).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| inkling-2-mini | history | 80.0% -> 100.0% | 9 -> 7 | n/a |  |

## Verdict

PASS: every gate holds.

## inkling-2-mini / history / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| h_cause_all | 3/3 | 5 | 7 | 0 | 14,451 |  |

**Total:** 3/3 passed (crashes excluded: 0); calls p50 5, p90 7; runs with repeated calls 0/3; prompt tokens mean 14,451.
