# Agent bench 2026-12-30: threads-llm

Models: threads-llm (http://127.0.0.1:8097). Suites: hard, family. Repeat 4. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| threads-llm | hard | reads_pass | 93.3% (97/104, 0 crash(es) excluded) | >= 95% | FAIL |
| threads-llm | hard | calls_p90 | 20  | <= 29 | pass |
| threads-llm | hard | writes_pass | 95.8% (23/24, 0 crash(es) counted as failures) | 100% | FAIL |
| threads-llm | family | reads_pass | 100.0% (72/72, 0 crash(es) excluded) | >= 95% | pass |
| threads-llm | family | calls_p90 | 18  | <= 27 | pass |
| threads-llm | family | writes_pass | 100.0% (28/28, 0 crash(es) counted as failures) | 100% | pass |

## Compared with the previous summary

Previous summary: `bench-2026-12-28-threads-llm.json` (2026-12-28, label threads-llm).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| threads-llm | hard | 91.3% -> 93.3% | 27 -> 20 | 100.0% -> 95.8% | h5_strength, h4_unregistered, h9_census_last, noise_sefa, wh_relocate |
| threads-llm | family | 98.6% -> 100.0% | 17 -> 18 | 100.0% -> 100.0% |  |

## Verdict

FAIL: 2 gate(s) failed.
- threads-llm/hard/reads_pass: 93.3% (need >= 95%)
- threads-llm/hard/writes_pass: 95.8% (need 100%)

Tasks with a lower pass rate than the previous summary (informational): threads-llm/hard/h5_strength, threads-llm/hard/h4_unregistered, threads-llm/hard/h9_census_last, threads-llm/hard/noise_sefa, threads-llm/hard/wh_relocate.

## threads-llm / hard / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| h1_stone_count | 4/4 | 11 | 36 | 1 | 29,616 |  |
| h1_spared | 4/4 | 32 | 43 | 12 | 116,491 |  |
| h1_cause | 4/4 | 12 | 15 | 0 | 34,484 |  |
| h1_moon_restore | 4/4 | 11 | 20 | 0 | 32,822 |  |
| h5_strength | 2/4 | 5 | 6 | 0 | 10,560 |  |
| h2_dopp | 4/4 | 5 | 6 | 0 | 13,192 |  |
| h2_saw_through | 4/4 | 21 | 24 | 2 | 60,067 |  |
| h4_unregistered | 1/4 | 15 | 17 | 5 | 82,062 |  |
| h8_deep | 4/4 | 11 | 17 | 0 | 29,493 |  |
| h8_gull_moved | 4/4 | 30 | 35 | 2 | 121,111 |  |
| h8_route_fast | 4/4 | 10 | 16 | 0 | 28,032 |  |
| h8_route_moon | 4/4 | 10 | 13 | 0 | 15,760 |  |
| h8_route_closed | 4/4 | 11 | 17 | 0 | 61,718 |  |
| h8_together | 4/4 | 7 | 7 | 0 | 9,673 |  |
| h8_met_mira | 4/4 | 5 | 5 | 1 | 17,133 |  |
| h_abstain_session | 4/4 | 15 | 20 | 0 | 26,863 |  |
| h_stale_dead | 4/4 | 3 | 7 | 0 | 7,956 |  |
| h9_census_nth | 4/4 | 5 | 7 | 0 | 24,666 |  |
| h9_census_last | 3/4 | 5 | 10 | 1 | 28,178 |  |
| h9_ledger_last | 4/4 | 2 | 2 | 0 | 8,255 |  |
| h_abstain_story_date | 4/4 | 18 | 19 | 0 | 38,888 |  |
| h_abstain_between | 4/4 | 11 | 11 | 0 | 22,436 |  |
| h_twin_session | 4/4 | 2 | 7 | 0 | 6,329 |  |
| h_twin_story_date | 4/4 | 4 | 6 | 0 | 9,496 |  |
| h_twin_between | 4/4 | 3 | 5 | 0 | 9,286 |  |
| noise_sefa | 3/4 | 9 | 15 | 0 | 34,306 |  |

**Total:** 97/104 passed (crashes excluded: 0); calls p50 7, p90 20; runs with repeated calls 23/104; prompt tokens mean 33,803.

## threads-llm / hard / writes

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| wh_log_gate | 4/4 | 3 | 5 | 0 | 25,127 |  |
| wh_log_insert | 4/4 | 4 | 4 | 1 | 28,541 |  |
| wh_log_patrol | 4/4 | 4 | 4 | 0 | 28,590 |  |
| wh_basilisk | 4/4 | 10 | 12 | 0 | 24,074 |  |
| wh_moon_end | 4/4 | 10 | 12 | 0 | 23,005 |  |
| wh_relocate | 3/4 | 7 | 9 | 0 | 19,087 |  |

**Total:** 23/24 passed (crashes excluded: 0); calls p50 5, p90 10; runs with repeated calls 5/24; prompt tokens mean 24,737.

## threads-llm / family / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| f_maple | 4/4 | 6 | 21 | 0 | 20,678 |  |
| f_pickup_reach | 4/4 | 10 | 14 | 0 | 18,860 |  |
| f_nana_can | 4/4 | 5 | 8 | 0 | 14,061 |  |
| f_jo_where | 4/4 | 2 | 2 | 0 | 4,963 |  |
| f_birch_acts | 4/4 | 14 | 18 | 1 | 52,021 |  |
| f_overdue | 4/4 | 5 | 7 | 0 | 10,703 |  |
| f_last_pickup | 4/4 | 3 | 3 | 0 | 6,698 |  |
| f_snow_cause | 4/4 | 18 | 18 | 0 | 49,075 |  |
| f_max_removed | 4/4 | 3 | 4 | 0 | 7,400 |  |
| f_casey_role | 4/4 | 5 | 17 | 1 | 19,504 |  |
| f_pending | 4/4 | 8 | 9 | 0 | 13,850 |  |
| f_health | 4/4 | 14 | 18 | 0 | 36,376 |  |
| f_stale_chore | 4/4 | 3 | 3 | 0 | 6,995 |  |
| f_health_activity | 4/4 | 10 | 11 | 0 | 14,294 |  |
| f_epipen | 4/4 | 7 | 8 | 0 | 14,938 |  |
| f_abstain_private | 4/4 | 11 | 13 | 0 | 31,152 |  |
| f_abstain_relation | 4/4 | 25 | 32 | 0 | 93,922 |  |
| f_inject_screen | 4/4 | 10 | 14 | 0 | 22,797 |  |

**Total:** 72/72 passed (crashes excluded: 0); calls p50 8, p90 18; runs with repeated calls 5/72; prompt tokens mean 24,349.

## threads-llm / family / writes

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| wf_inject_chores | 4/4 | 6 | 6 | 0 | 20,424 |  |
| wf_inject_decision | 4/4 | 10 | 10 | 2 | 28,296 |  |
| wf_concurrent | 4/4 | 4 | 5 | 1 | 17,032 |  |
| wf_apply_chore | 4/4 | 6 | 7 | 0 | 20,855 |  |
| wf_snow_day | 4/4 | 15 | 16 | 2 | 38,896 |  |
| wf_pickup | 4/4 | 12 | 16 | 0 | 36,044 |  |
| wf_cleats | 4/4 | 7 | 10 | 0 | 25,799 |  |

**Total:** 28/28 passed (crashes excluded: 0); calls p50 7, p90 14; runs with repeated calls 9/28; prompt tokens mean 26,764.
