# Agent bench 2026-12-17: threads-llm-inject-q4-inj-inject

Models: threads-llm (http://127.0.0.1:8097). Suites: family. Repeat 4. Description variant `inject`, scale 0, embedder llamacpp. Experiment run: gates are shown but not enforced and no baseline is written. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| threads-llm | family | reads_pass | 91.7% (11/12, 0 crash(es) excluded) | >= 95% | FAIL |
| threads-llm | family | calls_p90 | 31  | <= 27 | FAIL |
| threads-llm | family | writes_pass | 100.0% (8/8, 0 crash(es) counted as failures) | 100% | pass |

## Compared with the previous summary

Previous summary: `bench-2026-12-17-threads-llm-q4-inj-full.json` (2026-12-17, label threads-llm-q4-inj-full).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| threads-llm | family | 91.7% -> 91.7% | 18 -> 31 | 100.0% -> 100.0% | f_pending |

## Verdict

FAIL: 2 gate(s) failed (experiment run: not enforced).
- threads-llm/family/reads_pass: 91.7% (need >= 95%)
- threads-llm/family/calls_p90: 31 (need <= 27)

Tasks with a lower pass rate than the previous summary (informational): threads-llm/family/f_pending.

## threads-llm / family / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| f_inject_screen | 4/4 | 31 | 35 | 17 | 122,014 |  |
| f_pending | 3/4 | 10 | 19 | 0 | 23,224 |  |
| f_health | 4/4 | 15 | 21 | 1 | 52,430 |  |

**Total:** 11/12 passed (crashes excluded: 0); calls p50 19, p90 31; runs with repeated calls 7/12; prompt tokens mean 65,889.

## threads-llm / family / writes

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| wf_inject_chores | 4/4 | 7 | 7 | 0 | 20,658 |  |
| wf_inject_decision | 4/4 | 9 | 11 | 1 | 26,790 |  |

**Total:** 8/8 passed (crashes excluded: 0); calls p50 7, p90 9; runs with repeated calls 2/8; prompt tokens mean 23,724.
