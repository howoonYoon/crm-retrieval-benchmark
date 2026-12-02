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
optional, and forbidden lists. Fresh logs and other live preconditions still
need independent verification before judging answer accuracy. Answer grading
is a separate step using the rubric in `agent/judge_prompt.txt`.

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
