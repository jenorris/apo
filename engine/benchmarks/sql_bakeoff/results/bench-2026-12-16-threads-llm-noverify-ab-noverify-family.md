# Agent bench 2026-12-16: threads-llm-noverify-ab-noverify-family

Models: threads-llm (http://127.0.0.1:8097). Suites: family. Repeat 4. Description variant `noverify`, scale 0, embedder llamacpp. Experiment run: gates are shown but not enforced and no baseline is written. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| threads-llm | family | reads_pass | 100.0% (16/16, 0 crash(es) excluded) | >= 95% | pass |
| threads-llm | family | calls_p90 | 27  | <= 27 | pass |
| threads-llm | family | writes_pass | n/a (no write results) | writes ran | FAIL |

## Compared with the previous summary

No earlier bench-*.json to compare with (first run).

## Verdict

FAIL: 1 gate(s) failed (experiment run: not enforced).
- threads-llm/family/writes_pass: n/a (need writes ran)

## threads-llm / family / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| f_pickup_reach | 4/4 | 12 | 37 | 0 | 37,944 |  |
| f_maple | 4/4 | 16 | 16 | 6 | 80,281 |  |
| f_snow_cause | 4/4 | 22 | 23 | 2 | 96,508 |  |
| f_health | 4/4 | 19 | 27 | 0 | 79,382 |  |

**Total:** 16/16 passed (crashes excluded: 0); calls p50 19, p90 27; runs with repeated calls 7/16; prompt tokens mean 73,529.
