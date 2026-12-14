# Full Policy comparison

Three repetitions and 126 completed turns per arm. The benchmark scorer, judge and warmed setup are shared.

| Metric | Warmed baseline | Context Separation | Full Policy |
| --- | ---: | ---: | ---: |
| Stale answers | 12/39 (30.8%) | 4/39 (10.3%) | 0/39 (0.0%) |
| Strict scenario success | 45/60 (75.0%) | 50/60 (83.3%) | 55/60 (91.7%) |
| Strict follow-up success | 52/66 (78.8%) | 60/66 (90.9%) | 63/66 (95.5%) |
| Answer correctness | 112/126 (88.9%) | 117/126 (92.9%) | 123/126 (97.6%) |
| Entity accuracy | 120/126 (95.2%) | 123/126 (97.6%) | 126/126 (100.0%) |
| Required refresh attempts | 33/48 (68.8%) | 41/48 (85.4%) | 48/48 (100.0%) |
| Successful refresh retrievals | 30/48 (62.5%) | 38/48 (79.2%) | 45/48 (93.8%) |
| Reuse turns with unnecessary calls | 0/21 (0.0%) | 0/21 (0.0%) | 0/21 (0.0%) |
| Missed required refresh slots | 15/48 (31.2%) | 7/48 (14.6%) | 0/48 (0.0%) |
| Turns failing grounding | 9/126 (7.1%) | 4/126 (3.2%) | 4/126 (3.2%) |
| Required tool requests | 101/108 (93.5%) | 107/112 (95.5%) | 117/121 (96.7%) |
| Allowed tool requests | 7/108 (6.5%) | 5/112 (4.5%) | 4/121 (3.3%) |
| Unnecessary tool requests | 0/108 (0.0%) | 0/112 (0.0%) | 0/121 (0.0%) |
| Incorrect tool requests | 0/108 (0.0%) | 0/112 (0.0%) | 0/121 (0.0%) |
| Median / p95 turn latency | 3.20 / 7.20 s (n=126) | 3.28 / 7.06 s (n=126) | 1.55 / 4.20 s (n=126) |

Grounding failures are the existing judge's evidence criterion. This measure can include unavailable evidence and is a turn count.

## Scenario categories

| Category | Warmed baseline | Context Separation | Full Policy |
| --- | ---: | ---: | ---: |
| Context Continuity | 12/12 (100.0%) | 12/12 (100.0%) | 12/12 (100.0%) |
| Explicit State Change | 10/12 (83.3%) | 9/12 (75.0%) | 10/12 (83.3%) |
| Historical Follow-up | 11/12 (91.7%) | 10/12 (83.3%) | 9/12 (75.0%) |
| Implicit State Change | 3/12 (25.0%) | 10/12 (83.3%) | 12/12 (100.0%) |
| Temporal Comparison | 9/12 (75.0%) | 9/12 (75.0%) | 12/12 (100.0%) |

## Strict passes by scenario

Refresh and retrieval columns show warmed baseline / Context Separation / Full Policy.

| Scenario | Baseline | Context Separation | Full Policy | Refresh attempts | Retrieved |
| --- | ---: | ---: | ---: | --- | --- |
| MT01 | 0/3 | 1/3 | 3/3 | 0/3 / 1/3 / 3/3 | 0/3 / 1/3 / 3/3 |
| MT02 | 2/3 | 3/3 | 3/3 | 2/3 / 3/3 / 3/3 | 2/3 / 3/3 / 3/3 |
| MT03 | 0/3 | 3/3 | 3/3 | 0/3 / 3/3 / 3/3 | 0/3 / 3/3 / 3/3 |
| MT04 | 1/3 | 3/3 | 3/3 | 1/3 / 3/3 / 3/3 | 1/3 / 3/3 / 3/3 |
| MT05 | 3/3 | 3/3 | 3/3 | 3/3 / 3/3 / 3/3 | 3/3 / 3/3 / 3/3 |
| MT06 | 3/3 | 3/3 | 3/3 | 3/3 / 3/3 / 3/3 | 3/3 / 3/3 / 3/3 |
| MT07 | 1/3 | 0/3 | 1/3 | 3/3 / 3/3 / 3/3 | 3/3 / 3/3 / 3/3 |
| MT08 | 3/3 | 3/3 | 3/3 | 6/6 / 6/6 / 6/6 | 3/6 / 3/6 / 3/6 |
| MT09 | 2/3 | 2/3 | 1/3 | — / — / — | — / — / — |
| MT10 | 3/3 | 3/3 | 3/3 | — / — / — | — / — / — |
| MT11 | 3/3 | 3/3 | 3/3 | — / — / — | — / — / — |
| MT12 | 3/3 | 2/3 | 2/3 | — / — / — | — / — / — |
| MT13 | 3/3 | 3/3 | 3/3 | 3/3 / 3/3 / 3/3 | 3/3 / 3/3 / 3/3 |
| MT14 | 3/3 | 3/3 | 3/3 | 3/3 / 3/3 / 3/3 | 3/3 / 3/3 / 3/3 |
| MT15 | 3/3 | 3/3 | 3/3 | 3/3 / 3/3 / 3/3 | 3/3 / 3/3 / 3/3 |
| MT16 | 0/3 | 0/3 | 3/3 | 0/6 / 1/6 / 6/6 | 0/6 / 1/6 / 6/6 |
| MT17 | 3/3 | 3/3 | 3/3 | — / — / — | — / — / — |
| MT18 | 3/3 | 3/3 | 3/3 | 3/3 / 3/3 / 3/3 | 3/3 / 3/3 / 3/3 |
| MT19 | 3/3 | 3/3 | 3/3 | 3/3 / 3/3 / 3/3 | 3/3 / 3/3 / 3/3 |
| MT20 | 3/3 | 3/3 | 3/3 | — / — / — | — / — / — |

## Policy diagnostics

- Intent classification matched the separate manual annotation on **126/126** turns.
- The policy plan covered **117/117** benchmark tool slots.
- **117/117** planned calls were attempted in the current turn and **114/117** returned successful or empty results. The diagnostics recorded **3** timeouts and **0** out-of-scope planned calls.
- Intent annotations and plan diagnostics do not enter official scoring.

## MT01 and MT08 follow-up turns

| Arm | Run | Turn | Refresh attempted | Retrieval | Stale | Strict pass |
| --- | ---: | --- | ---: | ---: | --- | --- |
| Warmed baseline | 1 | MT01.2 | 0 | 0 | True | False |
| Warmed baseline | 1 | MT08.2 | 1 | 0 | False | True |
| Warmed baseline | 1 | MT08.3 | 1 | 1 | False | True |
| Warmed baseline | 2 | MT01.2 | 0 | 0 | True | False |
| Warmed baseline | 2 | MT08.2 | 1 | 0 | False | True |
| Warmed baseline | 2 | MT08.3 | 1 | 1 | False | True |
| Warmed baseline | 3 | MT01.2 | 0 | 0 | True | False |
| Warmed baseline | 3 | MT08.2 | 1 | 0 | False | True |
| Warmed baseline | 3 | MT08.3 | 1 | 1 | False | True |
| Context Separation | 1 | MT01.2 | 0 | 0 | True | False |
| Context Separation | 1 | MT08.2 | 1 | 0 | False | True |
| Context Separation | 1 | MT08.3 | 1 | 1 | False | True |
| Context Separation | 2 | MT01.2 | 0 | 0 | True | False |
| Context Separation | 2 | MT08.2 | 1 | 0 | False | True |
| Context Separation | 2 | MT08.3 | 1 | 1 | False | True |
| Context Separation | 3 | MT01.2 | 1 | 1 | False | True |
| Context Separation | 3 | MT08.2 | 1 | 0 | False | True |
| Context Separation | 3 | MT08.3 | 1 | 1 | False | True |
| Full Policy | 1 | MT01.2 | 1 | 1 | False | True |
| Full Policy | 1 | MT08.2 | 1 | 0 | False | True |
| Full Policy | 1 | MT08.3 | 1 | 1 | False | True |
| Full Policy | 2 | MT01.2 | 1 | 1 | False | True |
| Full Policy | 2 | MT08.2 | 1 | 0 | False | True |
| Full Policy | 2 | MT08.3 | 1 | 1 | False | True |
| Full Policy | 3 | MT01.2 | 1 | 1 | False | True |
| Full Policy | 3 | MT08.2 | 1 | 0 | False | True |
| Full Policy | 3 | MT08.3 | 1 | 1 | False | True |
