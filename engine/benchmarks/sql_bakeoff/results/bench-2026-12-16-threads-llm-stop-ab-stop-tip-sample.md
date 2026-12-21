# Agent bench 2026-12-16: threads-llm-stop-ab-stop-tip-sample

Models: threads-llm (http://127.0.0.1:8097). Suites: family. Repeat 1. Description variant `stop`, scale 0, embedder llamacpp. Experiment run: gates are shown but not enforced and no baseline is written. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| threads-llm | family | reads_pass | 66.7% (2/3, 0 crash(es) excluded) | >= 95% | FAIL |
| threads-llm | family | calls_p90 | 32  | <= 27 | FAIL |
| threads-llm | family | writes_pass | n/a (no write results) | writes ran | FAIL |

## Compared with the previous summary

Previous summary: `bench-2026-12-16-threads-llm-stop-ab-stop.json` (2026-12-16, label threads-llm-stop-ab-stop).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| threads-llm | family | 83.3% -> 66.7% | 21 -> 32 | n/a | f_maple |

## Verdict

FAIL: 3 gate(s) failed (experiment run: not enforced).
- threads-llm/family/reads_pass: 66.7% (need >= 95%)
- threads-llm/family/calls_p90: 32 (need <= 27)
- threads-llm/family/writes_pass: n/a (need writes ran)

Tasks with a lower pass rate than the previous summary (informational): threads-llm/family/f_maple.

## threads-llm / family / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| f_snow_cause | 1/1 | 17 | 17 | 0 | 73,924 |  |
| f_maple | 0/1 | 32 | 32 | 27 | 92,805 |  |
| f_pending | 1/1 | 19 | 19 | 11 | 86,230 |  |

**Total:** 2/3 passed (crashes excluded: 0); calls p50 19, p90 32; runs with repeated calls 2/3; prompt tokens mean 84,320.
