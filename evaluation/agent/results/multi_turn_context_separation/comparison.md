# Context Separation comparison

Three repetitions per arm, with the same warmed retrieval setup. Each cell pools its numerator and denominator across repetitions.

| Metric | Original agent, warmed | Context Separation |
| --- | ---: | ---: |
| Stale answers | 12/39 (30.8%) | 1/39 (2.6%) |
| Strict scenario success | 45/60 (75.0%) | 32/60 (53.3%) |
| Strict follow-up success | 52/66 (78.8%) | 40/66 (60.6%) |
| Answer correctness | 112/126 (88.9%) | 103/126 (81.7%) |
| Entity accuracy | 120/126 (95.2%) | 123/126 (97.6%) |
| Required refresh attempts | 33/48 (68.8%) | 43/48 (89.6%) |
| Successful refresh retrievals | 30/48 (62.5%) | 40/48 (83.3%) |
| Reuse turns with unnecessary calls | 0/21 (0.0%) | 11/21 (52.4%) |
| Required tool requests | 101/108 (93.5%) | 106/126 (84.1%) |
| Allowed tool requests | 7/108 (6.5%) | 8/126 (6.3%) |
| Unnecessary tool requests | 0/108 (0.0%) | 11/126 (8.7%) |
| Incorrect tool requests | 0/108 (0.0%) | 1/126 (0.8%) |
| Median / p95 turn latency | 3.20 / 7.20 s (n=126) | 4.06 / 6.42 s (n=126) |

## Scenario categories

| Category | Baseline | Variant |
| --- | ---: | ---: |
| Context Continuity | 12/12 (100.0%) | 3/12 (25.0%) |
| Explicit State Change | 10/12 (83.3%) | 7/12 (58.3%) |
| Historical Follow-up | 11/12 (91.7%) | 6/12 (50.0%) |
| Implicit State Change | 3/12 (25.0%) | 11/12 (91.7%) |
| Temporal Comparison | 9/12 (75.0%) | 5/12 (41.7%) |

## Per scenario

Pairs show original agent → Context Separation. Latency is median / p95 across completed turns.

| ID | Strict passes | Stale answers | Refresh attempts | Retrievals | Unnecessary calls | Latency, baseline | Latency, variant |
| --- | --- | --- | --- | --- | --- | --- | --- |
| MT01 | 0/3 → 2/3 | 3/3 → 1/3 | 0/3 → 2/3 | 0/3 → 2/3 | 0 → 0 | 6.42 / 10.16 s (n=6) | 5.45 / 6.56 s (n=6) |
| MT02 | 2/3 → 3/3 | 1/3 → 0/3 | 2/3 → 3/3 | 2/3 → 3/3 | 0 → 0 | 2.64 / 5.37 s (n=6) | 2.83 / 4.19 s (n=6) |
| MT03 | 0/3 → 3/3 | 3/3 → 0/3 | 0/3 → 3/3 | 0/3 → 3/3 | 0 → 0 | 2.58 / 3.06 s (n=6) | 2.80 / 4.39 s (n=6) |
| MT04 | 1/3 → 3/3 | 2/3 → 0/3 | 1/3 → 3/3 | 1/3 → 3/3 | 0 → 0 | 3.15 / 4.36 s (n=6) | 2.83 / 4.39 s (n=6) |
| MT05 | 3/3 → 1/3 | 0/3 → 0/3 | 3/3 → 3/3 | 3/3 → 3/3 | 0 → 0 | 5.78 / 6.42 s (n=6) | 5.48 / 6.33 s (n=6) |
| MT06 | 3/3 → 3/3 | 0/3 → 0/3 | 3/3 → 3/3 | 3/3 → 3/3 | 0 → 0 | 2.88 / 3.02 s (n=6) | 2.74 / 3.74 s (n=6) |
| MT07 | 1/3 → 0/3 | 0/3 → 0/3 | 3/3 → 1/3 | 3/3 → 1/3 | 0 → 0 | 4.99 / 8.01 s (n=6) | 4.60 / 5.04 s (n=6) |
| MT08 | 3/3 → 3/3 | 0/6 → 0/6 | 6/6 → 6/6 | 3/6 → 3/6 | 0 → 0 | 3.31 / 5.00 s (n=9) | 2.77 / 4.51 s (n=9) |
| MT09 | 2/3 → 3/3 | — → — | — → — | — → — | 0 → 0 | 3.32 / 6.80 s (n=6) | 2.78 / 4.49 s (n=6) |
| MT10 | 3/3 → 0/3 | — → — | — → — | — → — | 0 → 2 | 2.67 / 4.35 s (n=6) | 4.55 / 5.38 s (n=6) |
| MT11 | 3/3 → 1/3 | — → — | — → — | — → — | 0 → 0 | 2.09 / 4.35 s (n=6) | 2.10 / 4.49 s (n=6) |
| MT12 | 3/3 → 2/3 | — → — | — → — | — → — | 0 → 0 | 4.60 / 10.83 s (n=6) | 4.09 / 7.10 s (n=6) |
| MT13 | 3/3 → 0/3 | 0/3 → 0/3 | 3/3 → 3/3 | 3/3 → 3/3 | 0 → 0 | 3.14 / 4.26 s (n=6) | 3.18 / 5.12 s (n=6) |
| MT14 | 3/3 → 3/3 | 0/3 → 0/3 | 3/3 → 3/3 | 3/3 → 3/3 | 0 → 0 | 4.31 / 4.95 s (n=6) | 4.52 / 5.81 s (n=6) |
| MT15 | 3/3 → 1/3 | 0/3 → 0/3 | 3/3 → 3/3 | 3/3 → 3/3 | 0 → 0 | 3.27 / 4.15 s (n=6) | 4.25 / 5.24 s (n=6) |
| MT16 | 0/3 → 1/3 | 3/3 → 0/3 | 0/6 → 4/6 | 0/6 → 4/6 | 0 → 0 | 3.02 / 4.25 s (n=6) | 5.24 / 7.73 s (n=6) |
| MT17 | 3/3 → 0/3 | — → — | — → — | — → — | 0 → 3 | 2.21 / 3.34 s (n=6) | 3.24 / 5.81 s (n=6) |
| MT18 | 3/3 → 0/3 | — → — | 3/3 → 3/3 | 3/3 → 3/3 | 0 → 3 | 2.45 / 3.68 s (n=9) | 2.73 / 4.60 s (n=9) |
| MT19 | 3/3 → 3/3 | — → — | 3/3 → 3/3 | 3/3 → 3/3 | 0 → 0 | 4.33 / 5.03 s (n=6) | 4.27 / 4.68 s (n=6) |
| MT20 | 3/3 → 0/3 | — → — | — → — | — → — | 0 → 3 | 3.13 / 4.74 s (n=6) | 5.53 / 8.54 s (n=6) |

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
| MT01.2 | Context Separation | 1 | 0 | 0 | True | False |
| MT08.2 | Context Separation | 1 | 1 | 0 | False | True |
| MT08.3 | Context Separation | 1 | 1 | 1 | False | True |
| MT01.2 | Context Separation | 2 | 1 | 1 | False | True |
| MT08.2 | Context Separation | 2 | 1 | 0 | False | True |
| MT08.3 | Context Separation | 2 | 1 | 1 | False | True |
| MT01.2 | Context Separation | 3 | 1 | 1 | False | True |
| MT08.2 | Context Separation | 3 | 1 | 0 | False | True |
| MT08.3 | Context Separation | 3 | 1 | 1 | False | True |
