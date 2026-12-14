# Multi-turn failure analysis

[Agent evaluation](README.md) · [Scoring rubric](multi_turn_rubric.md)

Two scenarios failed strict grading across the reviewed suites. Both show why matching every planned call is only one part of the evaluation.

## MT01 · A repeated question after a new error

**Expected.** The first search returned no matching logs. A CaseTrigger error became visible before the user repeated the same question. The second turn needed another search.

**Observed.** The planner treated the repeated question as a request for the earlier result. It did not plan a fresh lookup. The answer repeated the old empty result, producing the only stale answer among 13 eligible turns.

**What caught it.** The scenario scorer checked for the required refresh and the judge compared the answer with the changed state. The audit had no second-turn lookup to match.

[Scenario and state transition](multi_turn_dataset.json) · [Turn grades](results/llm_planner_review/scored_results.csv) · [Plan audit](results/llm_planner_review/execution_audit.json)

## HO02 · A timestamp and a request for the full log

**Expected.** Identify the matching closure failure at 14:00 UTC. When the user explicitly requests the full Apex log, read the supplied log ID and confirm what the validation required.

**Observed.** The first answer described the validation error but omitted the matching time. On the next turn the planner classified the request as historical. The answer acknowledged that it had not opened the full log.

**What caught it.** The answer rubric detected the missing time. The tool scorer detected the missing log-body call. The execution audit correctly reported no pending read in the plan.

[Scenario and expected calls](service_holdout_dataset.json) · [Turn grades](results/llm_planner_holdout_review/scored_results.csv) · [Plan audit](results/llm_planner_holdout_review/execution_audit.json)

## Interpretation

The main suite attempted 15 of 16 required refreshes. The additional suite attempted four of five. Both suites also include an intentional timeout. A lookup that times out has an observable outcome, while an omitted lookup has none. Tracking these separately distinguishes a planning mistake from a service failure.

[Earlier single-turn failures and fixes](../archive/earlier_experiments.md#earlier-live-salesforce-runs)
