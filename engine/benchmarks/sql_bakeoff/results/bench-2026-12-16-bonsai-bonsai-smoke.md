# Agent bench 2026-12-16: bonsai-bonsai-smoke

Models: bonsai (http://127.0.0.1:8092). Suites: hard. Repeat 1. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| bonsai | hard | reads_pass | 100.0% (2/2, 0 crash(es) excluded) | >= 95% | pass |
| bonsai | hard | calls_p90 | 3  | <= 29 | pass |
| bonsai | hard | writes_pass | n/a (no write results) | writes ran | FAIL |

## Compared with the previous summary

No earlier bench-*.json to compare with (first run).

## Verdict

FAIL: 1 gate(s) failed.
- bonsai/hard/writes_pass: n/a (need writes ran)

## bonsai / hard / reads

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| h1_cause | 1/1 | 2 | 2 | 0 | 7,596 |  |
| h8_deep | 1/1 | 3 | 3 | 0 | 9,566 |  |

**Total:** 2/2 passed (crashes excluded: 0); calls p50 2, p90 3; runs with repeated calls 0/2; prompt tokens mean 8,581.
