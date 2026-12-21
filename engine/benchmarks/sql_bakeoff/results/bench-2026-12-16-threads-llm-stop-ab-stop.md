# Agent bench 2026-12-16: threads-llm-stop-ab-stop

Models: threads-llm (http://127.0.0.1:8097). Suites: family. Repeat 4. Description variant `stop`, scale 0, embedder llamacpp. Experiment run: gates are shown but not enforced and no baseline is written. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| threads-llm | family | reads_pass | 83.3% (10/12, 0 crash(es) excluded) | >= 95% | FAIL |
| threads-llm | family | calls_p90 | 21  | <= 27 | pass |
| threads-llm | family | writes_pass | n/a (no write results) | writes ran | FAIL |

## Compared with the previous summary

No earlier bench-*.json to compare with (first run).

## Verdict

FAIL: 2 gate(s) failed (experiment run: not enforced).
- threads-llm/family/reads_pass: 83.3% (need >= 95%)
- threads-llm/family/writes_pass: n/a (need writes ran)

## threads-llm / family / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| f_snow_cause | 4/4 | 15 | 21 | 1 | 76,864 |  |
| f_maple | 2/4 | 12 | 22 | 1 | 21,487 |  |
| f_pending | 4/4 | 8 | 9 | 0 | 13,954 |  |

**Total:** 10/12 passed (crashes excluded: 0); calls p50 12, p90 21; runs with repeated calls 6/12; prompt tokens mean 37,435.
