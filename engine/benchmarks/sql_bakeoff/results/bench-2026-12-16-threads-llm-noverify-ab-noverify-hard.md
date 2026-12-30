# Agent bench 2026-12-16: threads-llm-noverify-ab-noverify-hard

Models: threads-llm (http://127.0.0.1:8097). Suites: hard. Repeat 4. Description variant `noverify`, scale 0, embedder llamacpp. Experiment run: gates are shown but not enforced and no baseline is written. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| threads-llm | hard | reads_pass | 87.5% (14/16, 0 crash(es) excluded) | >= 95% | FAIL |
| threads-llm | hard | calls_p90 | 28  | <= 29 | pass |
| threads-llm | hard | writes_pass | n/a (no write results) | writes ran | FAIL |

## Compared with the previous summary

No earlier bench-*.json to compare with (first run).

## Verdict

FAIL: 2 gate(s) failed (experiment run: not enforced).
- threads-llm/hard/reads_pass: 87.5% (need >= 95%)
- threads-llm/hard/writes_pass: n/a (need writes ran)

## threads-llm / hard / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| h1_stone_count | 4/4 | 16 | 39 | 5 | 66,310 |  |
| h8_deep | 2/4 | 18 | 22 | 7 | 50,435 |  |
| h8_route_fast | 4/4 | 17 | 20 | 1 | 53,272 |  |
| h8_gull_moved | 4/4 | 24 | 28 | 0 | 85,329 |  |

**Total:** 14/16 passed (crashes excluded: 0); calls p50 16, p90 28; runs with repeated calls 8/16; prompt tokens mean 63,836.
