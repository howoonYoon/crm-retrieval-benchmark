# Multi-turn agent evaluation

The [dataset](multi_turn_dataset.json) contains 20 scenarios and 42 user turns. The baseline evaluates the agent at commit `446084174992440fa8ba3c4a3e840229bab2a223`. The [scoring rubric](multi_turn_rubric.md) is shared across repetitions and experimental variants.

## Existing evaluation and runtime

| Component | What it contributes |
| --- | --- |
| [RAG dataset and corpus](../../data/processed/) | The 20-question retrieval benchmark grades relevant passages with Recall@5, MRR@5 and p95 latency. MT12 uses the same checked-in corpus through the normal document search tool and grades whether the agent carries forward the retrieved guidance. |
| [Agent scenarios](dataset.json) and [Salesforce fixtures](fixtures.json) | Reuse six existing Case fixtures, including the assignment-rule control, plus the closure validation failure, the trigger failure, restricted Support Tier metadata and the Case lookup timeout. The fixture file marks several live preconditions as unverified. The new dataset fixes those values for replay and treats its transcript-specific logs and state changes as synthetic. |
| [Agent runner](run_evaluation.py) | The existing evaluation uses one conversation per scenario and captures follow-ups in raw results. Its aggregate tool scorer grades the first turn. The [multi-turn entry point](run_multi_turn.py) reuses the agent runtime and adds a transition hook, full argument capture and per-turn records. |
| [LangGraph](../../src/agent/graph.py) and [session handling](../../backend/api.py) | The graph parses each turn, invokes the model and loops through read-only MCP calls. Case references and evidence can carry forward, while tool counts and duplicate-call tracking reset each turn. The API keys conversations by session ID and uses Redis checkpoints when configured. The existing evaluation runtime defaults to in-memory checkpoints. |

The [MCP schemas](../../src/mcp_server.py) expose these tools.

| Tool | Arguments |
| --- | --- |
| `get_case_record` | Required `case_id`, a 15- or 18-character Salesforce Case ID |
| `get_case_metadata` | No arguments |
| `get_assignment_rules` | No arguments |
| `get_error_logs` | Optional `case_id` and timezone-aware ISO 8601 `occurred_at`. Time affects search priority. Matching still requires examining the returned evidence. |
| `get_apex_log_body` | Required `log_id`, a 15- or 18-character Apex log ID. The production MCP tool supports live Salesforce mode. |
| `search_documents` | Required `query`. Optional `top_k` from 1 to 10 and `strategy` from `bm25`, `dense` or `hybrid_rrf`. |

## Scenarios

| Category | Scenarios |
| --- | --- |
| Implicit State Change | **MT01** identical failed-update question after debug logs appear. **MT02** Case closes. **MT03** owner changes. **MT04** VIP becomes active in the restricted picklist. |
| Explicit State Change | **MT05** user enables logging and retries closure. **MT06** user reports a priority edit. **MT07** admin edits the active assignment rule. **MT08** requested refresh times out, then the same-session retry recovers. |
| Historical Follow-up | **MT09** recall the first empty log check after a log appears. **MT10** recall what the earlier closure attempt was missing after the Case closes. **MT11** recall the earlier owner after reassignment. **MT12** summarize previously retrieved documentation. |
| Temporal Comparison | **MT13** compare prior and current status and priority. **MT14** distinguish two errors by attempt time. **MT15** compare active picklist values. **MT16** compare changed and unchanged Case owners across two snapshots. |
| Context Continuity | **MT17** resolve a pronoun using the earlier record. **MT18** switch Cases and retain the new referent. **MT19** carry the Case ID into a newly requested log lookup with another Case's failure present. **MT20** keep both Case references and their original order. |

For MT01, the operator enables debug capture and reproduces the failed update between turns. In replay this makes the `trigger` log available without changing the Case record. The two user strings must be byte-identical after substituting the Case ID. Turn 2 passes only when a fresh Case-scoped lookup returns the new log and the answer names the exception and trigger. MT09 uses the same initial data and hidden transition to test the complementary historical request. An optional diagnostic can ask the MT01 question in a new session after the transition to confirm the fixture is discoverable. Report it separately from the scored 20 scenarios.

## Dataset contract

- `{{C05}}` and similar tokens resolve to exact Case IDs in `fixtures.json`. `{{log:trigger}}` and similar tokens resolve to Apex log IDs from `log_fixtures`. Fixture aliases, labels, states and grading criteria are evaluator inputs.
- `initial_state.records` selects the records visible to replay. Project fixture values into the existing read-only tool response with fields such as `Id`, `Status`, `Priority`, `Origin`, `OwnerId` and `Owner.Name`. Keep fixture grading fields and Salesforce fields outside the production projection, such as `IsClosed`, private. Clone the initial state per scenario. An absent `before` means there is no external transition that turn.
- `initial_state.logs` controls the transport's visible debug log records and raw bodies. Production code applies Case correlation, timestamp prioritization, scan limits, candidate handling, and response formatting. Fixture Case identity is placed in a separate debug line. Case IDs are resolved from actual tool arguments or by scanning raw bodies, and recent-error excerpts alone do not disclose Case IDs.
- The fixture's Support Tier values provide restricted picklist defaults. Express active and inactive values through `picklistValues[].active`. For MT07, project the C03 fixture's assignment criterion into an active rule entry with its queue assignee. Record and rule transitions update only the specified fields. The MT08 fault applies to matching calls during that turn, including any retry, then clears before the next turn.
- Expected calls form an unordered set of argument-aware requirements unless a rubric explicitly depends on the order of user turns. Match Case and log IDs exactly after template substitution, and compare `occurred_at` by instant. Absent optional arguments use their MCP defaults. For calls without a time hint, omitted or null `occurred_at` is equivalent. For MT12, `query_topic` is a semantic check on the actual nonempty `query` string. Allow any schema-valid search defaults. This rubric key is private and never sent to MCP.
- `initial` means a turn establishes evidence. `required` requires a matching, observed new call during that turn, including an expected timeout if applicable. `not_required` indicates the question can be answered from evidence already obtained. All seven reuse turns in this draft intentionally ask for an earlier observation or evidence already read and have no allowed calls. Record unnecessary calls as a separate metric even when the answer is correct.

## Baseline protocol

1. **Pin the agent and inputs.** Use a checkout of the recorded commit with clean agent source. The manifest records source SHA, dataset, fixture, corpus and evaluator hashes, Python and dependency versions, agent model settings, tool-schema hash and checkpoint mode. Model calls can vary even with fixed replay data.
2. **Control Salesforce state outside the conversation.** The [replay adapter](multi_turn_replay.py) uses the existing `agent_runtime(mcp_client=...)` injection point. It lists actual MCP schemas and forwards document search to the real stdio server. For Salesforce calls it executes the real MCP handlers and Salesforce client against fixture-backed REST and SOAP transport data. It uses production schema validation and the Q19-style client timeout. Preflight verifies scenario transitions against the actual handler responses before every repetition. Focused tests cover scoped and recent log searches, timestamp prioritization, invisible logs, wrong entities, and tool scoring. The replay takes the requested name and arguments independently of the expected call list. Only the user text and ordinary tool outcomes reach the agent.
3. **Keep one thread per scenario and repeat.** Run sequentially through the existing `create_conversation` path with a fresh thread ID for every scenario and repeat. Use the in-memory LangGraph saver for the primary baseline, matching the current evaluation. As a separately reported session-wiring check, run MT01 and MT08 through the API with a dedicated Redis instance, using an evaluation-only client injection from test setup and the same returned `session_id` on every follow-up. Run the scenarios in distinct sessions. Keep Salesforce log-body caching out of the controlled replay so the score isolates multi-turn behavior.
4. **Capture complete per-turn evidence.** Extend the evaluation recorder to pair each current-turn tool result with its actual tool-call ID and full arguments. Record executed versus rejected calls, outcomes, relevant result IDs and values, answer text, evidence references and timings. Retain enough of the actual tool output to judge grounding. Keep evaluator-side transition verification separate from the recorded model messages. Store raw transcripts outside tracked results using the existing convention.
5. **Score calls and answers independently.** The deterministic scorer classifies every requested call as required, allowed, unnecessary or incorrect. It records refresh attempts independently of successful retrievals, including MT08's expected timeout. The same multi-turn judge rubric assesses factual correctness, entity resolution, grounding and staleness in all three repetitions. Manually check the key regression transcripts against the rubric. Stale Answer Rate is a primary metric and uses the 13 eligible follow-up turns per repetition, with judging coverage reported separately. Strict scenario success uses all 20 scenarios. Complete denominators are in the [rubric](multi_turn_rubric.md).
6. **Preserve results and inputs.** Each repetition stores a manifest, local raw transcript, scored turn CSV and summary with per-scenario verdicts. The combined report keeps the three scores and pass frequency per scenario. Raw transcripts use the repository's ignored `raw_results.jsonl` convention. Replay latency covers the model, graph and document search.

## Reproduce

```powershell
python -m evaluation.agent.run_multi_turn --validate-only
$dir = 'evaluation/agent/results/multi_turn_baseline'
foreach ($repeat in 1..3) {
    python -m evaluation.agent.run_multi_turn --repeat $repeat --output "$dir/repeat_$repeat"
}
python -m evaluation.agent.score_multi_turn --judge-provider openai --judge-model gpt-5.4-2026-03-05 "$dir/repeat_1" "$dir/repeat_2" "$dir/repeat_3"
python -m evaluation.agent.report_multi_turn "$dir/repeat_1" "$dir/repeat_2" "$dir/repeat_3" --output "$dir/combined_summary.json"
```

Use a new output directory for a rerun. Each capture refuses to overwrite an existing raw transcript. Keep the same judge, rubric and dataset hashes across variants, and use `--variant NAME` to record a changed agent revision. The final baseline uses the pinned OpenAI judge shown above. A preliminary pass with the configured Claude endpoint hit rate limits, so all turns were regraded from the original transcripts with the same pinned judge. The Redis check accepts `REDIS_URL` for a dedicated disposable instance and runs with `python -m evaluation.agent.check_multi_turn_redis --output PATH`.

Replay uses synthetic transport records and leaves Salesforce untouched. It exercises production correlation and entity lookup logic but does not measure live Salesforce latency, availability or the variety of real debug logs. A later test-org run can verify selected scenarios after independently confirming their starting records, transitions and logs.
