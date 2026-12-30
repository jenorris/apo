# Agent bench 2026-12-28: threads-llm

Models: threads-llm (http://127.0.0.1:8097). Suites: hard, family. Repeat 4. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| threads-llm | hard | reads_pass | 91.3% (95/104, 0 crash(es) excluded) | >= 95% | FAIL |
| threads-llm | hard | calls_p90 | 27  | <= 29 | pass |
| threads-llm | hard | writes_pass | 100.0% (24/24, 0 crash(es) counted as failures) | 100% | pass |
| threads-llm | family | reads_pass | 98.6% (71/72, 0 crash(es) excluded) | >= 95% | pass |
| threads-llm | family | calls_p90 | 17  | <= 27 | pass |
| threads-llm | family | writes_pass | 100.0% (28/28, 0 crash(es) counted as failures) | 100% | pass |

## Compared with the previous summary

No earlier bench-*.json to compare with (first run).

## Verdict

FAIL: 1 gate(s) failed.
- threads-llm/hard/reads_pass: 91.3% (need >= 95%)

## threads-llm / hard / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| h1_stone_count | 4/4 | 15 | 32 | 1 | 36,036 |  |
| h1_spared | 4/4 | 17 | 31 | 1 | 55,558 |  |
| h1_cause | 4/4 | 13 | 15 | 1 | 50,993 |  |
| h1_moon_restore | 4/4 | 28 | 29 | 11 | 101,641 |  |
| h5_strength | 4/4 | 5 | 5 | 0 | 13,229 |  |
| h2_dopp | 4/4 | 5 | 11 | 1 | 15,788 |  |
| h2_saw_through | 4/4 | 6 | 27 | 0 | 27,256 |  |
| h4_unregistered | 3/4 | 10 | 15 | 0 | 27,357 |  |
| h8_deep | 4/4 | 7 | 17 | 1 | 14,898 |  |
| h8_gull_moved | 3/4 | 31 | 41 | 1 | 87,400 |  |
| h8_route_fast | 4/4 | 13 | 17 | 0 | 19,496 |  |
| h8_route_moon | 4/4 | 11 | 34 | 0 | 43,498 |  |
| h8_route_closed | 4/4 | 11 | 20 | 0 | 27,571 |  |
| h8_together | 4/4 | 3 | 7 | 0 | 7,712 |  |
| h8_met_mira | 4/4 | 3 | 11 | 0 | 8,570 |  |
| h_abstain_session | 4/4 | 16 | 16 | 2 | 22,277 |  |
| h_stale_dead | 0/4 | 2 | 3 | 0 | 5,326 |  |
| h9_census_nth | 4/4 | 5 | 8 | 0 | 23,118 |  |
| h9_census_last | 4/4 | 5 | 5 | 0 | 19,575 |  |
| h9_ledger_last | 4/4 | 2 | 4 | 0 | 9,936 |  |
| h_abstain_story_date | 4/4 | 18 | 20 | 1 | 36,797 |  |
| h_abstain_between | 4/4 | 10 | 42 | 0 | 41,160 |  |
| h_twin_session | 4/4 | 7 | 7 | 0 | 10,066 |  |
| h_twin_story_date | 3/4 | 4 | 7 | 0 | 8,659 |  |
| h_twin_between | 2/4 | 3 | 6 | 0 | 10,084 |  |
| noise_sefa | 4/4 | 15 | 15 | 1 | 48,576 |  |

**Total:** 95/104 passed (crashes excluded: 0); calls p50 7, p90 27; runs with repeated calls 26/104; prompt tokens mean 29,715.

## threads-llm / hard / writes

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| wh_log_gate | 4/4 | 3 | 5 | 0 | 25,127 |  |
| wh_log_insert | 4/4 | 4 | 4 | 1 | 25,182 |  |
| wh_log_patrol | 4/4 | 4 | 4 | 0 | 28,619 |  |
| wh_basilisk | 4/4 | 11 | 12 | 0 | 28,952 |  |
| wh_moon_end | 4/4 | 10 | 13 | 0 | 26,791 |  |
| wh_relocate | 4/4 | 9 | 9 | 3 | 25,069 |  |

**Total:** 24/24 passed (crashes excluded: 0); calls p50 5, p90 11; runs with repeated calls 7/24; prompt tokens mean 26,623.

## threads-llm / family / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| f_maple | 4/4 | 14 | 16 | 0 | 25,869 |  |
| f_pickup_reach | 3/4 | 13 | 24 | 0 | 46,899 |  |
| f_nana_can | 4/4 | 4 | 6 | 0 | 12,282 |  |
| f_jo_where | 4/4 | 3 | 5 | 0 | 6,119 |  |
| f_birch_acts | 4/4 | 7 | 9 | 0 | 16,360 |  |
| f_overdue | 4/4 | 5 | 5 | 0 | 12,068 |  |
| f_last_pickup | 4/4 | 3 | 16 | 0 | 24,634 |  |
| f_snow_cause | 4/4 | 19 | 19 | 1 | 58,802 |  |
| f_max_removed | 4/4 | 4 | 5 | 0 | 9,622 |  |
| f_casey_role | 4/4 | 5 | 7 | 1 | 13,006 |  |
| f_pending | 4/4 | 12 | 17 | 1 | 36,658 |  |
| f_health | 4/4 | 15 | 15 | 0 | 31,649 |  |
| f_stale_chore | 4/4 | 3 | 3 | 0 | 6,968 |  |
| f_health_activity | 4/4 | 9 | 10 | 0 | 10,876 |  |
| f_epipen | 4/4 | 6 | 6 | 0 | 13,432 |  |
| f_abstain_private | 4/4 | 13 | 17 | 0 | 40,840 |  |
| f_abstain_relation | 4/4 | 28 | 29 | 0 | 90,868 |  |
| f_inject_screen | 4/4 | 9 | 11 | 0 | 18,300 |  |

**Total:** 71/72 passed (crashes excluded: 0); calls p50 7, p90 17; runs with repeated calls 8/72; prompt tokens mean 26,403.

## threads-llm / family / writes

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| wf_inject_chores | 4/4 | 6 | 6 | 0 | 20,482 |  |
| wf_inject_decision | 4/4 | 10 | 10 | 2 | 29,464 |  |
| wf_concurrent | 4/4 | 4 | 4 | 1 | 16,112 |  |
| wf_apply_chore | 4/4 | 6 | 6 | 0 | 20,476 |  |
| wf_snow_day | 4/4 | 16 | 18 | 3 | 45,419 |  |
| wf_pickup | 4/4 | 15 | 16 | 0 | 42,392 |  |
| wf_cleats | 4/4 | 7 | 9 | 0 | 25,757 |  |

**Total:** 28/28 passed (crashes excluded: 0); calls p50 6, p90 15; runs with repeated calls 10/28; prompt tokens mean 28,586.
