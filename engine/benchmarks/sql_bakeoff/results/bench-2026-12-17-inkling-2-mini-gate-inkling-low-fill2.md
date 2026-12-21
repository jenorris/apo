# Agent bench 2026-12-17: inkling-2-mini-gate-inkling-low-fill2

Models: inkling-2-mini (http://192.168.2.138:8085). Suites: hard. Repeat 2. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| inkling-2-mini | hard | reads_pass | 100.0% (18/18, 0 crash(es) excluded) | >= 95% | pass |
| inkling-2-mini | hard | calls_p90 | 5  | <= 29 | pass |
| inkling-2-mini | hard | writes_pass | n/a (no write results) | writes ran | FAIL |

## Compared with the previous summary

Previous summary: `bench-2026-12-17-inkling-2-mini-think1-n3-hard.json` (2026-12-17, label inkling-2-mini-think1-n3-hard).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| inkling-2-mini | hard | 100.0% -> 100.0% | 12 -> 5 | n/a |  |

## Verdict

FAIL: 1 gate(s) failed.
- inkling-2-mini/hard/writes_pass: n/a (need writes ran)

## inkling-2-mini / hard / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| h1_cause | 2/2 | 3 | 4 | 0 | 14,384 |  |
| h1_moon_restore | 2/2 | 3 | 4 | 0 | 13,874 |  |
| h1_spared | 2/2 | 4 | 4 | 0 | 21,164 |  |
| h1_stone_count | 2/2 | 2 | 4 | 0 | 12,490 |  |
| h2_dopp | 2/2 | 3 | 5 | 0 | 14,872 |  |
| h2_saw_through | 2/2 | 7 | 9 | 0 | 41,308 |  |
| h4_unregistered | 2/2 | 2 | 2 | 0 | 9,442 |  |
| h5_strength | 2/2 | 1 | 2 | 0 | 8,961 |  |
| h8_deep | 2/2 | 3 | 3 | 0 | 18,760 |  |

**Total:** 18/18 passed (crashes excluded: 0); calls p50 3, p90 5; runs with repeated calls 0/18; prompt tokens mean 17,251.
