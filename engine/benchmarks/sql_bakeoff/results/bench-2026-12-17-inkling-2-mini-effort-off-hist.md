# Agent bench 2026-12-17: inkling-2-mini-effort-off-hist

Models: inkling-2-mini (http://192.168.2.138:8085). Suites: history. Repeat 2. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| inkling-2-mini | history | reads_pass | 100.0% (2/2, 0 crash(es) excluded) | >= 95% | pass |
| inkling-2-mini | history | calls_p90 | 4  | <= 9 | pass |

## Compared with the previous summary

Previous summary: `bench-2026-12-17-inkling-2-mini-think1-n3-hist.json` (2026-12-17, label inkling-2-mini-think1-n3-hist).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| inkling-2-mini | history | 100.0% -> 100.0% | 10 -> 4 | n/a |  |

## Verdict

PASS: every gate holds.

## inkling-2-mini / history / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| h_cause_all | 2/2 | 4 | 4 | 0 | 15,886 |  |

**Total:** 2/2 passed (crashes excluded: 0); calls p50 4, p90 4; runs with repeated calls 0/2; prompt tokens mean 15,886.
