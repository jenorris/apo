# Agent bench 2026-12-16: inkling-2-mini-ink-smoke

Models: inkling-2-mini (http://192.168.2.138:8085). Suites: hard. Repeat 1. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| inkling-2-mini | hard | reads_pass | 100.0% (1/1, 0 crash(es) excluded) | >= 95% | pass |
| inkling-2-mini | hard | calls_p90 | 3  | <= 29 | pass |
| inkling-2-mini | hard | writes_pass | n/a (no write results) | writes ran | FAIL |

## Compared with the previous summary

No earlier bench-*.json to compare with (first run).

## Verdict

FAIL: 1 gate(s) failed.
- inkling-2-mini/hard/writes_pass: n/a (need writes ran)

## inkling-2-mini / hard / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| h1_cause | 1/1 | 3 | 3 | 0 | 11,980 |  |

**Total:** 1/1 passed (crashes excluded: 0); calls p50 3, p90 3; runs with repeated calls 0/1; prompt tokens mean 11,980.
