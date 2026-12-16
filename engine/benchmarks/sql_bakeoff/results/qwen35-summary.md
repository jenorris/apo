| arm | runs | pass | mean calls | tool errors | prompt tok/run | completion tok/run | tool reply tok/run | tool ms p50 | tool ms p95 | run s p50 | run s p95 | empty answers |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| tools | 52 | 47/52 | 6.2 | 6 | 35,168 | 539 | 1,719 | 2.6 | 52.8 | 6.7 | 24.5 | 1 |
| sql | 52 | 42/52 | 6.6 | 7 | 27,021 | 564 | 1,985 | 3.0 | 51.4 | 8.8 | 29.1 | 3 |

| family | tools pass | tools calls | sql pass | sql calls |
|---|---|---|---|---|
| aggregate | 2/2 | 8.0 | 2/2 | 5.5 |
| filter | 8/8 | 5.5 | 7/8 | 7.6 |
| graph | 6/6 | 6.2 | 5/6 | 6.5 |
| history | 5/6 | 8.0 | 3/6 | 9.8 |
| join | 7/8 | 10.9 | 6/8 | 11.1 |
| lookup | 6/6 | 2.5 | 6/6 | 2.5 |
| multi-vault | 2/4 | 3.5 | 2/4 | 5.2 |
| recency | 4/4 | 3.0 | 4/4 | 1.5 |
| spatial | 5/6 | 7.3 | 5/6 | 6.3 |
| stale | 2/2 | 3.0 | 2/2 | 3.0 |

| task | tools | sql |
|---|---|---|
| path_level | P3 P5 | P4 P3 |
| heading_rel | P2 P2 | P2 P2 |
| fm_dead | P2 P2 | P1 P1 |
| fm_top_level | P4 P6 | P13 P13 |
| fm_count_faction | P13 P13 | P10 f17 |
| fm_tag | P2 P2 | P3 P3 |
| fm_avg | P7 P9 | P6 P5 |
| backlinks_gull | P1 P1 | f10 P3 |
| neighbors_lantern | P12 P16 | P7 P6 |
| dangling | P4 P3 | P11 P2 |
| recent_session | P2 P2 | P2 P2 |
| recent_modified | P4 P4 | P1 P1 |
| mv_counts | P4 P2 | P2 P2 |
| mv_travel | f5 f3 | f13 f4 |
| join_red_hand_harrow | P13 P8 | P15 P13 |
| join_inside_harrow | P18 f13 | f14 f14 |
| join_dead_in_session | P12 P16 | P14 P12 |
| fts_living_debt | P3 P4 | P4 P3 |
| fts_oil | P1 P2 | P2 P2 |
| spatial_open_from_harrow | P4 P5 | P4 P4 |
| spatial_reach | P6 P5 | P6 P5 |
| spatial_in_harrow | P12 f12 | f6 P13 |
| ms_died | P13 f16 | f18 P7 |
| ms_garrick_before | P4 P4 | f16 f16 |
| ms_count | P9 P2 | P1 P1 |
| stale_mira | P3 P3 | P3 P3 |

SQL-arm tool use:
  runs using query: 28/52; queries 62; failed queries 2
  query errors: {'sql_error': 2}
  tools tool mix: read_note=130, search_notes=105, filter_notes=40, history=36, graph_neighbors=4, vault/describe=3, vault/list=2, vault/export=2, vault/stats=1
  sql tool mix: read_note=158, search_notes=124, vault/query=62, vault/schema=1
