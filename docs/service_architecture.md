# Salesforce Admin Assistant architecture

The default agent uses an **LLM planner** to select Salesforce and documentation lookups. **Python** checks that every planned lookup has an outcome for the current turn. The model then explains the evidence and can investigate further within the remaining budget.

![Streamlit, FastAPI, Redis, LangGraph, MCP and the two data sources](service_architecture.svg)

## Agent workflow

[![A question leads to a structured plan. Python checks the plan against tool results before the model answers.](agent_workflow.png)](agent_workflow.svg)

1. **Restore the conversation.** Streamlit sends a question and session ID to FastAPI at `POST /chat`. The [API](../backend/api.py) serializes requests within the session and restores the latest completed checkpoint from Redis. The CLI uses an in-memory checkpoint.
2. **Plan the investigation.** The [planner](../src/agent/planner.py) receives the current question, Case references, known log IDs, up to four earlier user questions and eight recent lookup requests. It returns the intent, required reads and whether the user needs to clarify the scope.
3. **Check and execute.** Python validates the proposed tools and identifiers, expands Case lists into individual calls and removes duplicates. The [graph](../src/agent/graph.py) uses the [execution check](../src/agent/full_policy.py) to match the turn ID, tool name and normalized arguments. It dispatches one missing read at a time, with a budget of four calls per turn.
4. **Follow the evidence.** The [answering model](../src/agent/decide.py) can request additional reads when the plan permits. For example, if a Case update fails on a related Account, it can open the matching Apex log to trace the trigger, Account update and validation error. The [citation renderer](../src/agent/citations.py) matches selected source IDs to available evidence.

### What the check guarantees

A successful search with no matches describes the scope inspected. A timeout, rejection or tool error leaves the resource unverified. Each counts as an outcome, so the graph does not repeatedly dispatch the same failed read. The next turn can retry it.

[Context separation](../src/agent/context_separation.py) keeps earlier observations and their timestamps apart from current evidence. A historical question can use earlier results without new calls. If the planner incorrectly classifies a fresh request as historical, Python cannot detect a lookup missing from the plan itself.

## Read-only tools

| [MCP tool](../src/mcp_server.py) | Evidence |
| --- | --- |
| `get_case_record` | Case fields, owner and related support eligibility |
| `get_case_metadata` | Field definitions and active picklist values |
| `get_assignment_rules` | Assignment rules and ordered entries |
| `get_error_logs` | Errors, validation details and preceding execution events, optionally scoped by Case and time |
| `get_apex_log_body` | Full debug log for a known log ID in live mode |
| `search_documents` | Salesforce documentation ranked by BM25, dense retrieval or Hybrid RRF |

A log can show an attempted field change. Confirm the saved value with a current record lookup when available. The tools do not retrieve Apex trigger source code or arbitrary Account records.

## Evaluation framework

The evaluation replays scenarios with simulated Salesforce responses and grades the recorded conversations. The judge does not participate in live troubleshooting.

| Method | What it checks |
| --- | --- |
| [Multi-turn replay](../evaluation/agent/multi_turn_replay.py) | How the agent responds when records, configuration or visible logs change between turns |
| [Python tool scoring](../evaluation/agent/score_multi_turn.py) | Whether the agent chose the required tools, supplied the expected arguments and obtained the expected outcomes |
| [Execution audit](../evaluation/agent/audit_execution.py) | Whether each lookup in the agent’s plan matches a recorded call and outcome for that turn |
| [LLM-as-a-Judge](../evaluation/agent/multi_turn_rubric.md) | Whether the answer addresses the question, identifies the right entities and makes claims supported by evidence |

## Verification results

| Replay | Strict scenarios | Correct answers | Planned calls with matching outcomes |
| --- | ---: | ---: | ---: |
| [Main suite](../evaluation/agent/results/llm_planner_review/summary.json) | 19/20 | 41/42 | [38/38](../evaluation/agent/results/llm_planner_review/execution_audit.json) |
| [Additional suite](../evaluation/agent/results/llm_planner_holdout_review/summary.json) | 4/5 | 10/12 | [9/9](../evaluation/agent/results/llm_planner_holdout_review/execution_audit.json) |

Across both suites, 40 reads returned evidence, five returned no matches and two hit injected timeouts. In MT01 a repeated question reused an earlier empty search and missed a newly visible error. In HO02 the answer omitted the matching UTC time and the planner missed an explicit request for the full log.

## Reproduction

See the [evaluation commands](../evaluation/agent/README.md#reproduce-the-multi-turn-evaluation) for the warmed replay, execution audit and grading. See [running the service](running.md) for Docker, CLI and live Salesforce setup.
