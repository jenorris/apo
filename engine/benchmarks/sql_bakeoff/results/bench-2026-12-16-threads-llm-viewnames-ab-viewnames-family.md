# Agent bench 2026-12-16: threads-llm-viewnames-ab-viewnames-family

Models: threads-llm (http://127.0.0.1:8097). Suites: family. Repeat 4. Description variant `viewnames`, scale 0, embedder llamacpp. Experiment run: gates are shown but not enforced and no baseline is written. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| threads-llm | family | reads_pass | 87.5% (14/16, 0 crash(es) excluded) | >= 95% | FAIL |
| threads-llm | family | calls_p90 | 30  | <= 27 | FAIL |
| threads-llm | family | writes_pass | n/a (no write results) | writes ran | FAIL |

## Compared with the previous summary

Previous summary: `bench-2026-12-16-threads-llm-viewhints-ab-viewhints-family.json` (2026-12-16, label threads-llm-viewhints-ab-viewhints-family).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| threads-llm | family | 100.0% -> 87.5% | 31 -> 30 | n/a | f_snow_cause |

## Verdict

FAIL: 3 gate(s) failed (experiment run: not enforced).
- threads-llm/family/reads_pass: 87.5% (need >= 95%)
- threads-llm/family/calls_p90: 30 (need <= 27)
- threads-llm/family/writes_pass: n/a (need writes ran)

Tasks with a lower pass rate than the previous summary (informational): threads-llm/family/f_snow_cause.

## threads-llm / family / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| f_pickup_reach | 4/4 | 11 | 12 | 0 | 17,693 |  |
| f_snow_cause | 2/4 | 30 | 30 | 13 | 117,254 |  |
| f_maple | 4/4 | 11 | 29 | 0 | 39,622 |  |
| f_health | 4/4 | 21 | 21 | 2 | 80,634 |  |

**Total:** 14/16 passed (crashes excluded: 0); calls p50 18, p90 30; runs with repeated calls 8/16; prompt tokens mean 63,801.
