# Agent bench 2026-12-16: threads-llm-viewhints-ab-viewhints-family

Models: threads-llm (http://127.0.0.1:8097). Suites: family. Repeat 4. Description variant `viewhints`, scale 0, embedder llamacpp. Experiment run: gates are shown but not enforced and no baseline is written. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| threads-llm | family | reads_pass | 100.0% (16/16, 0 crash(es) excluded) | >= 95% | pass |
| threads-llm | family | calls_p90 | 31  | <= 27 | FAIL |
| threads-llm | family | writes_pass | n/a (no write results) | writes ran | FAIL |

## Compared with the previous summary

Previous summary: `bench-2026-12-16-threads-llm-noverify-ab-noverify-family.json` (2026-12-16, label threads-llm-noverify-ab-noverify-family).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| threads-llm | family | 100.0% -> 100.0% | 27 -> 31 | n/a |  |

## Verdict

FAIL: 2 gate(s) failed (experiment run: not enforced).
- threads-llm/family/calls_p90: 31 (need <= 27)
- threads-llm/family/writes_pass: n/a (need writes ran)

## threads-llm / family / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| f_maple | 4/4 | 12 | 20 | 0 | 29,267 |  |
| f_snow_cause | 4/4 | 19 | 20 | 0 | 77,450 |  |
| f_health | 4/4 | 31 | 31 | 0 | 102,970 |  |
| f_pickup_reach | 4/4 | 12 | 40 | 0 | 53,089 |  |

**Total:** 16/16 passed (crashes excluded: 0); calls p50 18, p90 31; runs with repeated calls 2/16; prompt tokens mean 65,694.
