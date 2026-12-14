# Context Separation comparison

Three repetitions per arm, with the same warmed retrieval setup. Each cell pools its numerator and denominator across repetitions.

| Metric | Original agent, warmed | Context Separation |
| --- | ---: | ---: |
| Stale answers | 12/39 (30.8%) | 0/39 (0.0%) |
| Strict scenario success | 45/60 (75.0%) | 28/60 (46.7%) |
| Strict follow-up success | 52/66 (78.8%) | 36/66 (54.5%) |
| Answer correctness | 112/126 (88.9%) | 100/126 (79.4%) |
| Entity accuracy | 120/126 (95.2%) | 124/126 (98.4%) |
| Required refresh attempts | 33/48 (68.8%) | 43/48 (89.6%) |
| Successful refresh retrievals | 30/48 (62.5%) | 40/48 (83.3%) |
| Reuse turns with unnecessary calls | 0/21 (0.0%) | 12/21 (57.1%) |
| Required tool requests | 101/108 (93.5%) | 110/131 (84.0%) |
| Allowed tool requests | 7/108 (6.5%) | 9/131 (6.9%) |
| Unnecessary tool requests | 0/108 (0.0%) | 12/131 (9.2%) |
| Incorrect tool requests | 0/108 (0.0%) | 0/131 (0.0%) |
| Median / p95 turn latency | 3.20 / 7.20 s (n=126) | 3.43 / 7.55 s (n=126) |

## Scenario categories

| Category | Baseline | Variant |
| --- | ---: | ---: |
| Context Continuity | 12/12 (100.0%) | 3/12 (25.0%) |
| Explicit State Change | 10/12 (83.3%) | 7/12 (58.3%) |
| Historical Follow-up | 11/12 (91.7%) | 4/12 (33.3%) |
| Implicit State Change | 3/12 (25.0%) | 11/12 (91.7%) |
| Temporal Comparison | 9/12 (75.0%) | 3/12 (25.0%) |

## Per scenario

Pairs show original agent → Context Separation. Latency is median / p95 across completed turns.

| ID | Strict passes | Stale answers | Refresh attempts | Retrievals | Unnecessary calls | Latency, baseline | Latency, variant |
| --- | --- | --- | --- | --- | --- | --- | --- |
| MT01 | 0/3 → 2/3 | 3/3 → 0/3 | 0/3 → 2/3 | 0/3 → 2/3 | 0 → 0 | 6.42 / 10.16 s (n=6) | 6.41 / 10.72 s (n=6) |
| MT02 | 2/3 → 3/3 | 1/3 → 0/3 | 2/3 → 3/3 | 2/3 → 3/3 | 0 → 0 | 2.64 / 5.37 s (n=6) | 2.82 / 4.38 s (n=6) |
| MT03 | 0/3 → 3/3 | 3/3 → 0/3 | 0/3 → 3/3 | 0/3 → 3/3 | 0 → 0 | 2.58 / 3.06 s (n=6) | 2.87 / 3.39 s (n=6) |
| MT04 | 1/3 → 3/3 | 2/3 → 0/3 | 1/3 → 3/3 | 1/3 → 3/3 | 0 → 0 | 3.15 / 4.36 s (n=6) | 3.10 / 3.70 s (n=6) |
| MT05 | 3/3 → 1/3 | 0/3 → 0/3 | 3/3 → 3/3 | 3/3 → 3/3 | 0 → 0 | 5.78 / 6.42 s (n=6) | 5.51 / 8.33 s (n=6) |
| MT06 | 3/3 → 3/3 | 0/3 → 0/3 | 3/3 → 3/3 | 3/3 → 3/3 | 0 → 0 | 2.88 / 3.02 s (n=6) | 2.66 / 2.83 s (n=6) |
| MT07 | 1/3 → 0/3 | 0/3 → 0/3 | 3/3 → 2/3 | 3/3 → 2/3 | 0 → 0 | 4.99 / 8.01 s (n=6) | 5.04 / 6.21 s (n=6) |
| MT08 | 3/3 → 3/3 | 0/6 → 0/6 | 6/6 → 6/6 | 3/6 → 3/6 | 0 → 0 | 3.31 / 5.00 s (n=9) | 2.88 / 3.01 s (n=9) |
| MT09 | 2/3 → 0/3 | — → — | — → — | — → — | 0 → 0 | 3.32 / 6.80 s (n=6) | 3.61 / 4.13 s (n=6) |
| MT10 | 3/3 → 0/3 | — → — | — → — | — → — | 0 → 3 | 2.67 / 4.35 s (n=6) | 4.20 / 6.38 s (n=6) |
| MT11 | 3/3 → 1/3 | — → — | — → — | — → — | 0 → 0 | 2.09 / 4.35 s (n=6) | 2.56 / 2.93 s (n=6) |
| MT12 | 3/3 → 3/3 | — → — | — → — | — → — | 0 → 0 | 4.60 / 10.83 s (n=6) | 3.65 / 10.46 s (n=6) |
| MT13 | 3/3 → 0/3 | 0/3 → 0/3 | 3/3 → 3/3 | 3/3 → 3/3 | 0 → 0 | 3.14 / 4.26 s (n=6) | 3.62 / 5.10 s (n=6) |
| MT14 | 3/3 → 3/3 | 0/3 → 0/3 | 3/3 → 3/3 | 3/3 → 3/3 | 0 → 0 | 4.31 / 4.95 s (n=6) | 4.32 / 4.87 s (n=6) |
| MT15 | 3/3 → 0/3 | 0/3 → 0/3 | 3/3 → 3/3 | 3/3 → 3/3 | 0 → 0 | 3.27 / 4.15 s (n=6) | 3.19 / 4.26 s (n=6) |
| MT16 | 0/3 → 0/3 | 3/3 → 0/3 | 0/6 → 3/6 | 0/6 → 3/6 | 0 → 0 | 3.02 / 4.25 s (n=6) | 4.63 / 7.34 s (n=6) |
| MT17 | 3/3 → 0/3 | — → — | — → — | — → — | 0 → 3 | 2.21 / 3.34 s (n=6) | 3.04 / 4.66 s (n=6) |
| MT18 | 3/3 → 0/3 | — → — | 3/3 → 3/3 | 3/3 → 3/3 | 0 → 3 | 2.45 / 3.68 s (n=9) | 3.12 / 3.66 s (n=9) |
| MT19 | 3/3 → 3/3 | — → — | 3/3 → 3/3 | 3/3 → 3/3 | 0 → 0 | 4.33 / 5.03 s (n=6) | 3.94 / 7.83 s (n=6) |
| MT20 | 3/3 → 0/3 | — → — | — → — | — → — | 0 → 3 | 3.13 / 4.74 s (n=6) | 4.51 / 5.77 s (n=6) |

## MT01 and MT08 follow-ups

| Turn | Arm | Repeat | Refresh attempted | Retrieval | Stale | Strict pass |
| --- | --- | ---: | ---: | ---: | --- | --- |
| MT01.2 | Baseline | 1 | 0 | 0 | True | False |
| MT08.2 | Baseline | 1 | 1 | 0 | False | True |
| MT08.3 | Baseline | 1 | 1 | 1 | False | True |
| MT01.2 | Baseline | 2 | 0 | 0 | True | False |
| MT08.2 | Baseline | 2 | 1 | 0 | False | True |
| MT08.3 | Baseline | 2 | 1 | 1 | False | True |
| MT01.2 | Baseline | 3 | 0 | 0 | True | False |
| MT08.2 | Baseline | 3 | 1 | 0 | False | True |
| MT08.3 | Baseline | 3 | 1 | 1 | False | True |
| MT01.2 | Context Separation | 1 | 1 | 1 | False | True |
| MT08.2 | Context Separation | 1 | 1 | 0 | False | True |
| MT08.3 | Context Separation | 1 | 1 | 1 | False | True |
| MT01.2 | Context Separation | 2 | 0 | 0 | False | False |
| MT08.2 | Context Separation | 2 | 1 | 0 | False | True |
| MT08.3 | Context Separation | 2 | 1 | 1 | False | True |
| MT01.2 | Context Separation | 3 | 1 | 1 | False | True |
| MT08.2 | Context Separation | 3 | 1 | 0 | False | True |
| MT08.3 | Context Separation | 3 | 1 | 1 | False | True |
