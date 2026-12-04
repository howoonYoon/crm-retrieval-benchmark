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
need independent verification before judging answer accuracy. Answer grading
is a separate step using the rubric in `agent/judge_prompt.txt`.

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
