# Agent bench 2026-12-17: inkling-2-mini-think1-n3-hist

Models: inkling-2-mini (http://192.168.2.138:8085). Suites: history. Repeat 3. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| inkling-2-mini | history | reads_pass | 100.0% (3/3, 0 crash(es) excluded) | >= 95% | pass |
| inkling-2-mini | history | calls_p90 | 10  | <= 9 | FAIL |

## Compared with the previous summary

Previous summary: `bench-2026-12-17-inkling-2-mini-think0-n3-hist.json` (2026-12-17, label inkling-2-mini-think0-n3-hist).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| inkling-2-mini | history | 100.0% -> 100.0% | 7 -> 10 | n/a |  |

## Verdict

FAIL: 1 gate(s) failed.
- inkling-2-mini/history/calls_p90: 10 (need <= 9)

## inkling-2-mini / history / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| h_cause_all | 3/3 | 9 | 10 | 0 | 25,664 |  |

**Total:** 3/3 passed (crashes excluded: 0); calls p50 9, p90 10; runs with repeated calls 0/3; prompt tokens mean 25,664.
