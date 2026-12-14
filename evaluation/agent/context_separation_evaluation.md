# Context Separation experiment

## Retrieval readiness

The original [cold baseline](results/multi_turn_baseline/combined_summary.json) is retained. In all three repetitions, MT12's first search ran into the existing 60-second MCP tool timeout. A direct invocation of the production MCP tool bypassing the agent took **48.38 seconds** in a fresh process and **0.07 seconds** on the next call. The cold run spent most of that time before the dense model load message. This isolates substantial startup cost in document retrieval. The cold path still exists in production.

Both experimental arms use `--warm-retrieval`. The runner sends a real search on an unrelated topic to the same MCP subprocess that will serve the scored scenarios. It then requires a distinct query to return document evidence within 15 seconds. The preflight is outside the conversation graph and outside scored turn latency. The query, corpus, retrieval strategy, tool deadline and agent settings for scored turns are unchanged. The [warmed baseline](results/multi_turn_baseline_warm/) was started from the clean original agent source before the variant was enabled.

## Variant

This archived variant runs with both planners disabled. The original source is pinned at `446084174992440fa8ba3c4a3e840229bab2a223`. See the [current workflow](../../docs/service_architecture.md).

- A turn starts with fresh tool counts, duplicate tracking, evidence and execution observations. The active Case references still carry forward through the original parser.
- Completed tool results from earlier turns are separate historical observations with the tool name, arguments, original result, originating turn and UTC observation time. This includes empty results and failures. Legacy checkpoints can recover prior tool messages with unknown observation times.
- The model sees prior dialogue and timestamped historical observations alongside the current turn's ordered tool call and result messages. The checkpoint retains the original transcript for tracing and replay. Historical citations remain available, with distinct IDs when the same entity is observed again.
- The variant replaces the baseline's current-evidence-only citation instruction with a two-scope instruction. A prior tool result can support a claim about an earlier observation even when the current turn has no tool result. The existing LLM tool binding and execution limits are unchanged. The variant adds no forced refresh, intent classification or mandatory tool execution.

Two preliminary captures are retained separately. The [initial variant trial](results/multi_turn_context_separation/) appended historical citation guidance alongside the baseline's current-evidence-only instruction. The [prompt-only correction](results/multi_turn_context_separation_review/) removed that conflict, but the model node still inferred a narrower LangGraph input schema and did not receive the archived observations. The final variant selects the full schema explicitly. The regression test checks history at the decision node, and the final comparison uses the same warmed baseline.

## Reproduce and compare

Run the baseline from a clean checkout of the pinned source using the same evaluation files and credentials. Each repetition uses a fresh MCP worker and a fresh conversation per scenario. The recorded runs used three concurrent repetitions within each arm and ran the arms one after the other. Match this concurrency for latency comparisons.

```powershell
$results = 'evaluation/agent/results'
$env:CRM_LLM_PLANNER = 'false'
$env:CRM_FULL_POLICY = 'false'
$env:CRM_CONTEXT_SEPARATION = 'false'
foreach ($n in 1..3) {
    python -m evaluation.agent.run_multi_turn --warm-retrieval --repeat $n --output "$results/multi_turn_baseline_warm/repeat_$n"
}

# From the checkout containing the variant, with the same benchmark inputs.
$env:CRM_CONTEXT_SEPARATION = 'true'
foreach ($n in 1..3) {
    python -m evaluation.agent.run_multi_turn --warm-retrieval --variant context_separation --repeat $n --output "$results/multi_turn_context_separation_final/repeat_$n"
}

$baseline = 1..3 | ForEach-Object { "$results/multi_turn_baseline_warm/repeat_$_" }
$variant = 1..3 | ForEach-Object { "$results/multi_turn_context_separation_final/repeat_$_" }
python -m evaluation.agent.score_multi_turn --judge-provider openai --judge-model gpt-5.4-2026-03-05 @baseline @variant
python -m evaluation.agent.compare_context_separation "$results/multi_turn_baseline_warm" "$results/multi_turn_context_separation_final" --output "$results/multi_turn_context_separation_final/comparison.md"
```

The comparison checks the model settings, judge, dataset, fixtures, rubric, MCP schemas, replay code and retrieval preflight. The reported p95 is pooled over completed user turns and excludes retrieval warm-up. Raw transcripts remain local under the existing ignored filename convention.
