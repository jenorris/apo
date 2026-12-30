# Agent bench 2026-12-17: inkling-2-mini-gate-inkling-low-d

Models: inkling-2-mini (http://192.168.2.138:8085). Suites: history, multi. Repeat 4. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| inkling-2-mini | history | reads_pass | 100.0% (20/20, 0 crash(es) excluded) | >= 95% | pass |
| inkling-2-mini | history | calls_p90 | 6  | <= 9 | pass |
| inkling-2-mini | multi | reads_pass | 100.0% (12/12, 0 crash(es) excluded) | >= 95% | pass |
| inkling-2-mini | multi | calls_p90 | 7  | <= 9 | pass |

## Compared with the previous summary

Previous summary: `bench-2026-12-17-inkling-2-mini-think1-n3-hist.json` (2026-12-17, label inkling-2-mini-think1-n3-hist).

| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |
|---|---|---|---|---|---|
| inkling-2-mini | history | 100.0% -> 100.0% | 10 -> 6 | n/a |  |
| inkling-2-mini | multi | new | new | new | |

## Verdict

PASS: every gate holds.

## inkling-2-mini / history / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| h_two_authors | 4/4 | 1 | 1 | 0 | 5,294 |  |
| h_aria_before | 4/4 | 1 | 1 | 0 | 5,308 |  |
| h_itinerary | 4/4 | 4 | 4 | 0 | 15,208 |  |
| h_cause_all | 4/4 | 2 | 3 | 0 | 7,701 |  |
| h_cause_reverse | 4/4 | 6 | 6 | 0 | 21,618 |  |

**Total:** 20/20 passed (crashes excluded: 0); calls p50 2, p90 6; runs with repeated calls 0/20; prompt tokens mean 11,026.

## inkling-2-mini / multi / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| m_lantern_level | 4/4 | 4 | 6 | 0 | 15,824 |  |
| m_route_days | 4/4 | 4 | 7 | 0 | 18,958 |  |
| m_spy_place | 4/4 | 6 | 7 | 0 | 26,362 |  |

**Total:** 12/12 passed (crashes excluded: 0); calls p50 5, p90 7; runs with repeated calls 0/12; prompt tokens mean 20,382.
