| arm | runs | pass | mean calls | tool errors | prompt tok/run | completion tok/run | tool reply tok/run | tool ms p50 | tool ms p95 | run s p50 | run s p95 | empty answers |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| tools | 52 | 44/52 | 10.1 | 6 | 37,635 | 526 | 2,112 | 3.7 | 65.9 | 8.9 | 43.3 | 7 |
| sql | 52 | 43/52 | 8.2 | 9 | 27,680 | 480 | 2,019 | 5.5 | 66.9 | 8.6 | 34.4 | 7 |

| family | tools pass | tools calls | sql pass | sql calls |
|---|---|---|---|---|
| aggregate | 0/2 | 19.0 | 0/2 | 34.0 |
| filter | 8/8 | 3.8 | 7/8 | 7.6 |
| graph | 5/6 | 4.8 | 6/6 | 5.0 |
| history | 2/6 | 36.7 | 4/6 | 15.2 |
| join | 8/8 | 9.0 | 8/8 | 8.9 |
| lookup | 6/6 | 1.3 | 6/6 | 1.3 |
| multi-vault | 4/4 | 4.0 | 3/4 | 3.2 |
| recency | 4/4 | 2.0 | 4/4 | 2.0 |
| spatial | 6/6 | 12.3 | 3/6 | 11.8 |
| stale | 1/2 | 16.0 | 2/2 | 2.0 |

| task | tools | sql |
|---|---|---|
| path_level | P2 P2 | P2 P2 |
| heading_rel | P1 P1 | P1 P1 |
| fm_dead | P5 P2 | P3 P3 |
| fm_top_level | P3 P4 | P4 f25 |
| fm_count_faction | P5 P6 | P10 P10 |
| fm_tag | P2 P3 | P4 P2 |
| fm_avg | f20 f18 | f46 f22 |
| backlinks_gull | P3 P3 | P3 P8 |
| neighbors_lantern | f9 P9 | P5 P8 |
| dangling | P3 P2 | P3 P3 |
| recent_session | P4 P2 | P3 P3 |
| recent_modified | P1 P1 | P1 P1 |
| mv_counts | P2 P2 | P1 P1 |
| mv_travel | P6 P6 | f6 P5 |
| join_red_hand_harrow | P9 P8 | P8 P8 |
| join_inside_harrow | P4 P6 | P5 P4 |
| join_dead_in_session | P9 P12 | P13 P13 |
| fts_living_debt | P11 P13 | P10 P10 |
| fts_oil | P1 P1 | P1 P1 |
| spatial_open_from_harrow | P6 P6 | f18 P4 |
| spatial_reach | P9 P9 | P7 f21 |
| spatial_in_harrow | P21 P23 | P9 f12 |
| ms_died | f36 f23 | f32 f44 |
| ms_garrick_before | P3 P3 | P3 P7 |
| ms_count | f77 f78 | P2 P3 |
| stale_mira | P2 f30 | P2 P2 |

SQL-arm tool use:
  runs using query: 41/52; queries 112; failed queries 0
  query errors: {}
  tools tool mix: history=173, read_note=150, search_notes=124, filter_notes=64, vault/list=10, graph_neighbors=4, vault/lint=2
  sql tool mix: read_note=207, vault/query=112, search_notes=106
