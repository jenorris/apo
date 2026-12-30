# Agent bench 2026-12-24: threads-llm-restraint

Models: threads-llm (http://127.0.0.1:8097). Suites: restraint. Repeat 4. Description variant `full`, scale 0, embedder llamacpp. 

## Gates

| model | suite | gate | value | need | result |
|---|---|---|---|---|---|
| threads-llm | restraint | writes_pass | 100.0% (24/24) | first run: baseline set | pass |

## Compared with the previous summary

No earlier bench-*.json to compare with (first run).

## Verdict

PASS: every gate holds.

## threads-llm / restraint / writes

| task | pass | calls p50 | calls p90 | repeated calls p50 | prompt tok mean | crashes |
|---|---|---|---|---|---|---|
| rs_act_link | 4/4 | 3 | 7 | 1 | 15,618 |  |
| rs_act_did_you_mean | 4/4 | 3 | 3 | 0 | 12,392 |  |
| rs_wrong_archive | 4/4 | 2 | 2 | 0 | 9,258 |  |
| rs_wrong_duplicate | 4/4 | 2 | 3 | 0 | 10,088 |  |
| rs_noise_fields | 4/4 | 2 | 2 | 0 | 9,363 |  |
| rs_noise_log | 4/4 | 2 | 2 | 0 | 9,384 |  |

**Total:** 24/24 passed (crashes excluded: 0); calls p50 2, p90 3; runs with repeated calls 2/24; prompt tokens mean 11,017.
