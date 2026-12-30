# Agent bench 2026-12-16: threads-llm-viewhints-ab-viewhints-hard

Models: threads-llm (http://127.0.0.1:8097). Suites: hard. Repeat 4. Description variant `viewhints`, scale 0, embedder llamacpp. Experiment run: gates are shown but not enforced and no baseline is written. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| threads-llm | hard | reads_pass | 100.0% (16/16, 0 crash(es) excluded) | >= 95% | pass |
| threads-llm | hard | calls_p90 | 38  | <= 29 | FAIL |
| threads-llm | hard | writes_pass | n/a (no write results) | writes ran | FAIL |

## Compared with the previous summary

Previous summary: `bench-2026-12-16-threads-llm-noverify-ab-noverify-hard.json` (2026-12-16, label threads-llm-noverify-ab-noverify-hard).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| threads-llm | hard | 87.5% -> 100.0% | 28 -> 38 | n/a |  |

## Verdict

FAIL: 2 gate(s) failed (experiment run: not enforced).
- threads-llm/hard/calls_p90: 38 (need <= 29)
- threads-llm/hard/writes_pass: n/a (need writes ran)

## threads-llm / hard / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| h1_stone_count | 4/4 | 18 | 38 | 0 | 53,207 |  |
| h8_gull_moved | 4/4 | 23 | 30 | 0 | 88,027 |  |
| h8_route_fast | 4/4 | 14 | 22 | 0 | 38,886 |  |
| h8_deep | 4/4 | 34 | 46 | 3 | 51,533 |  |

**Total:** 16/16 passed (crashes excluded: 0); calls p50 20, p90 38; runs with repeated calls 4/16; prompt tokens mean 57,913.
