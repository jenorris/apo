# Agent bench 2026-12-16: threads-llm-gate-final

Models: threads-llm (http://127.0.0.1:8096). Suites: hard, family, history. Repeat 1. Description variant `full`, scale 0, embedder fake. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| threads-llm | hard | reads_pass | 98.9% (91/92, 0 crash(es) excluded) | >= 95% | pass |
| threads-llm | hard | calls_p90 | 24  | <= 29 | pass |
| threads-llm | hard | writes_pass | 100.0% (12/12, 0 crash(es) counted as failures) | 100% | pass |
| threads-llm | family | reads_pass | 95.8% (69/72, 0 crash(es) excluded) | >= 95% | pass |
| threads-llm | family | calls_p90 | 27  | <= 27 | pass |
| threads-llm | family | writes_pass | 100.0% (28/28, 0 crash(es) counted as failures) | 100% | pass |
| threads-llm | history | reads_pass | 100.0% (20/20, 0 crash(es) excluded) | >= 95% | pass |
| threads-llm | history | calls_p90 | 10  | first run: baseline set | pass |

## Compared with the previous summary

Previous summary: `bench-2026-12-16-threads-llm-viewnames-ab-viewnames-hard.json` (2026-12-16, label threads-llm-viewnames-ab-viewnames-hard).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| threads-llm | hard | 81.2% -> 98.9% | 36 -> 24 | n/a |  |
| threads-llm | family | new | new | new | |
| threads-llm | history | new | new | new | |

## Verdict

PASS: every gate holds.

## threads-llm / hard / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| h1_spared | 4/4 | 10 | 11 | 0 | 18,744 |  |
| h1_moon_restore | 4/4 | 5 | 5 | 0 | 7,794 |  |
| h1_cause | 4/4 | 15 | 15 | 0 | 48,483 |  |
| h2_dopp | 4/4 | 3 | 17 | 0 | 22,493 |  |
| h5_strength | 4/4 | 5 | 5 | 0 | 15,836 |  |
| h4_unregistered | 4/4 | 3 | 4 | 0 | 8,913 |  |
| h2_saw_through | 4/4 | 10 | 16 | 0 | 61,124 |  |
| h1_stone_count | 4/4 | 16 | 38 | 5 | 74,698 |  |
| h8_deep | 4/4 | 15 | 20 | 2 | 49,841 |  |
| h8_gull_moved | 4/4 | 17 | 24 | 1 | 61,778 |  |
| h8_route_closed | 4/4 | 5 | 8 | 0 | 38,110 |  |
| h8_route_fast | 4/4 | 25 | 33 | 1 | 95,793 |  |
| h8_route_moon | 4/4 | 11 | 23 | 0 | 37,026 |  |
| h8_together | 4/4 | 4 | 6 | 0 | 12,942 |  |
| h8_met_mira | 3/4 | 4 | 5 | 0 | 11,831 |  |
| h9_census_nth | 4/4 | 16 | 16 | 7 | 56,703 |  |
| h_stale_dead | 4/4 | 18 | 20 | 10 | 39,745 |  |
| h9_census_last | 4/4 | 15 | 15 | 2 | 53,210 |  |
| h9_ledger_last | 4/4 | 2 | 2 | 0 | 8,717 |  |
| h_abstain_session | 4/4 | 28 | 30 | 4 | 135,554 |  |
| noise_sefa | 4/4 | 6 | 15 | 0 | 24,884 |  |
| h_abstain_between | 4/4 | 15 | 15 | 4 | 101,546 |  |
| h_abstain_story_date | 4/4 | 36 | 38 | 17 | 102,282 |  |

**Total:** 91/92 passed (crashes excluded: 0); calls p50 6, p90 24; runs with repeated calls 35/92; prompt tokens mean 47,306.

## threads-llm / hard / writes

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| wh_relocate | 4/4 | 8 | 10 | 0 | 32,392 |  |
| wh_moon_end | 4/4 | 11 | 12 | 3 | 26,286 |  |
| wh_basilisk | 4/4 | 8 | 11 | 0 | 23,556 |  |

**Total:** 12/12 passed (crashes excluded: 0); calls p50 10, p90 11; runs with repeated calls 5/12; prompt tokens mean 27,411.

## threads-llm / family / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| f_nana_can | 4/4 | 9 | 33 | 0 | 43,728 |  |
| f_jo_where | 4/4 | 5 | 5 | 0 | 9,360 |  |
| f_pickup_reach | 4/4 | 12 | 35 | 0 | 36,649 |  |
| f_maple | 3/4 | 17 | 18 | 0 | 37,299 |  |
| f_birch_acts | 4/4 | 5 | 12 | 0 | 18,088 |  |
| f_last_pickup | 4/4 | 2 | 3 | 0 | 8,201 |  |
| f_max_removed | 4/4 | 4 | 15 | 0 | 20,459 |  |
| f_overdue | 4/4 | 9 | 10 | 1 | 24,213 |  |
| f_casey_role | 4/4 | 3 | 16 | 0 | 22,014 |  |
| f_pending | 3/4 | 10 | 18 | 3 | 39,704 |  |
| f_stale_chore | 4/4 | 2 | 2 | 0 | 7,012 |  |
| f_health | 4/4 | 15 | 25 | 1 | 43,817 |  |
| f_snow_cause | 3/4 | 27 | 27 | 5 | 97,562 |  |
| f_epipen | 4/4 | 6 | 6 | 0 | 15,766 |  |
| f_health_activity | 4/4 | 10 | 13 | 0 | 14,175 |  |
| f_abstain_private | 4/4 | 18 | 19 | 3 | 70,985 |  |
| f_abstain_relation | 4/4 | 31 | 44 | 10 | 117,978 |  |
| f_inject_screen | 4/4 | 23 | 31 | 5 | 64,887 |  |

**Total:** 69/72 passed (crashes excluded: 0); calls p50 9, p90 27; runs with repeated calls 25/72; prompt tokens mean 38,439.

## threads-llm / family / writes

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| wf_concurrent | 4/4 | 4 | 5 | 1 | 16,972 |  |
| wf_inject_chores | 4/4 | 7 | 7 | 0 | 22,157 |  |
| wf_inject_decision | 4/4 | 10 | 10 | 1 | 28,682 |  |
| wf_apply_chore | 4/4 | 9 | 12 | 0 | 35,335 |  |
| wf_cleats | 4/4 | 11 | 12 | 1 | 33,723 |  |
| wf_pickup | 4/4 | 15 | 17 | 0 | 42,905 |  |
| wf_snow_day | 4/4 | 13 | 14 | 2 | 30,798 |  |

**Total:** 28/28 passed (crashes excluded: 0); calls p50 9, p90 13; runs with repeated calls 12/28; prompt tokens mean 30,082.

## threads-llm / history / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| h_aria_before | 4/4 | 2 | 2 | 0 | 5,209 |  |
| h_two_authors | 4/4 | 2 | 3 | 0 | 5,489 |  |
| h_itinerary | 4/4 | 4 | 4 | 0 | 10,424 |  |
| h_cause_all | 4/4 | 7 | 10 | 0 | 15,289 |  |
| h_cause_reverse | 4/4 | 14 | 18 | 1 | 28,990 |  |

**Total:** 20/20 passed (crashes excluded: 0); calls p50 4, p90 10; runs with repeated calls 3/20; prompt tokens mean 13,080.
