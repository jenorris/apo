# Hard suite (H1-H8), Qwen4-35B-A3B IQ4_XS, 1.0 surface

Reads: arm `v1` (read_note, search_notes, query), 2 runs plus a rerun of 3 tasks. Writes: arm `v1all` (+ write_note, edit_note, edit_table, move_note), 2 runs. `BAKEOFF_SUITE=hard`; fixture `fixture_hard.py`, tasks `tasks_hard.py`. P = pass, f = fail, X = harness crash (llama-server HTTP 400); number = tool calls.

| task | family | runs | mean calls | prompt tok/run |
|---|---|---|---|---|
| h1_stone_count | wide | P4 P3 | 3.5 | 14,844 |
| h1_spared | wide | P29 f4 P9 P9 | 12.8 | 16,715 |
| h1_cause | wide | P3 P2 | 2.5 | 8,522 |
| h1_moon_restore | wide | P10 P5 | 7.5 | 18,639 |
| h5_strength | aggregate | P5 P5 | 5.0 | 14,478 |
| h2_dopp | scoped | P7 P16 | 11.5 | 40,572 |
| h2_saw_through | scoped | P29 P26 | 27.5 | 130,796 |
| h4_unregistered | types | f32 P25 P29 P32 | 29.5 | 146,517 |
| h8_deep | spatial | P23 P34 | 28.5 | 128,900 |
| h8_gull_moved | spatial | P7 P31 | 19.0 | 75,893 |
| h8_route_fast | spatial | P26 X0 P21 P28 | 25.0 | 152,673 |
| h8_route_moon | spatial | P7 P7 | 7.0 | 9,046 |
| h8_route_closed | spatial | P5 P5 | 5.0 | 16,438 |
| h8_together | spatial | P5 P5 | 5.0 | 11,431 |
| h8_met_mira | spatial | P2 P9 | 5.5 | 12,356 |
| noise_sefa | history | P16 P7 | 11.5 | 41,954 |
| wh_basilisk | wide | P13 P11 | 12.0 | 32,032 |
| wh_moon_end | wide | P21 P12 | 16.5 | 42,522 |
| wh_relocate | spatial | P15 P15 | 15.0 | 64,156 |

## After the `types` / `within` / `edges` views and list-field milestones (2026-12-16)

| task | pass before | pass after | calls before → after | prompt tok before → after |
|---|---|---|---|---|
| h1_stone_count | 2/2 | 2/2 | 3.5 → 14.0 | 14,844 → 57,049 |
| h1_spared | 3/4 | 2/2 | 12.8 → 4.5 | 16,715 → 20,523 |
| h1_cause | 2/2 | 2/2 | 2.5 → 15.5 | 8,522 → 81,652 |
| h1_moon_restore | 2/2 | 2/2 | 7.5 → 5.0 | 18,639 → 10,962 |
| h5_strength | 2/2 | 2/2 | 5.0 → 4.5 | 14,478 → 16,981 |
| h2_dopp | 2/2 | 2/2 | 11.5 → 4.0 | 40,572 → 9,950 |
| h2_saw_through | 2/2 | 2/2 | 27.5 → 9.5 | 130,796 → 27,516 |
| h4_unregistered | 3/4 | 2/2 | 29.5 → 3.0 | 146,517 → 8,976 |
| h8_deep | 2/2 | 2/2 | 28.5 → 18.5 | 128,900 → 80,868 |
| h8_gull_moved | 2/2 | 2/2 | 19.0 → 10.0 | 75,893 → 25,726 |
| h8_route_fast | 3/4 | 2/2 | 25.0 → 10.0 | 152,673 → 30,183 |
| h8_route_moon | 2/2 | 2/2 | 7.0 → 10.5 | 9,046 → 32,328 |
| h8_route_closed | 2/2 | 2/2 | 5.0 → 6.5 | 16,438 → 25,372 |
| h8_together | 2/2 | 2/2 | 5.0 → 8.5 | 11,431 → 15,693 |
| h8_met_mira | 2/2 | 2/2 | 5.5 → 5.5 | 12,356 → 18,132 |
| noise_sefa | 2/2 | 2/2 | 11.5 → 7.0 | 41,954 → 32,044 |
| wh_basilisk | 2/2 | 2/2 | 12.0 → 14.0 | 32,032 → 57,842 |
| wh_moon_end | 2/2 | 2/2 | 16.5 → 12.5 | 42,522 → 28,122 |
| wh_relocate | 2/2 | 2/2 | 15.0 → 8.0 | 64,156 → 21,394 |

Reads: 35/38 → 32/32; mean calls 14.1 → 8.5; mean prompt tokens 58,343 → 30,872. Writes 6/6 both.
Regressions to recheck at higher n: h1_stone_count (re-verified a correct count) and h1_cause (looped search_notes/read_note, never used query).

Recheck at n=4 (`qwen4-hard-reads-views-recheck.jsonl`): h1_cause 4/4 in 1-15 calls (noise). h1_stone_count 4/4 but 15-62 calls: after a first query that returned 0 (`conditions LIKE '%stone%'`), the model read every soldier note one by one to confirm the count (57 read_note calls in the worst run). It never doubts a correct count from the `status` column; it doubts its own wrong first query. Not traced to the new views; still the worst task by cost.
