# Agent bench 2026-12-17: inkling-2-mini-effort-high-hist

Models: inkling-2-mini (http://192.168.2.138:8085). Suites: history. Repeat 2. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| inkling-2-mini | history | reads_pass | 50.0% (1/2, 0 crash(es) excluded) | >= 95% | FAIL |
| inkling-2-mini | history | calls_p90 | 10  | <= 9 | FAIL |

## Compared with the previous summary

Previous summary: `bench-2026-12-17-inkling-2-mini-think1-n3-hist.json` (2026-12-17, label inkling-2-mini-think1-n3-hist).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| inkling-2-mini | history | 100.0% -> 50.0% | 10 -> 10 | n/a | h_cause_all |

## Verdict

FAIL: 2 gate(s) failed.
- inkling-2-mini/history/reads_pass: 50.0% (need >= 95%)
- inkling-2-mini/history/calls_p90: 10 (need <= 9)

Tasks with a lower pass rate than the previous summary (informational): inkling-2-mini/history/h_cause_all.

## inkling-2-mini / history / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| h_cause_all | 1/2 | 10 | 10 | 0 | 29,392 |  |

**Total:** 1/2 passed (crashes excluded: 0); calls p50 10, p90 10; runs with repeated calls 0/2; prompt tokens mean 29,392.
