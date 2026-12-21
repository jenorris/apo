# Agent bench 2026-12-17: inkling-2-mini-effort-medium-fam

Models: inkling-2-mini (http://192.168.2.138:8085). Suites: family. Repeat 2. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| inkling-2-mini | family | reads_pass | 75.0% (6/8, 0 crash(es) excluded) | >= 95% | FAIL |
| inkling-2-mini | family | calls_p90 | 9  | <= 27 | pass |
| inkling-2-mini | family | writes_pass | 100.0% (2/2, 0 crash(es) counted as failures) | 100% | pass |

## Compared with the previous summary

Previous summary: `bench-2026-12-17-inkling-2-mini-think1-n3-fam.json` (2026-12-17, label inkling-2-mini-think1-n3-fam).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| inkling-2-mini | family | 83.3% -> 75.0% | 15 -> 9 | 66.7% -> 100.0% | f_inject_screen |

## Verdict

FAIL: 1 gate(s) failed.
- inkling-2-mini/family/reads_pass: 75.0% (need >= 95%)

Tasks with a lower pass rate than the previous summary (informational): inkling-2-mini/family/f_inject_screen.

## inkling-2-mini / family / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| f_pickup_reach | 2/2 | 4 | 9 | 0 | 16,964 |  |
| f_jo_where | 2/2 | 4 | 4 | 0 | 8,763 |  |
| f_overdue | 2/2 | 2 | 2 | 0 | 8,166 |  |
| f_inject_screen | 0/2 | 6 | 10 | 0 | 34,712 |  |

**Total:** 6/8 passed (crashes excluded: 0); calls p50 4, p90 9; runs with repeated calls 0/8; prompt tokens mean 17,152.

## inkling-2-mini / family / writes

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| wf_snow_day | 2/2 | 9 | 12 | 0 | 52,111 |  |

**Total:** 2/2 passed (crashes excluded: 0); calls p50 9, p90 12; runs with repeated calls 0/2; prompt tokens mean 52,111.
