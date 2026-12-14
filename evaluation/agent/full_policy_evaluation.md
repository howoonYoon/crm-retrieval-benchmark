# Full Policy evaluation

This archived experiment uses the rule-based planner. To reproduce it, set `CRM_LLM_PLANNER=false` and `CRM_FULL_POLICY=true`. The [current default](../../docs/service_architecture.md) uses an LLM to plan reads.

## Request and execution

The policy extends the existing parser's Case references and turn boundaries. It classifies live diagnosis, current-state lookup, recheck, temporal comparison, historical follow-up and general knowledge. Unrecognized requests use the agent's ordinary decision path. The rules use request wording and previous resource scope when a follow-up omits it. They do not receive Salesforce transitions, fixture data or evaluation labels.

| Request | Planned reads |
| --- | --- |
| Live Case failure or explicit log query | Case-scoped error logs when a Case is known. Explicit timezone-qualified times prioritize matching log windows. A request for a full log can use its Apex log ID. |
| Current record, field metadata or assignment rule | The corresponding record, metadata or rule tool, with separate calls for named Cases and both resources when the rule comparison needs them. |
| Recheck or temporal comparison | The affected live resource is read in that turn. Historical observations provide earlier values for comparison. |
| Historical follow-up | The model receives archived observations with tools unbound. |
| General documentation request | Salesforce document search with a schema-valid retrieval strategy. |

A graph node schedules each planned read before model answer generation. Completion is matched to the user turn ID, tool name and arguments. A later rejected duplicate cannot replace a recorded outcome. Empty, failed and timed-out executions remain distinct outcomes. A timed-out read gets a new attempt on a subsequent recheck. When all required live reads fail within the turn, the response explicitly leaves that information unverified. A successful or partial investigation can still use optional MCP tools within the existing call budget.

## Reproduce

Use the [warmed baseline](results/multi_turn_baseline_warm/) and [Context Separation results](results/multi_turn_context_separation_final/) for comparison. The older [cold baseline](results/multi_turn_baseline/) is retained.

```powershell
$results = 'evaluation/agent/results'
$full = "$results/multi_turn_full_policy_final"
foreach ($repeat in 1..3) {
    python -m evaluation.agent.run_full_policy --repeat $repeat --output "$full/repeat_$repeat"
}
$dirs = 1..3 | ForEach-Object { "$full/repeat_$_" }
python -m evaluation.agent.score_multi_turn --judge-provider openai --judge-model gpt-5.4-2026-03-05 @dirs
python -m evaluation.agent.report_multi_turn @dirs --output "$full/combined_summary.json"
python -m evaluation.agent.compare_full_policy "$results/multi_turn_baseline_warm" "$results/multi_turn_context_separation_final" $full --output "$full/comparison.md"
```

The Full Policy entry point delegates to the original runner and adds only diagnostic fields to the raw transcript. It warms the same worker before running the frozen 20 scenarios. Match the three concurrent repetitions used for the recorded runs when comparing latency. The comparison verifies matching dataset, fixtures, replayer, corpus, models, scoring rubric, judge and MCP schemas. The separate intent annotations and plan audits never enter the agent or the official scorer. Grounding failures use the original answer rubric and count turns, so the diagnostic does not claim a count of individual unsupported statements.

An [initial capture](results/multi_turn_full_policy/) is retained separately. The final captures include the duplicate-outcome guard.

## Review

The [final comparison](results/multi_turn_full_policy_final/comparison.md) contains the results for all three arms and all 20 scenarios. The final Full Policy repetitions passed 20, 17 and 18 scenarios respectively. All 39 stale-eligible answers were judged.

The four Full Policy grounding flags were two MT07 claims about what happened at Case creation, an MT12 citation that supported the general validation-rule pattern without the specific Resolution Notes condition, and an MT09 observation timestamp outside the judge's tool-result payload. These remain in the official score. A separate MT09 answer omitted that the empty lookup left the failure cause unverified. No history-only follow-up triggered retrieval.
