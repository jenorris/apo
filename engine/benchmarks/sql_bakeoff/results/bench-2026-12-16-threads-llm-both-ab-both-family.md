# Agent bench 2026-12-16: threads-llm-both-ab-both-family

Models: threads-llm (http://127.0.0.1:8097). Suites: family. Repeat 4. Description variant `both`, scale 0, embedder llamacpp. Experiment run: gates are shown but not enforced and no baseline is written. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| threads-llm | family | reads_pass | 93.8% (15/16, 0 crash(es) excluded) | >= 95% | FAIL |
| threads-llm | family | calls_p90 | 28  | <= 27 | FAIL |
| threads-llm | family | writes_pass | n/a (no write results) | writes ran | FAIL |

## Compared with the previous summary

Previous summary: `bench-2026-12-16-threads-llm-viewnames-ab-viewnames-family.json` (2026-12-16, label threads-llm-viewnames-ab-viewnames-family).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| threads-llm | family | 87.5% -> 93.8% | 30 -> 28 | n/a | f_maple |

## Verdict

FAIL: 3 gate(s) failed (experiment run: not enforced).
- threads-llm/family/reads_pass: 93.8% (need >= 95%)
- threads-llm/family/calls_p90: 28 (need <= 27)
- threads-llm/family/writes_pass: n/a (need writes ran)

Tasks with a lower pass rate than the previous summary (informational): threads-llm/family/f_maple.

## threads-llm / family / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| f_maple | 3/4 | 23 | 28 | 0 | 59,889 |  |
| f_pickup_reach | 4/4 | 12 | 13 | 0 | 17,263 |  |
| f_snow_cause | 4/4 | 20 | 22 | 2 | 81,137 |  |
| f_health | 4/4 | 20 | 31 | 1 | 81,870 |  |

**Total:** 15/16 passed (crashes excluded: 0); calls p50 18, p90 28; runs with repeated calls 7/16; prompt tokens mean 60,040.
