# Agent bench 2026-12-16: threads-llm-gate-final-multi

Models: threads-llm (http://127.0.0.1:8097). Suites: multi. Repeat 4. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| threads-llm | multi | reads_pass | 100.0% (12/12, 0 crash(es) excluded) | >= 95% | pass |
| threads-llm | multi | calls_p90 | 11  | first run: baseline set | pass |

## Compared with the previous summary

No earlier bench-*.json to compare with (first run).

## Verdict

PASS: every gate holds.

## threads-llm / multi / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| m_spy_place | 4/4 | 5 | 7 | 0 | 19,644 |  |
| m_lantern_level | 4/4 | 7 | 8 | 0 | 20,878 |  |
| m_route_days | 4/4 | 11 | 17 | 2 | 37,907 |  |

**Total:** 12/12 passed (crashes excluded: 0); calls p50 7, p90 11; runs with repeated calls 5/12; prompt tokens mean 26,143.
