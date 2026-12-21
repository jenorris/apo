# Agent bench 2026-12-16: loyal-loyal-smoke

Models: loyal (http://127.0.0.1:8093). Suites: hard. Repeat 1. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| loyal | hard | reads_pass | 100.0% (2/2, 0 crash(es) excluded) | >= 95% | pass |
| loyal | hard | calls_p90 | 20  | <= 29 | pass |
| loyal | hard | writes_pass | n/a (no write results) | writes ran | FAIL |

## Compared with the previous summary

No earlier bench-*.json to compare with (first run).

## Verdict

FAIL: 1 gate(s) failed.
- loyal/hard/writes_pass: n/a (need writes ran)

## loyal / hard / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| h1_cause | 1/1 | 15 | 15 | 0 | 101,048 |  |
| h8_deep | 1/1 | 20 | 20 | 3 | 158,697 |  |

**Total:** 2/2 passed (crashes excluded: 0); calls p50 15, p90 20; runs with repeated calls 1/2; prompt tokens mean 129,872.
