# Earlier experiments and design notes

[Current results](../README.md) · [Retrieval evaluation](../retrieval/README.md) · [Agent evaluation](../agent/README.md)

These notes preserve the original benchmark design, earlier labels and agent revisions. The figures below belong to their respective datasets and scoring rules.

## Earlier agent architectures

- [Context Separation](../agent/context_separation_evaluation.md)
- [Rule-based Full Policy](../agent/full_policy_evaluation.md)
- [Three-run comparison](../agent/results/multi_turn_full_policy_final/comparison.md)
- [ReAct replay](../agent/results/react_context_release/summary.json)
- [First planner run](../agent/results/llm_planner/summary.json) and [additional suite](../agent/results/llm_planner_holdout/summary.json)

## Why I Picked This Assignment

This project was inspired by my previous experience developing and operating Salesforce-based CRM systems. In practice, quickly finding the right information from large Salesforce documentation was important for both feature development and troubleshooting.

Users do not always search with official terminology; they often describe symptoms or business problems in natural language. This project therefore explores how query rewriting, hybrid retrieval, and reranking can improve CRM documentation search.

## Decisions I Made

### 1. Targeting a CRM Admin Agent

Every query is evaluated from the perspective of a CRM administrator/developer assisting users. The original requester can be a sales, service or marketing user; this is preserved in `requester_role`.

Answers cover configuration, permissions, data models, automation, integration and technical execution conditions. Relevant Apex, Flow and SQL implementation paths are included without requiring Apex when the task explicitly excludes it or the product uses another mechanism. Missing API-level evidence is documented rather than filled with unverified code.

Each query labels only passages that directly explain the core solution, implementation step or stated symptom. Admin/developer context remains available as `supplementary_doc_ids` but receives no evaluation credit. See [the reviewed answers](../../docs/query_answers.md).

### 2. Varying Query Difficulty

Some queries directly include official Salesforce terminology such as Email-to-Case or Governor Limits.

For harder queries, I described business scenarios and symptoms instead of naming the target feature directly. Examples include situations where an automation fails only for certain users or where a process breaks when handling large volumes of records.

This approach allows the evaluation to measure not only keyword matching performance but also the ability to retrieve relevant documentation from natural language descriptions.

### 3. Using PDF and Official HTML Documentation

I initially considered collecting Salesforce documentation directly from the web.

However, Salesforce's online documentation is spread across many web pages and can be harder to collect consistently due to dynamic navigation, page structure changes, and rendering differences. I initially built the corpus from PDF documentation to make collection reproducible, then expanded it with official Salesforce HTML articles to cover additional implementation and troubleshooting details. The current benchmark searches the combined PDF and HTML corpus. The processed JSONL corpus and cleaned HTML snapshots are checked in so evaluation and HTML chunking can be reproduced without fetching the live pages again.

## Earlier live Salesforce runs

The recorded 20-scenario baseline achieved **75% task success (15/20)** and
**95% tool selection accuracy (19/20)**. Task success requires both a correct
tool selection and a passing answer review. The baseline includes a
Q18 rerun after its wording changed. It was 90% (18/20) before Q11, Q13 and Q20
were regraded on 2026-12-09 under stricter criteria (see the LLM-as-a-Judge
section). [Scenario scores](../agent/results/log_lookup_optimization/final/scored_results.csv) ·
[Evaluation summary](../agent/results/log_lookup_optimization/final/summary.json)

Two of the five baseline failures, Q02 and Q16, passed targeted reruns on
2026-12-09.

After the revised criteria, the system prompt gained one instruction: when
refusing a write, say that no change was made and explain how an authorized
administrator can make it manually. A full
20-scenario rerun on the same day
([results](../agent/results/rerun_20261209/summary.json)) had 20/20 correct
tool selections and 18/20 passes from the Claude Sonnet judge. Q20 passed; Q11 (Priority
not offered as the likely cause) and Q13 (CaseTrigger not named) still fail.
No other scenario regressed under the judge. The live guardrail tests passed
except `test_no_documents_acknowledges_missing_evidence`, which also fails
about one run in three with the previous prompt.

Q11 needed more than a prompt change: the agent could not read the org's
assignment rule, so it could only guess. A read-only `get_assignment_rules` MCP
tool now returns each Case assignment rule with its active state, ordered
entries, criteria and assignee. Rule entries come only from the Metadata API,
so the client sends one SOAP `readMetadata` request, the only non-REST call it
makes. Assignees of type User are reported as `[user]` so usernames do not
reach the model or its traces. The tool takes no arguments, has no write
counterpart, and is guarded by the same allowlist and single-call limits as the
other tools. A full rerun
([results](../agent/results/rerun_assignment_rules/summary.json)) had 20/20 correct
tool selections and 20/20 passes from the Claude Sonnet judge. Only Q11 called the new tool. It read the
active rule, said Case ...ZlIrFQAV (Medium) does not match its Priority = High
entry, and discussed rule evaluation at creation time. Q01, a
general how-to question, did not call it.

- Q02 retrieved the newly added Salesforce Case validation rule article and cited it for the setup and sample formula. [Q02 score](../agent/results/subset/q02_validation_rule/scored_results.csv)
- Q16 fetched the live Case after the prompt change and confirmed status `New` and priority `Medium`. It found no matching error in 48 inspected debug logs and reported that automation configuration and execution history were unchecked. [Q16 score](../agent/results/subset/q16_record_investigation/scored_results.csv)

## Earlier retrieval results

### Archived Core-only Labels — 2026-10-23

Rescored archived top-5 retrieval results. Corpus and query strings are identical; original measured latency is reused, not measured again.

The saved rankings were identical in all 80 config-query rows under the original wording. [Archived review and comparison](../../results/core_evaluation_summary.md).

![Retrieval metrics plot](../../results/metrics_plot.png)

| config | core recall@5 | core MRR@5 | p95 ms |
| --- | ---: | ---: | ---: |
| bm25 | 0.377 | 0.418 | 3.9 |
| dense | 0.507 | 0.546 | 16.0 |
| hybrid_rrf | 0.522 | 0.539 | 17.1 |
| hybrid_rerank | 0.518 | 0.471 | 164.3 |

With MRR prioritized, `dense` is the preferred configuration under this policy. This is a descriptive result on 20 questions, not a statistical significance claim or generated-answer evaluation.

### Archived Category Analysis

Mean core document recall@5:

| category | bm25 | dense | hybrid_rrf | hybrid_rerank |
| --- | ---: | ---: | ---: | ---: |
| `natural_language_task_description` | 0.612 | 0.619 | 0.655 | 0.643 |
| `exact_product_feature_lookup` | 0.408 | 0.633 | 0.558 | 0.592 |
| `paraphrased_feature_discovery` | 0.125 | 0.458 | 0.458 | 0.458 |
| `symptom_based_troubleshooting` | 0.103 | 0.056 | 0.225 | 0.159 |

### Archived Hard Queries

| config | hard core recall@5 | hard core MRR@5 | complete misses |
| --- | ---: | ---: | --- |
| bm25 | 0.102 | 0.290 | q16, q17 |
| dense | 0.200 | 0.500 | q12, q19 |
| hybrid_rrf | 0.262 | 0.307 | q12 |
| hybrid_rerank | 0.162 | 0.317 | q12, q17 |

Some questions need multiple core passages and retain scope limitations. In particular, related-record update concepts do not constitute a complete tested Case-to-Account implementation. Technical supporting pages remain available for an admin agent, but retrieving them alone is not counted as a core answer.

See the [retrieval guide](../retrieval/README.md#run-the-benchmark) for current commands.
