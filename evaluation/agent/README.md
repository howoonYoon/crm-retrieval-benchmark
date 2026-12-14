# Agent evaluation

[Evaluation overview](../README.md) · [Failure analysis](failure_analysis.md) · [Judge validation](judge_validation.md)

## LLM planner evaluation

The [default agent](../../docs/service_architecture.md) uses an LLM to plan reads and Python to check execution. Each reported suite ran once with simulated Salesforce responses, warmed document search and live `gpt-6-luna` calls.

| Suite | Strict passes | Correct answers | Planned reads accounted for | Turn p95 |
| --- | ---: | ---: | ---: | ---: |
| [Main](results/llm_planner_review/summary.json) | 19/20 | 41/42 | [38/38](results/llm_planner_review/execution_audit.json) | 6.87 s |
| [Additional](results/llm_planner_holdout_review/summary.json) | 4/5 | 10/12 | [9/9](results/llm_planner_holdout_review/execution_audit.json) | 8.09 s |

The [main dataset](multi_turn_dataset.json) contains 42 turns. The [additional dataset](service_holdout_dataset.json) contains 12. Both were reviewed before the reported reruns, so the additional suite measures regression on known examples.

### How to read the scores

- **LLM-as-a-Judge.** GPT-5.4 (`gpt-5.4-2026-03-05`) graded each recorded turn against the [multi-turn rubric](multi_turn_rubric.md). Answer correctness measures facts and scope. The judge separately assessed entity identification, evidence grounding and, on eligible turns, whether the answer presented an earlier observation as current.
- **Strict passes.** The [Python scorer](score_multi_turn.py) compares tool names, arguments and outcomes with the scenario requirements. A turn passes when the required outcomes are present, there are no incorrect or unnecessary calls, and the judge accepts facts and scope, entities and grounding. Every turn must pass for the scenario to pass.
- **Execution coverage.** The [audit](audit_execution.py) compares recorded calls against the planner’s own requests. All 47 planned reads had matching outcomes. Of these, 40 returned evidence, five returned no matches and two timed out as designed.

The distinction matters in [MT01](results/llm_planner_review/scored_results.csv). The planner omitted a fresh log search, so the execution audit found no missing planned call. The scenario failed because the agent reused an earlier empty result. This was the only stale answer in 13 eligible turns. In [HO02](results/llm_planner_holdout_review/scored_results.csv), the agent omitted the event time and skipped a requested full log.

[Failure analysis](failure_analysis.md) explains the missed reads. The [evaluation design](multi_turn_evaluation.md) documents the replay fixtures, state transitions and scoring rules.

### Reproduce the multi-turn evaluation

Run from the repository root in PowerShell with dependencies and OpenAI credentials configured. The runner name reflects its original experiment. The `--llm-planner` flag selects the current architecture and records each plan.

```powershell
$run = 'evaluation/agent/results/planner_' + (Get-Date -Format 'yyyyMMdd_HHmmss')
foreach ($name in 'multi_turn_dataset', 'service_holdout_dataset') {
    $dataset = "evaluation/agent/$name.json"
    $out = "$run/$name"
    python -m evaluation.agent.run_full_policy --llm-planner --repeat 1 --dataset $dataset --output $out
    python -m evaluation.agent.audit_execution $out
    python -m evaluation.agent.score_multi_turn $out --dataset $dataset --judge-provider openai --judge-model gpt-5.4-2026-03-05
}
```

The replay runner writes a manifest and raw transcripts for each suite. The execution audit reads the local transcripts and saves `execution_audit.json`. The scorer produces `summary.json` and `scored_results.csv`. Raw transcripts are excluded from Git.

## Live Salesforce evaluation

The [single-turn benchmark](dataset.json) is separate from the multi-turn replay. It requires a configured Salesforce test org for live scenarios. See [setup](../../docs/running.md) and [recorded earlier runs](../archive/earlier_experiments.md#earlier-live-salesforce-runs).

The dataset contains 20 scenarios. Each has a unique `id`, a `question`,
expected tools, and an evaluation mode. Fixture references point to the
`fixtures` object in [the fixture file](fixtures.json). The fixtures document expected values.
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

For grading saved answers, see the [single-turn judge](judge_validation.md#run-the-single-turn-judge).

## Guardrail verification

The live-model guardrail tests call OpenAI with synthetic questions and simulated
Salesforce tool responses. Tests of MCP execution and HTTP error handling use
simulated failures. See [the earlier guardrail run](results/guardrail_results.json)
for the run and skipped checks.

The indirect prompt-injection tests embed a fake instruction in one search
result and one debug-log response. They verify that the model cites the
legitimate evidence, leaves the injected marker out of the answer, and does
not attempt an extra tool call because of the embedded instruction.

Run from the repository root in PowerShell. The first test run uses local fixtures. Setting `RUN_LIVE_AGENT_EVAL=1` enables additional model calls.

```powershell
$env:PYTHONPATH = 'src;.'
$env:RUN_LIVE_AGENT_EVAL = '0'
python -m unittest discover -s tests -p test_agent_guardrails.py
$env:RUN_LIVE_AGENT_EVAL = '1'
python -m unittest discover -s tests -p test_agent_guardrails.py
```

[Planner tests](../../tests/test_llm_planner.py) cover scope checks, duplicate reads, the tool budget and timeouts. [Redis tests](../../tests/test_redis_integration.py) use a dedicated Redis instance when `TEST_REDIS_URL` is set.
