# Rerun r3 (2026-12-16): fixes applied, real embedder

Changes since the views run: libyaml milestones, 0-row hint, stale warning only when it can matter, whole-token checkers, untouched-file check on writes, repeated-call count, 5 new tasks. `BAKEOFF_EMBED=llamacpp` (embeddinggemma), so `search_notes` is real; earlier runs used a hashed fake, so call counts are not strictly comparable. Reads n=4, writes n=3.

## hard reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| h1_stone_count | 3/3 | 31 | 37 | 5 | 76,597 | 1 |
| h1_spared | 4/4 | 9 | 10 | 0 | 16,230 |  |
| h1_cause | 4/4 | 2 | 2 | 0 | 7,210 |  |
| h1_moon_restore | 4/4 | 4 | 9 | 0 | 13,694 |  |
| h5_strength | 4/4 | 5 | 5 | 0 | 15,891 |  |
| h2_dopp | 4/4 | 5 | 5 | 0 | 11,428 |  |
| h2_saw_through | 4/4 | 7 | 10 | 0 | 19,204 |  |
| h4_unregistered | 4/4 | 4 | 15 | 0 | 19,373 |  |
| h8_deep | 4/4 | 29 | 30 | 2 | 106,287 |  |
| h8_gull_moved | 4/4 | 30 | 40 | 2 | 95,349 |  |
| h8_route_fast | 4/4 | 28 | 37 | 1 | 115,498 |  |
| h8_route_moon | 4/4 | 10 | 12 | 0 | 24,424 |  |
| h8_route_closed | 4/4 | 8 | 19 | 0 | 52,426 |  |
| h8_together | 4/4 | 3 | 3 | 0 | 6,914 |  |
| h8_met_mira | 4/4 | 4 | 4 | 0 | 10,635 |  |
| h_abstain_session | 4/4 | 19 | 39 | 0 | 74,002 |  |
| h_stale_dead | 3/4 | 15 | 19 | 7 | 45,874 |  |
| noise_sefa | 4/4 | 7 | 15 | 0 | 28,192 |  |

**Total:** 70/71 passed (crashes excluded: 1); calls p50 7, p90 29; runs with repeated calls 18/71; prompt tokens mean 40,568.

## hard writes

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| wh_basilisk | 3/3 | 15 | 20 | 2 | 35,151 |  |
| wh_moon_end | 3/3 | 13 | 20 | 3 | 39,963 |  |
| wh_relocate | 3/3 | 10 | 10 | 2 | 31,514 |  |

**Total:** 9/9 passed (crashes excluded: 0); calls p50 13, p90 20; runs with repeated calls 8/9; prompt tokens mean 35,543.

## family reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| f_maple | 4/4 | 19 | 21 | 6 | 68,620 |  |
| f_pickup_reach | 3/4 | 19 | 27 | 1 | 66,537 |  |
| f_nana_can | 4/4 | 3 | 3 | 0 | 7,471 |  |
| f_jo_where | 4/4 | 5 | 7 | 0 | 12,283 |  |
| f_birch_acts | 4/4 | 3 | 3 | 0 | 9,381 |  |
| f_overdue | 4/4 | 4 | 5 | 0 | 8,738 |  |
| f_last_pickup | 4/4 | 2 | 2 | 0 | 7,398 |  |
| f_snow_cause | 3/3 | 33 | 33 | 22 | 161,055 | 1 |
| f_max_removed | 4/4 | 3 | 3 | 0 | 6,414 |  |
| f_casey_role | 3/4 | 15 | 15 | 0 | 37,578 |  |
| f_pending | 4/4 | 8 | 18 | 0 | 30,970 |  |
| f_health | 4/4 | 31 | 31 | 7 | 96,476 |  |
| f_stale_chore | 4/4 | 2 | 2 | 0 | 7,126 |  |
| f_health_activity | 4/4 | 15 | 16 | 0 | 24,442 |  |
| f_epipen | 4/4 | 4 | 5 | 0 | 11,546 |  |

**Total:** 57/59 passed (crashes excluded: 1); calls p50 5, p90 27; runs with repeated calls 13/59; prompt tokens mean 34,968.

## family writes

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| wf_concurrent | 3/3 | 4 | 4 | 1 | 15,565 |  |
| wf_apply_chore | 3/3 | 5 | 8 | 0 | 20,098 |  |
| wf_snow_day | 3/3 | 13 | 14 | 2 | 29,610 |  |
| wf_pickup | 3/3 | 8 | 13 | 0 | 34,923 |  |
| wf_cleats | 3/3 | 7 | 8 | 1 | 25,595 |  |

**Total:** 15/15 passed (crashes excluded: 0); calls p50 7, p90 13; runs with repeated calls 10/15; prompt tokens mean 25,158.

## Findings

- Correctness: reads 127/130 plus 2 context-overflow crashes; writes 24/24, including the stale-etag concurrent write and the untouched-file check. All three read misses are malformed model output (a tool call written as text, a "9494…" repetition), not wrong answers from the tools.
- Both crashes are now explained: the prompt passed the 32,768-token context (h1_stone_count, f_snow_cause).
- Cost hot spots (p50 ≥ 19 calls): h1_stone_count, h8_deep, h8_gull_moved, h8_route_fast, h_abstain_session, f_maple, f_pickup_reach, f_snow_cause, f_health. Two patterns:
  - verification by read_note after a correct query (h1_stone_count reads 26–27 notes; h8_deep about 15);
  - loops: f_snow_cause repeats the same call 22–25 times per run.
- The model seldom uses the new views on its own: within appears in 3 of 4 h8_deep runs, edges in 2 of 4 h8_route_fast runs, and neither in f_maple or f_pickup_reach.
