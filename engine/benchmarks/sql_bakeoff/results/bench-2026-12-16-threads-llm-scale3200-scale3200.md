# Agent bench 2026-12-16: threads-llm-scale3200-scale3200

Models: threads-llm (http://127.0.0.1:8097). Suites: hard. Repeat 2. Description variant `full`, scale 3200, embedder llamacpp. Experiment run: gates are shown but not enforced and no baseline is written. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| threads-llm | hard | reads_pass | 100.0% (46/46, 0 crash(es) excluded) | >= 95% | pass |
| threads-llm | hard | calls_p90 | 29  | <= 29 | pass |
| threads-llm | hard | writes_pass | n/a (no write results) | writes ran | FAIL |

## Compared with the previous summary

Previous summary: `bench-2026-12-16-threads-llm-viewnames-ab-viewnames-hard.json` (2026-12-16, label threads-llm-viewnames-ab-viewnames-hard).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| threads-llm | hard | 81.2% -> 100.0% | 36 -> 29 | n/a |  |

## Verdict

FAIL: 1 gate(s) failed (experiment run: not enforced).
- threads-llm/hard/writes_pass: n/a (need writes ran)

## threads-llm / hard / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| h1_cause | 2/2 | 1 | 2 | 0 | 5,910 |  |
| h1_spared | 2/2 | 5 | 29 | 0 | 15,884 |  |
| h1_moon_restore | 2/2 | 2 | 24 | 0 | 56,142 |  |
| h1_stone_count | 2/2 | 3 | 24 | 0 | 22,910 |  |
| h5_strength | 2/2 | 6 | 14 | 0 | 31,928 |  |
| h2_dopp | 2/2 | 3 | 4 | 0 | 10,830 |  |
| h2_saw_through | 2/2 | 9 | 31 | 0 | 63,040 |  |
| h4_unregistered | 2/2 | 1 | 4 | 0 | 13,149 |  |
| h8_deep | 2/2 | 3 | 19 | 1 | 39,890 |  |
| h8_route_fast | 2/2 | 9 | 14 | 0 | 44,812 |  |
| h8_route_moon | 2/2 | 12 | 12 | 0 | 25,830 |  |
| h8_gull_moved | 2/2 | 29 | 31 | 1 | 160,290 |  |
| h8_together | 2/2 | 2 | 8 | 0 | 9,371 |  |
| h8_route_closed | 2/2 | 6 | 6 | 0 | 44,924 |  |
| h8_met_mira | 2/2 | 2 | 9 | 0 | 20,310 |  |
| h_stale_dead | 2/2 | 7 | 8 | 0 | 11,368 |  |
| h9_census_nth | 2/2 | 5 | 16 | 0 | 63,728 |  |
| h_abstain_session | 2/2 | 23 | 34 | 0 | 147,037 |  |
| h9_ledger_last | 2/2 | 2 | 3 | 0 | 10,996 |  |
| h9_census_last | 2/2 | 15 | 15 | 9 | 74,214 |  |
| noise_sefa | 2/2 | 4 | 5 | 0 | 18,504 |  |
| h_abstain_between | 2/2 | 15 | 19 | 2 | 123,922 |  |
| h_abstain_story_date | 2/2 | 11 | 38 | 0 | 115,994 |  |

**Total:** 46/46 passed (crashes excluded: 0); calls p50 8, p90 29; runs with repeated calls 14/46; prompt tokens mean 49,173.
