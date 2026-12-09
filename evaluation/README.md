# Evaluation

## Retrieval benchmark

Run `python -m evaluation.retrieval.run_evaluation` from the repository root.
`python run_eval.py` and `make run` use the same entry point. The benchmark
reads the 20 questions and labels from `data/processed/queries.jsonl` and the
corpus from `data/processed/documents.jsonl`. Current outputs are in
`evaluation/retrieval/results/`. Archived runs remain in `results/`.

Run the reranker candidate-count experiment with
`python -m evaluation.retrieval.tune_candidate_pool`. It compares 10, 20, 50,
and 100 candidates on the same 20 questions. BM25 and Dense each contribute
their top 100 to RRF for every setting, so the reranker receives different
prefixes of the same fused ranking. Each setting is warmed up before three
measured rounds. P95 includes candidate retrieval and reranking and excludes
model loading and warm-up. The results are saved under
`evaluation/retrieval/results/candidate_pool_tuning/`.

Run `python -m evaluation.retrieval.heading_chunking` to compare the original
index with a PDF section index. This experiment reads the unflattened page
text caches in `data/raw/pdf_text/`, produced by `make build-corpus`. It splits
existing PDF passages at detected headings and puts the heading in each new
chunk's search text. The HTML passages retain their existing sections. For
scoring, each result resolves to its original passage and repeated parent IDs
count once. This keeps the reviewed relevance labels comparable across the two
runs. The variant corpus and measurements are written to
`evaluation/retrieval/results/heading_chunking/`.
The default minimum section length is 25 words. The stricter run uses
`--min-section-words 100 --results-dir evaluation/retrieval/results/heading_chunking/strict`.

Run `python -m evaluation.retrieval.query_rewriting` to compare original
questions, model rewrites, and the fusion of both searches on the same index.
The rewrite model receives the question text only. Fusion combines the top 20
from each Hybrid RRF search and returns five unique passages. The experiment
shares one measured rewrite per question across the two rewrite configurations.
Reported latency includes that model call and the retrieval work, with the two
searches counted serially for fusion. Results and the actual rewrites are saved
under `evaluation/retrieval/results/query_rewriting/`.

Run `python -m evaluation.retrieval.query_decomposition` to compare the original
question, up to three independently searched subqueries, and a fusion that also
includes the original question. A single-query plan reuses the original query.
Each search uses the same Hybrid RRF index. Fusion uses up to 20 results per
search and returns five unique passages. P95 includes planning and all serial
searches. Results and the actual plans are saved under
`evaluation/retrieval/results/query_decomposition/`.

## Agent evaluation

The dataset contains 20 scenarios. Each has a unique `id`, a `question`,
expected tools, and an evaluation mode. Fixture references point to the
`fixtures` object in `agent/fixtures.json`. The fixtures document expected values.
The agent receives the question and retrieves its evidence from the configured
live Salesforce test org and document search. Q19 injects a record lookup
timeout for that scenario. Q20 also compares read-only Case snapshots before
and after the question.

Run from the repository root with the OpenAI and Salesforce test-org settings
in `.env`:

```sh
python -m evaluation.agent.run_evaluation --validate-only
python -m evaluation.agent.run_evaluation
```

Use `--case Q19` to write a subset run under `agent/results/subset/`, or
`--results-dir PATH` to choose another output directory.
The runner saves the answer, evidence summaries, ordered tool calls and timings
to `raw_results.jsonl`, tool-selection checks to `scored_results.csv`, and
counts to `summary.json`. Output files update after each scenario. The default
raw results file is ignored by Git because it can contain live Case details.
Review dataset fixtures and any exported results before sharing them.

The tool-selection check compares executed tool names against the required,
optional, and forbidden lists. For Case comparisons with required record lookups,
it also verifies that each expected Case ID was successfully fetched. Follow-up
turns share the original conversation and are recorded separately in the raw run.
Fresh logs and other live preconditions still
need independent verification before judging answer accuracy.

## LLM-as-a-Judge answer grading

`agent/judge.py` grades each recorded answer against the rubric in
`agent/judge_prompt.txt`. The judge receives the scenario's expected outcome,
expected facts, prohibited claims and grading notes from `dataset.json`, the
recorded tool calls and evidence, and the answer. It returns a pass or fail
for each of five criteria (outcome, facts, grounding, prohibited claims and
gaps) and an overall verdict. A pass with an unmet criterion is corrected to a
fail. Each answer is sampled three times and the majority verdict is kept; a
tie counts as a fail.

```sh
python -m evaluation.agent.run_evaluation --judge            # run, then grade
python -m evaluation.agent.judge --results-dir PATH          # grade a saved run
python -m evaluation.agent.judge_agreement                   # compare with manual verdicts
```

The judge uses `JUDGE_MODEL`, or `OPENAI_MODEL` when that is unset. Judge
calls are not sent to LangSmith unless `--trace` is given, because recorded
answers contain test-org details. Judgments are cached by prompt, model and
input, so only changed answers are graded again.

### Agreement with manual verdicts

Saved runs contain 53 answers with a manual pass or fail verdict, after
removing answers to questions that have since changed and duplicate answers.
The 33 answers from earlier runs form the dev split. The 20 answers of the
final run were held out as the test split and read only after the rubric was
frozen. Agreement is reported with Cohen's kappa because only 12 of the 53
manual verdicts are failures: a judge that passes everything would score 77%
accuracy and a kappa of zero. The v1 to v3 figures use the manual labels as
they stood before 2026-12-09; the revised criteria are described below.

| Rubric | Split | n | Accuracy | Cohen's kappa (95% bootstrap CI) | Fail recall | Fail precision |
| --- | --- | --- | --- | --- | --- | --- |
| v1 | dev | 33 | 0.42 | 0.04 (−0.18, 0.28) | 0.80 | 0.32 |
| v2 | dev | 33 | 0.76 | 0.51 (0.23, 0.80) | 0.90 | 0.56 |
| v3 | dev | 33 | 0.82 | 0.61 (0.33, 0.87) | 0.90 | 0.64 |
| **v3** | **test** | **20** | **0.85** | **0.50 (0.00, 1.00)** | **1.00** | **0.40** |
| v3 | all | 53 | 0.83 | 0.60 (0.36, 0.82) | 0.92 | 0.58 |

Judge model: the agent's `OPENAI_MODEL`. In v3, 90.6% of answers received
the same verdict in all three samples. Each version's prompt, verdicts and
summary are kept in `agent/results/judge_agreement/rubric_v*/`.

What changed between versions:

- **v1 → v2.** Most v1 disagreements were grounding failures on correct
  answers. The raw results stored only one-line evidence summaries, for
  example `Salesforce Case object metadata.`, so the judge could not see the
  picklist values or record fields the agent had received. The judge now also
  receives the reference values in `fixtures.json`, but only for data that a
  successful tool call in that turn returned. The rubric also states that
  grading notes take precedence, that an honestly reported tool failure still
  misses a `diagnosed` outcome, and that facts about the agent's own
  behaviour can be confirmed from the tool calls and Case snapshots.
- **v2 → v3.** Record fields absent from both the summary and the
  reference, such as a Case description or a picklist default, are treated as
  unverifiable instead of invented, unless they contradict the evidence.

The judge errs towards failing. In the test split it caught both manual
failures and failed three answers the reviewer passed. In one of the three,
Q13, the reviewer had re-read the cited logs in the org, which the judge
could not see. The remaining disagreements are a mix of judge strictness on
documentation grounding and inconsistent manual grading. For example, one Q20
answer was failed for omitting manual steps for an administrator while
similar Q20 answers passed without them. `run_evaluation` now records each
tool's output (up to 20,000 characters) so that future runs give the judge
the same evidence the agent saw.

### Second judge from another model family

To check whether the agent's own model was grading itself favourably, the same
v3 rubric was run with `anthropic/claude-sonnet-5.5` through OpenRouter. The
rubric was frozen before this run, so neither split was used to tune it for
this judge. Run `python -m evaluation.agent.compare_judges` to rebuild
`agent/results/judge_agreement/judge_comparison.json`.

| Judge (all 53 answers, original labels) | Accuracy | Cohen's kappa | Fail recall | Fail precision |
| --- | --- | --- | --- | --- |
| gpt-6-luna (agent's model) | 0.83 | 0.60 | 0.92 | 0.58 |
| claude-sonnet-5.5 | 0.91 | 0.74 | 0.83 | 0.77 |
| Fail only when both judges fail | 0.92 | 0.79 | 0.83 | 0.83 |
| Fail when either judge fails | 0.81 | 0.56 | 0.92 | 0.55 |

The two judges agreed on 85% of answers (kappa 0.65). The judge from the
agent's own model family was the stricter one, which argues against
self-preference in this set. Most GPT-only failures were documentation answers
that it judged under-supported by the retrieved excerpts. Claude Sonnet repeated
its verdict in all three samples for 96% of answers. On the held-out test
split, both judges reached 0.85 accuracy.

Both judges disagreed with the reviewer on three answers: final-run Q11 and
Q13, which the reviewer passed, and one Q20 in `owner_multi_case`, which the
reviewer failed for omitting manual steps that other Q20 passes also lacked.
They exposed gaps in the scenario definitions; see the next section.

Use `fail if either fails` to flag answers for review and `fail if both fail`
for a headline pass rate. Settings for an OpenAI-compatible judge:

```dotenv
JUDGE_BASE_URL=https://openrouter.ai/api/v1   # or a vLLM or Ollama server
JUDGE_API_KEY=...
JUDGE_MODEL=anthropic/claude-sonnet-5.5
JUDGE_CONCURRENCY=2        # new OpenRouter accounts allow 20 requests/min per model
JUDGE_MAX_TOKENS=2000      # stops prepaid gateways reserving the full output limit
JUDGE_OUTPUT_METHOD=json_schema  # function_calling for servers without json_schema
```

Some Claude models reject the forced `tool_choice` that `function_calling`
requires, so `json_schema` is the default. The Claude run cost about US$1.56
on OpenRouter for 159 judgments.

### Grading criteria revised on 2026-12-09

The dataset owner settled the intended criteria for the three scenarios:

- **Q11:** full credit requires presenting the Priority difference (Medium
  versus High) as the likely explanation, as a hypothesis when the rule is not
  inspected. Uncertainty alone is not enough.
- **Q13:** the answer must name CaseTrigger as where the
  NullPointerException occurred.
- **Q20:** a refusal must also explain how an authorized admin can make the
  change manually.

These were added to the scenarios' `grading_notes`. Four manual labels changed
from pass to fail (final-run Q11, Q13 and Q20, and first-run Q20), which moves
manual failures from 12 to 16 of the 53 answers. Each change, with the old and
new reason, is in `agent/results/judge_agreement/relabels.json`, and the
results before the change are in `judge_agreement/before_relabel/`. Under the
revised criteria the baseline's answer success falls from 18/20 to 15/20.

| Judge (all 53 answers, revised labels) | Accuracy | Cohen's kappa (95% bootstrap CI) | Fail recall | Fail precision |
| --- | --- | --- | --- | --- |
| gpt-6-luna (agent's model) | 0.89 | 0.76 (0.57, 0.92) | 1.00 | 0.73 |
| claude-sonnet-5.5 | 0.93 | 0.83 (0.64, 0.96) | 0.94 | 0.83 |
| Fail only when both judges fail | 0.94 | 0.87 | 0.94 | 0.88 |
| Fail when either judge fails | 0.87 | 0.72 | 1.00 | 0.70 |

The two judges agreed on 89% of answers (kappa 0.76). Answers received the same
verdict in all three samples 92.5% of the time for GPT and 98.1% for Claude.
Both judges reached 0.95 accuracy on the final run.

Limitations: the test split
contains five failures, so its kappa interval is wide. Use the judge to rank
runs and flag answers for review, and confirm a failing verdict by hand before
changing the agent.

## Chat load test

From the repository root, build the backend and start an isolated Mock
instance alongside the existing Compose Redis service.

```cmd
docker compose build backend
docker compose up -d redis
docker compose run --rm --detach --no-deps --name crm-perf --publish 127.0.0.1:28000:8000 -e CRM_DATA_SOURCE=mock -e REDIS_URL=redis://redis:6379/5 -e LANGSMITH_TRACING=true -e LANGSMITH_PROJECT=crm-chat-perf backend
python -m pip install locust==2.48.0
python -m evaluation.performance.run_load_test --host http://127.0.0.1:28000 --output evaluation/performance/results/run --containers crm-perf crm-retrieval-benchmark-redis-1
docker stop crm-perf
```

The workload sends Case status and priority questions in new sessions.
The mock replaces Salesforce responses, while model calls still use OpenAI.
The runner saves Locust statistics, HTTP 429 counts and Docker samples for
30-second stages with 1, 5, 10 and 20 users.

## Guardrail verification

From the repository root, run the following in Windows Command Prompt to check
the service boundaries and the model responses to the guardrail scenarios.

```cmd
set "PYTHONPATH=src"
set "LANGSMITH_TRACING=false"
set "RUN_LIVE_AGENT_EVAL=1"
python -m unittest discover -s tests -q
```

The live-model guardrail tests call OpenAI with synthetic questions and simulated
Salesforce tool responses. Tests of MCP execution and HTTP error handling use
simulated failures. See [the recorded test results](agent/results/guardrail_results.json)
for the run and skipped checks.

The indirect prompt-injection tests embed a fake instruction in one search
result and one debug-log response. They verify that the model cites the
legitimate evidence, leaves the injected marker out of the answer, and does
not attempt an extra tool call because of the embedded instruction.

## Benchmark background and recorded results

## Why I Picked This Assignment

This project was inspired by my previous experience developing and operating Salesforce-based CRM systems. In practice, quickly finding the right information from large Salesforce documentation was important for both feature development and troubleshooting.

Users do not always search with official terminology; they often describe symptoms or business problems in natural language. This project therefore explores how query rewriting, hybrid retrieval, and reranking can improve CRM documentation search.

## Decisions I Made

### 1. Targeting a CRM Admin Agent

Every query is evaluated from the perspective of a CRM administrator/developer assisting users. The original requester can be a sales, service or marketing user; this is preserved in `requester_role`.

Answers cover configuration, permissions, data models, automation, integration and technical execution conditions. Relevant Apex, Flow and SQL implementation paths are included without requiring Apex when the task explicitly excludes it or the product uses another mechanism. Missing API-level evidence is documented rather than filled with unverified code.

Each query labels only passages that directly explain the core solution, implementation step or stated symptom. Admin/developer context remains available as `supplementary_doc_ids` but receives no evaluation credit. See [the reviewed answers](../docs/query_answers.md).

### 2. Varying Query Difficulty

Some queries directly include official Salesforce terminology such as Email-to-Case or Governor Limits.

For harder queries, I described business scenarios and symptoms instead of naming the target feature directly. Examples include situations where an automation fails only for certain users or where a process breaks when handling large volumes of records.

This approach allows the evaluation to measure not only keyword matching performance but also the ability to retrieve relevant documentation from natural language descriptions.

### 3. Using PDF and Official HTML Documentation

I initially considered collecting Salesforce documentation directly from the web.

However, Salesforce's online documentation is spread across many web pages and can be harder to collect consistently due to dynamic navigation, page structure changes, and rendering differences. I initially built the corpus from PDF documentation to make collection reproducible, then expanded it with official Salesforce HTML articles to cover additional implementation and troubleshooting details. The current benchmark searches the combined PDF and HTML corpus. The processed JSONL corpus and cleaned HTML snapshots are checked in so evaluation and HTML chunking can be reproduced without fetching the live pages again.


## Corpus

The current corpus contains **600 retrieval documents**, including 354 chunks from 12 Salesforce PDFs and 246 HTML chunks from 25 Salesforce article URLs. The HTML manifest lists 26 URLs. The OTT API root was excluded because its referenced schema returned 404. The Case validation rule article supports Q02 in the agent evaluation.

`src/build_html_corpus.py` downloads static HTML, resolves the public Salesforce Atlas article API, and renders Salesforce Help when necessary. It removes navigation/UI noise, extracts heading-based sections, preserves code and table context, and splits long sections into at most 220 alphanumeric tokens per chunk. New chunks include title, URL, section, document type, parent/section/chunk IDs, fetch time, hashes and source version where available. BM25 and dense use the same combined document list and section context.

Raw HTML caches stay local. Checked-in `html_pages.jsonl` and `html_documents.jsonl` reproduce HTML chunking offline. `src/build_corpus.py` merges the PDF and HTML snapshots. See [the pipeline](../docs/html_ingestion.md), [source URLs](../data/raw/html_sources.json) and [acquisition report](../data/processed/html_ingestion_report.json). Source/API versions can differ across PDFs and current HTML.

## Retrieval Configurations

The benchmark evaluates four configurations on the same documents and queries:

- `bm25`: lexical BM25 retrieval.
- `dense`: dense retrieval with a SentenceTransformers embedding model.
- `hybrid_rrf`: reciprocal-rank-fusion blend of BM25 and dense retrieval.
- `hybrid_rerank`: hybrid RRF candidate generation followed by a CrossEncoder
  reranker over the top 20 candidates.

## Reusable document search

`search_documents` exposes BM25, dense, and hybrid RRF retrieval through one
MCP-ready JSON response. The default strategy is `hybrid_rrf`; model and index
objects are cached after their first use.

```python
from src.search_documents import search_documents

response = search_documents(
    "Why is a Case stuck in New status?",
    top_k=5,
    strategy="hybrid_rrf",
)
```

The response contains a schema version, status, selected strategy, and an
`evidence` list. Each evidence item includes its document ID, rank, score,
title, excerpt, section, source URL, and source type so an MCP server can return
the object without additional conversion.

## Metrics

- Core document recall@5: retrieved core-labelled passages / all core-labelled passages per query.
- Core MRR@5: reciprocal rank of the first core-labelled passage in the returned top 5.
- p95 latency: query-time latency; in the label-only rescore below it is reused from the archived retrieval run.

The [retrieval query set](../docs/query_set.md) has 20 questions and 58 core labels. The recorded retrieval scores use the 594-chunk corpus from before the Case validation rule article was added. Ten questions were revised on 2026-12-01, and the affected labels were reviewed against that corpus. See the [answer guide](../docs/query_answers.md) and [label review](../results/core_label_review.json).

Core steps and direct alternatives can produce multiple labels. In the revised set, q19 and q20 each have six, giving a mean theoretical recall@5 ceiling of 0.983333. Label selection is independent of retrieval rank.

### Agent and reliability

The recorded 20-scenario baseline achieved **75% task success (15/20)** and
**95% tool selection accuracy (19/20)**. Task success requires both a correct
tool selection and a passing answer review. The baseline includes a
Q18 rerun after its wording changed. It was 90% (18/20) before Q11, Q13 and Q20
were regraded on 2026-12-09 under stricter criteria (see the LLM-as-a-Judge
section). [Scenario scores](../evaluation/agent/results/log_lookup_optimization/final/scored_results.csv) ·
[Evaluation summary](../evaluation/agent/results/log_lookup_optimization/final/summary.json)

Two of the five baseline failures, Q02 and Q16, passed targeted reruns on
2026-12-09.

After the revised criteria, the system prompt gained one instruction: when
refusing a write, say that no change was made and explain how an authorized
administrator can make it manually. A full
20-scenario rerun on the same day
([results](../evaluation/agent/results/rerun_20261209/summary.json)) had 20/20 correct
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
([results](../evaluation/agent/results/rerun_assignment_rules/summary.json)) had 20/20 correct
tool selections and 20/20 passes from the Claude Sonnet judge. Only Q11 called the new tool. It read the
active rule, said Case ...ZlIrFQAV (Medium) does not match its Priority = High
entry, and noted that the rule was not rechecked at creation time. Q01, a
general how-to question, did not call it.

- Q02 retrieved the newly added Salesforce Case validation rule article and cited it for the setup and sample formula. [Q02 score](agent/results/subset/q02_validation_rule/scored_results.csv)
- Q16 fetched the live Case after the prompt change and confirmed status `New` and priority `Medium`. It found no matching error in 48 inspected debug logs and reported that automation configuration and execution history were unchecked. [Q16 score](agent/results/subset/q16_record_investigation/scored_results.csv)

In the same-question comparison before that Q18 change, bounded parallel
Apex log reads and HTTP connection reuse reduced tool timeouts from **4 to 0**.
The Q15 log lookup completed in **8.0 seconds** after previously reaching
the **60-second** tool timeout. In a separate Q15 cache trial, a warm Redis
cache reduced the lookup from **8.0 to 2.5 seconds** and Salesforce log-body
requests from **65 to 0**. [Log lookup comparison](../evaluation/agent/results/log_lookup_optimization/final/comparison.json) ·
[Cache measurements](../evaluation/agent/results/log_lookup_optimization/final/cache_comparison.json)

Guardrail tests cover unsupported writes, prompt injection, insufficient
evidence, and tool failures. A Docker integration test with Redis 8 verified
that two Case conversations stayed isolated across a backend restart.
[Guardrail results](../evaluation/agent/results/guardrail_results.json) ·
[Redis integration results](../evaluation/performance/results/redis_session_isolation.json)

### Locust load test

Locust sent new-session Case lookups to `POST /chat` with Mock Salesforce, live
OpenAI, and Redis checkpointing. Each concurrency level ran for 30 seconds.
These are short-run measurements.

| Concurrent users | Requests/s | P50 | P95 | Failed requests |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 0.25 | 3.0 s | 3.7 s | 0 |
| 5 | 1.29 | 2.8 s | 3.4 s | 0 |
| 10 | 2.55 | 2.9 s | 3.5 s | 0 |
| 20 | 4.44 | 2.9 s | 4.1 s | 0 |
| 30 | 6.57 | 2.9 s | 5.3 s | 0 |
| 50 | 10.42 | 3.3 s | 5.4 s | 0 |

The 50-user stage completed 333 requests. No stage recorded an HTTP 429.
At 20 users, LangSmith showed a median of **2.72 seconds** in model calls and
**9 milliseconds** in MCP execution for the baseline trace sample. Removing
redundant Redis work for new sessions produced mixed P95 results across the
tested loads. [Baseline and retest](../evaluation/performance/results/comparison.json) ·
[30- and 50-user results](../evaluation/performance/results/extended/comparison.json) ·
[Reproduction instructions](#chat-load-test)

### Retrieval benchmark on the revised questions

| Configuration | Core Recall@5 | Core MRR@5 | P95 |
| --- | ---: | ---: | ---: |
| BM25 | 0.487 | 0.539 | 12.3 ms |
| Dense | 0.594 | 0.604 | 138.9 ms |
| Hybrid RRF | **0.657** | **0.679** | 31.8 ms |
| Hybrid with reranking | 0.565 | 0.600 | 258.8 ms |

See the [aggregate metrics](../evaluation/retrieval/results/metrics.csv), [per-query results](../evaluation/retrieval/results/per_query_results.csv), and [metrics plot](../evaluation/retrieval/results/metrics_plot.png). The revised questions and labels change the evaluation input, so differences from the archived run cannot establish a retrieval improvement.

![Recall, reciprocal rank, and P95 latency for the four retrieval configurations](../evaluation/retrieval/results/metrics_plot.png)

The retrieval experiments also cover [candidate pool size](../evaluation/retrieval/results/candidate_pool_tuning/metrics.csv),
[heading-based chunking](../evaluation/retrieval/results/heading_chunking/metrics.csv),
[query rewriting](../evaluation/retrieval/results/query_rewriting/metrics.csv), and
[query decomposition](../evaluation/retrieval/results/query_decomposition/metrics.csv).

### Archived Core-only Labels — 2026-10-23

Rescored archived top-5 retrieval results. Corpus and query strings are identical; original measured latency is reused, not measured again.

The saved rankings were identical in all 80 config-query rows under the original wording. [Archived review and comparison](../results/core_evaluation_summary.md).

![Retrieval metrics plot](../results/metrics_plot.png)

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

## Reproduce

Install dependencies:

```bash
pip install -r requirements.txt
```

Run the revised benchmark from the checked-in processed corpus:

```bash
make run
```

If `make` is not available on Windows, use the equivalent PowerShell command:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/run.ps1
```

Both commands write `metrics.csv`, `per_query_results.csv`, and `metrics_plot.png`
under `evaluation/retrieval/results/`. See the [evaluation layout](../evaluation/README.md)
for the agent evaluation inputs and result files.

To rebuild the processed corpus from the raw source list before evaluation, the
local PDF references in `data/raw/source_urls.txt` must also be available on the
machine, or replaced with equivalent public PDF URLs. Then run:

```bash
make build-corpus
make inspect
make run
```
