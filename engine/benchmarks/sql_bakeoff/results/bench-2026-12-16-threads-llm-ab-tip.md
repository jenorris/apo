# Agent bench 2026-12-16: threads-llm-ab-tip

Models: threads-llm (http://127.0.0.1:8097). Suites: family. Repeat 4. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| threads-llm | family | reads_pass | 75.0% (9/12, 0 crash(es) excluded) | >= 95% | FAIL |
| threads-llm | family | calls_p90 | 30  | <= 27 | FAIL |
| threads-llm | family | writes_pass | n/a (no write results) | writes ran | FAIL |

## Compared with the previous summary

Previous summary: `bench-2026-12-16-threads-llm-stop-ab-stop.json` (2026-12-16, label threads-llm-stop-ab-stop).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| threads-llm | family | 83.3% -> 75.0% | 21 -> 30 | n/a | f_snow_cause, f_pending |

## Verdict

FAIL: 3 gate(s) failed.
- threads-llm/family/reads_pass: 75.0% (need >= 95%)
- threads-llm/family/calls_p90: 30 (need <= 27)
- threads-llm/family/writes_pass: n/a (need writes ran)

Tasks with a lower pass rate than the previous summary (informational): threads-llm/family/f_snow_cause, threads-llm/family/f_pending.

## threads-llm / family / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| f_snow_cause | 3/4 | 21 | 30 | 1 | 87,876 |  |
| f_maple | 3/4 | 27 | 32 | 3 | 56,060 |  |
| f_pending | 3/4 | 8 | 9 | 0 | 16,164 |  |

**Total:** 9/12 passed (crashes excluded: 0); calls p50 9, p90 30; runs with repeated calls 4/12; prompt tokens mean 53,367.
