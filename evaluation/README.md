# Evaluation

## 01. Evaluation overview

Can the assistant find relevant documentation, investigate the right Salesforce records and explain its answer with current evidence?

| Key result | Measurement | Scope |
| --- | --- | --- |
| **95%** | [Strict scenario success](agent/results/llm_planner_review/summary.json) | 19 of 20 multi-turn scenarios |
| **97.6%** | [Answer correctness](agent/results/llm_planner_review/scored_results.csv) | 41 of 42 turns in the main replay |
| **0.657** | [Hybrid RRF Recall@5](retrieval/results/metrics.csv) | 31.8 ms P95 retrieval latency |
| **κ = 0.83** | [Claude–human agreement](agent/judge_validation.md) | 53 single-turn answers with revised labels |
| **8.0 s** | [Apex log lookup](agent/results/log_lookup_optimization/final/comparison.json) | Q15 previously hit the 60-second tool timeout |
| **50 users** | [Short load test](performance/results/extended/comparison.json) | 0 failures in 333 requests during a 30-second stage |

The first two results describe the current planner. Retrieval, judge validation, live Salesforce optimisation and load testing were separate experiments with different inputs and environments.

## 02. Retrieval evaluation

Four configurations used the same 20 labelled Salesforce questions. Recall@5 measures how many relevant passages appear in the top five. MRR@5 rewards placing the first relevant passage near the top.

| Configuration | Recall@5 | MRR@5 | P95 latency |
| --- | ---: | ---: | ---: |
| BM25 | 0.487 | 0.539 | 12.3 ms |
| Dense | 0.594 | 0.604 | 138.9 ms |
| **Hybrid RRF** | **0.657** | **0.679** | **31.8 ms** |
| Hybrid + CrossEncoder | 0.565 | 0.600 | 258.8 ms |

These [recorded scores](retrieval/results/metrics.csv) used **594 chunks**. The current corpus contains **600** after adding a Case validation article.

**Decision.** Hybrid RRF ranked highest on both quality measures among these four configurations. CrossEncoder reranking added latency and lowered recall. In a separate experiment, query decomposition raised P95 from 115 ms to 2.3 s while Recall@5 fell from 0.657 to 0.644.

[Retrieval experiments](retrieval/README.md) · [Per-query results](retrieval/results/per_query_results.csv)

## 03. Agent evaluation

### LLM planner evaluation

The agent used live model calls and replayed Salesforce responses. Each suite ran once after earlier results had been reviewed. The additional suite is a regression check on previously reviewed examples.

| Suite | Strict scenarios | Correct answers | Planned reads accounted for | Turn P95 |
| --- | ---: | ---: | ---: | ---: |
| [Main](agent/results/llm_planner_review/summary.json) | 19/20 | 41/42 | [38/38](agent/results/llm_planner_review/execution_audit.json) | 6.87 s |
| [Additional](agent/results/llm_planner_holdout_review/summary.json) | 4/5 | 10/12 | [9/9](agent/results/llm_planner_holdout_review/execution_audit.json) | 8.09 s |

A scenario passes only when every turn meets both the tool requirements and the answer rubric. GPT-5.4 graded the answers. Python checked tool names, arguments and outcomes.

**What the audit missed.** All 47 planned reads had matching outcomes, including two injected timeouts. The planner can still omit a necessary read. In MT01 it reused an earlier empty search and missed a new error, resulting in **1 stale answer across 13 eligible turns**.

[Agent evaluation](agent/README.md) · [Failure analysis](agent/failure_analysis.md) · [Scoring rubric](agent/multi_turn_rubric.md)

## 04. LLM-as-a-Judge validation

A separate single-turn study compared automated verdicts with manual labels. The original test split was set aside while the rubric was developed. Later comparisons reused the full set and revised four labels.

| Judge and sample | Agreement | Cohen’s κ |
| --- | ---: | ---: |
| [GPT, original held-out test](agent/results/judge_agreement/rubric_v3/summary.json) · 20 answers | 85% | 0.50 |
| [Claude, original labels](agent/results/judge_agreement/before_relabel/judge_comparison.json) · 53 answers | 91% | 0.74 |
| [Claude, revised labels](agent/results/judge_agreement/judge_comparison.json) · 53 answers | 93% | 0.83 |

The original test included only two manual failures. Its κ estimate has a wide confidence interval. The revised-label figures describe agreement on reviewed answers and do not validate the multi-turn judge.

[Rubric changes, label review and cross-model comparison](agent/judge_validation.md)

## 05. Performance evaluation

| Experiment | Environment | Result |
| --- | --- | --- |
| [Parallel log reads and HTTP connection reuse](agent/results/log_lookup_optimization/final/comparison.json) | Live Salesforce test org, cache disabled | Tool timeouts fell from 4 to 0 across 20 questions |
| [Warm log cache](agent/results/log_lookup_optimization/final/cache_comparison.json) | Live Salesforce and local Redis, Q15 | 8.0 s to 2.5 s, with log-body requests falling from 65 to 0 |
| [Locust load test](performance/results/extended/comparison.json) | Mock Salesforce, live OpenAI calls and Redis | 10.42 requests/s and 5.4 s P95 at 50 concurrent users |

Each load level ran for 30 seconds. These measurements cover short bursts of new chat sessions. Sustained capacity and live Salesforce throughput remain untested by this workload.

[Performance measurements and test setup](performance/README.md)

## 06. Reliability and safety

- [Guardrail tests](agent/results/guardrail_results.json) covered unsupported writes, missing evidence, tool errors and instructions embedded in documents or debug logs.
- [Redis integration tests](performance/results/redis_session_isolation.json) checked that two Case conversations stayed separate across a backend restart.
- [Execution checks](agent/audit_execution.py) distinguish evidence, empty results and timeouts. Across both replay suites, 40 planned reads returned evidence, five returned no matches and two timed out.

[Guardrail methodology](agent/README.md#guardrail-verification) · [Session isolation](performance/README.md#session-isolation)

## 07. Reproduction

Run from the repository root. Each guide lists its dependencies, input data and commands.

```sh
python -m pip install -r requirements.txt
```

| Goal | Guide | External calls |
| --- | --- | --- |
| Benchmark the current corpus | [Retrieval](retrieval/README.md#run-the-benchmark) | Model downloads on first use |
| Replay and audit both suites | [Multi-turn evaluation](agent/README.md#reproduce-the-multi-turn-evaluation) | Live OpenAI calls, simulated Salesforce |
| Investigate Cases in a test org | [Live agent evaluation](agent/README.md#live-salesforce-evaluation) | OpenAI and Salesforce |
| Compare judges with manual labels | [Judge validation](agent/judge_validation.md#run-the-single-turn-judge) | Configured model provider for new grades |
| Run Locust | [Load test](performance/README.md#chat-load-test) | Live OpenAI calls, mock Salesforce |

[Earlier experiments and design notes](archive/earlier_experiments.md) · [Service architecture](../docs/service_architecture.md)
