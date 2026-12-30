# Agent bench 2026-12-16: threads-llm-viewnames-ab-viewnames-hard

Models: threads-llm (http://127.0.0.1:8097). Suites: hard. Repeat 4. Description variant `viewnames`, scale 0, embedder llamacpp. Experiment run: gates are shown but not enforced and no baseline is written. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| threads-llm | hard | reads_pass | 81.2% (13/16, 0 crash(es) excluded) | >= 95% | FAIL |
| threads-llm | hard | calls_p90 | 36  | <= 29 | FAIL |
| threads-llm | hard | writes_pass | n/a (no write results) | writes ran | FAIL |

## Compared with the previous summary

Previous summary: `bench-2026-12-16-threads-llm-viewhints-ab-viewhints-hard.json` (2026-12-16, label threads-llm-viewhints-ab-viewhints-hard).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| threads-llm | hard | 100.0% -> 81.2% | 38 -> 36 | n/a | h8_deep |

## Verdict

FAIL: 3 gate(s) failed (experiment run: not enforced).
- threads-llm/hard/reads_pass: 81.2% (need >= 95%)
- threads-llm/hard/calls_p90: 36 (need <= 29)
- threads-llm/hard/writes_pass: n/a (need writes ran)

Tasks with a lower pass rate than the previous summary (informational): threads-llm/hard/h8_deep.

## threads-llm / hard / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| h1_stone_count | 4/4 | 22 | 29 | 0 | 65,922 |  |
| h8_gull_moved | 4/4 | 36 | 44 | 7 | 130,232 |  |
| h8_route_fast | 4/4 | 12 | 14 | 0 | 17,610 |  |
| h8_deep | 1/4 | 19 | 36 | 6 | 48,416 |  |

**Total:** 13/16 passed (crashes excluded: 0); calls p50 19, p90 36; runs with repeated calls 7/16; prompt tokens mean 65,545.
