# Family OS suite, Qwen4-35B-A3B IQ4_XS, 1.0 surface + views

Three vaults (`family` shared, `private` health, `inbox` requests and check-ins) after Outbox/family-os-design.md; all names invented. Reads: arm `v1`; writes: arm `v1all`. `BAKEOFF_SUITE=family`; fixture `fixture_family.py`, tasks `tasks_family.py`. P = pass, f = fail, X = harness crash (model server HTTP 400); number = tool calls.

| task | family | runs | mean calls | prompt tok/run |
|---|---|---|---|---|
| f_maple | spatial | P9 P13 | 11.0 | 24,342 |
| f_pickup_reach | spatial | P12 P10 | 11.0 | 25,366 |
| f_nana_can | graph | P2 P5 | 3.5 | 8,558 |
| f_jo_where | records | P5 P5 | 5.0 | 9,283 |
| f_birch_acts | filter | P3 P5 | 4.0 | 11,408 |
| f_overdue | filter | P3 P5 | 4.0 | 12,699 |
| f_last_pickup | lookup | P4 P2 | 3.0 | 10,968 |
| f_snow_cause | history | X0 P20 P38 P28 P20 | 26.5 | 117,253 |
| f_max_removed | history | P2 P2 | 2.0 | 4,796 |
| f_casey_role | history | P3 P4 | 3.5 | 10,404 |
| f_pending | multi-vault | P7 P8 | 7.5 | 16,296 |
| f_health | multi-vault | P27 P13 | 20.0 | 82,256 |
| f_epipen | lookup | P5 P6 | 5.5 | 15,177 |
| wf_apply_chore | inbox | P5 P9 | 7.0 | 23,746 |
| wf_snow_day | wide | P15 P9 | 12.0 | 33,078 |
| wf_pickup | records | P10 P5 | 7.5 | 24,532 |
| wf_cleats | inbox | P9 P10 | 9.5 | 32,709 |

Reads 28/29 (the miss is a harness crash); writes 8/8. f_snow_cause run 1 of the rerun found the answer by call 5, then repeated the same three queries until the turn limit: a model loop, not a tool gap.
