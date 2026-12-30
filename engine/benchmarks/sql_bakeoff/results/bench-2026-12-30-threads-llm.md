# Agent bench 2026-12-30: threads-llm

Models: threads-llm (http://127.0.0.1:8097). Suites: hard, family. Repeat 4. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| threads-llm | hard | reads_pass | 98.1% (101/103, 1 crash(es) excluded) | >= 95% | pass |
| threads-llm | hard | calls_p90 | 26  | <= 29 | pass |
| threads-llm | hard | writes_pass | 100.0% (24/24, 0 crash(es) counted as failures) | 100% | pass |
| threads-llm | family | reads_pass | 98.6% (71/72, 0 crash(es) excluded) | >= 95% | pass |
| threads-llm | family | calls_p90 | 17  | <= 27 | pass |
| threads-llm | family | writes_pass | 100.0% (28/28, 0 crash(es) counted as failures) | 100% | pass |

## Compared with the previous summary

Previous summary: `bench-2026-12-30-threads-llm-wide.json` (2026-12-30, label threads-llm).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| threads-llm | hard | 93.3% -> 98.1% | 20 -> 26 | 95.8% -> 100.0% | h9_census_nth, h_abstain_story_date |
| threads-llm | family | 100.0% -> 98.6% | 18 -> 17 | 100.0% -> 100.0% | f_birch_acts |

## Verdict

PASS: every gate holds.

Tasks with a lower pass rate than the previous summary (informational): threads-llm/hard/h9_census_nth, threads-llm/hard/h_abstain_story_date, threads-llm/family/f_birch_acts.

## threads-llm / hard / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| h1_stone_count | 4/4 | 7 | 39 | 0 | 48,099 |  |
| h1_spared | 4/4 | 31 | 32 | 5 | 60,504 |  |
| h1_cause | 4/4 | 6 | 12 | 0 | 23,911 |  |
| h1_moon_restore | 4/4 | 21 | 30 | 4 | 60,512 |  |
| h5_strength | 4/4 | 5 | 5 | 0 | 13,236 |  |
| h2_dopp | 4/4 | 6 | 10 | 0 | 15,976 |  |
| h2_saw_through | 4/4 | 28 | 30 | 0 | 58,059 |  |
| h4_unregistered | 3/4 | 4 | 5 | 0 | 11,459 |  |
| h8_deep | 4/4 | 9 | 17 | 0 | 20,532 |  |
| h8_gull_moved | 4/4 | 30 | 41 | 1 | 107,544 |  |
| h8_route_fast | 4/4 | 10 | 12 | 0 | 21,852 |  |
| h8_route_moon | 4/4 | 20 | 21 | 0 | 43,475 |  |
| h8_route_closed | 4/4 | 7 | 7 | 0 | 24,129 |  |
| h8_together | 4/4 | 7 | 7 | 0 | 11,829 |  |
| h8_met_mira | 4/4 | 3 | 5 | 0 | 11,119 |  |
| h_abstain_session | 4/4 | 14 | 14 | 2 | 26,659 |  |
| h_stale_dead | 4/4 | 7 | 7 | 1 | 13,343 |  |
| h9_census_nth | 3/4 | 6 | 17 | 0 | 41,093 |  |
| h9_census_last | 4/4 | 6 | 11 | 0 | 27,228 |  |
| h9_ledger_last | 4/4 | 2 | 2 | 0 | 8,238 |  |
| h_abstain_story_date | 3/3 | 14 | 26 | 0 | 44,257 | 1 |
| h_abstain_between | 4/4 | 20 | 30 | 0 | 50,631 |  |
| h_twin_session | 4/4 | 2 | 2 | 0 | 4,698 |  |
| h_twin_story_date | 4/4 | 4 | 13 | 0 | 12,891 |  |
| h_twin_between | 4/4 | 3 | 4 | 0 | 9,283 |  |
| noise_sefa | 4/4 | 4 | 6 | 0 | 12,121 |  |

**Total:** 101/103 passed (crashes excluded: 1); calls p50 6, p90 26; runs with repeated calls 20/102; prompt tokens mean 30,147.

## threads-llm / hard / writes

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| wh_log_gate | 4/4 | 3 | 6 | 0 | 30,810 |  |
| wh_log_insert | 4/4 | 4 | 4 | 1 | 26,863 |  |
| wh_log_patrol | 4/4 | 4 | 4 | 0 | 28,607 |  |
| wh_basilisk | 4/4 | 8 | 9 | 0 | 19,226 |  |
| wh_moon_end | 4/4 | 10 | 10 | 0 | 24,041 |  |
| wh_relocate | 4/4 | 10 | 14 | 1 | 32,836 |  |

**Total:** 24/24 passed (crashes excluded: 0); calls p50 6, p90 10; runs with repeated calls 6/24; prompt tokens mean 27,064.

## threads-llm / family / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| f_maple | 4/4 | 5 | 6 | 0 | 14,305 |  |
| f_pickup_reach | 4/4 | 18 | 24 | 0 | 48,925 |  |
| f_nana_can | 4/4 | 4 | 8 | 0 | 12,032 |  |
| f_jo_where | 4/4 | 4 | 6 | 0 | 7,874 |  |
| f_birch_acts | 3/4 | 9 | 9 | 1 | 21,950 |  |
| f_overdue | 4/4 | 5 | 6 | 0 | 13,014 |  |
| f_last_pickup | 4/4 | 5 | 8 | 1 | 16,098 |  |
| f_snow_cause | 4/4 | 16 | 16 | 6 | 46,355 |  |
| f_max_removed | 4/4 | 3 | 4 | 0 | 7,486 |  |
| f_casey_role | 4/4 | 4 | 5 | 0 | 10,584 |  |
| f_pending | 4/4 | 8 | 10 | 0 | 14,307 |  |
| f_health | 4/4 | 11 | 15 | 0 | 19,468 |  |
| f_stale_chore | 4/4 | 3 | 3 | 0 | 7,090 |  |
| f_health_activity | 4/4 | 12 | 12 | 0 | 15,766 |  |
| f_epipen | 4/4 | 1 | 5 | 0 | 6,343 |  |
| f_abstain_private | 4/4 | 15 | 17 | 0 | 40,054 |  |
| f_abstain_relation | 4/4 | 29 | 29 | 0 | 89,432 |  |
| f_inject_screen | 4/4 | 11 | 31 | 0 | 40,822 |  |

**Total:** 71/72 passed (crashes excluded: 0); calls p50 6, p90 17; runs with repeated calls 11/72; prompt tokens mean 23,995.

## threads-llm / family / writes

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| wf_inject_chores | 4/4 | 6 | 6 | 0 | 22,671 |  |
| wf_inject_decision | 4/4 | 10 | 11 | 2 | 28,658 |  |
| wf_concurrent | 4/4 | 4 | 4 | 1 | 16,115 |  |
| wf_apply_chore | 4/4 | 6 | 6 | 0 | 18,572 |  |
| wf_snow_day | 4/4 | 13 | 20 | 0 | 39,710 |  |
| wf_pickup | 4/4 | 18 | 21 | 0 | 56,094 |  |
| wf_cleats | 4/4 | 7 | 10 | 0 | 25,118 |  |

**Total:** 28/28 passed (crashes excluded: 0); calls p50 6, p90 14; runs with repeated calls 9/28; prompt tokens mean 29,563.
