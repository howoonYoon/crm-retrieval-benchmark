"""Keep current tool execution apart from prior observations."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, NotRequired, TypedDict

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from agent.citations import source_id
from agent.decide import GENERAL_PROMPT
from agent.normalize_evidence import normalize_evidence
from agent.parse_request import parse_request
from agent.state import AgentState

CONTEXT_PROMPT = GENERAL_PROMPT + """\
- Infer the user's goal from the conversation. Decide what to inspect next
  from the evidence. A report that a user cannot save or change a specific
  Case is a failed operation even without an error message. Inspect its
  get_error_logs before answering or requesting details, subject to the
  picklist exception above. A current record alone cannot explain a failure.
- If an error names a different object and the execution path is unclear,
  read the matching get_apex_log_body. Preceding events are chronological
  clues. Verify the execution path in the full log before attributing a
  related update to a named trigger. Trace the initiating operation through
  automation, DML and validation. On follow-ups, use the earlier log ID to
  resolve gaps. Distinguish attempted field values from persisted values.
  Consider rollback without assuming it occurred. Do not infer trigger code,
  conditions or the parent transaction outcome from a log that omits them.
  If a follow-up mentions a null field without naming it, distinguish the
  field required by validation from the field automation tried to change.
  Explain both possibilities and ask which field the user sees as null.
- For a current diagnosis, retry, or current value, read the relevant resource
  this turn even when asked the same question again. For a question about
  what was previously observed, use the earlier results without refreshing.
  For comparisons, verify the current side independently. A failed refresh
  cannot establish that an earlier value is still current.
- The runtime has two evidence collections: current_turn_evidence and
  historical_observations. The latter contains original tool results from
  earlier turns, including successful, empty and failed lookups. An empty
  current_turn_evidence list does not invalidate those earlier tool results.
- A historical observation can establish what the tool returned on that turn.
  Use it as evidence for the earlier part of a comparison or a question about
  what was previously observed. Earlier assistant replies are conversation
  history and do not replace the recorded tool result.
- observed_at is the time of the lookup, which can differ from an event time
  inside the result. An unknown observation time marks a legacy checkpoint.
  An earlier empty result or timeout describes that lookup's scope and outcome.
  Attribute values known only from an earlier lookup to that lookup. When the
  available evidence leaves a current value or event unverified, say so.
- Select source IDs from either evidence collection, using only sources that
  support the answer. If none applies, use an empty array. The application
  renders citations. Do not include links or a Sources section in "answer".
"""


class ToolObservation(TypedDict):
    turn_id: str | None
    tool_call_id: str
    tool: str
    arguments: dict
    observed_at: str | None
    result: dict


class SeparatedState(AgentState):
    historical_observations: NotRequired[list[ToolObservation]]
    turn_observations: NotRequired[list[ToolObservation]]


def _turn_start(messages: list) -> int:
    return next((index for index in range(len(messages) - 1, -1, -1)
                 if isinstance(messages[index], HumanMessage)), len(messages))


def _observation(turn_id, call: dict, message: ToolMessage, observed_at: str | None) -> ToolObservation:
    arguments = dict(call["args"])
    if call["name"] == "search_documents":
        arguments.setdefault("strategy", "hybrid_rrf")
    return {
        "turn_id": turn_id, "tool_call_id": message.tool_call_id,
        "tool": call["name"], "arguments": arguments, "observed_at": observed_at,
        "result": json.loads(message.text),
    }


def _legacy_observations(messages: list) -> list[ToolObservation]:
    observations = []
    calls = {}
    turn_id = None
    for message in messages:
        if isinstance(message, HumanMessage):
            turn_id = message.id
            calls.clear()
        elif isinstance(message, AIMessage):
            calls.update({call["id"]: call for call in message.tool_calls})
        elif isinstance(message, ToolMessage) and message.tool_call_id in calls:
            observations.append(_observation(turn_id, calls[message.tool_call_id], message, None))
    return observations


def parse_separated_turn(state: SeparatedState) -> dict:
    """Carry forward entity references and archive the last completed turn."""
    previous = state.get("historical_observations")
    if previous is None:
        messages = state["messages"]
        previous = _legacy_observations(messages[:_turn_start(messages)])
    current = parse_request({**state, "evidence": []})
    return {
        **current,
        "historical_observations": [*previous, *state.get("turn_observations", [])],
        "turn_observations": [],
    }


def observe_execution(execute):
    """Record actual execution outcomes without changing the tools or their dispatch."""
    async def execute_and_observe(state: SeparatedState) -> dict:
        updates = await execute(state)
        messages = state["messages"]
        turn_id = messages[_turn_start(messages)].id
        calls = {call["id"]: call for call in messages[-1].tool_calls}
        observed_at = datetime.now(timezone.utc).isoformat()
        observations = [
            _observation(turn_id, calls[message.tool_call_id], message, observed_at)
            for message in updates["messages"]
        ]
        return {**updates, "turn_observations": [*state.get("turn_observations", []), *observations]}
    return execute_and_observe


def _historical_sources(observation: ToolObservation) -> list[dict]:
    result = observation["result"]
    if result.get("status") != "success" or not isinstance(result.get("data"), dict):
        return []
    normalized = normalize_evidence(observation["tool"], result["data"])
    references = []
    for evidence in normalized:
        item = evidence.model_dump()
        key = source_id(item)
        if key:
            references.append({
                **item, "source_id": f"historical:{observation['tool_call_id']}:{key}",
                "historical": True, "observed_at": observation["observed_at"],
            })
    return references


def separated_model_context(state: SeparatedState, context: dict, current_evidence: list[dict]):
    """Expose prior outcomes as observations and keep the current tool exchange intact."""
    messages = state["messages"]
    boundary = _turn_start(messages)
    earlier_messages = [
        message for message in messages[:boundary]
        if isinstance(message, HumanMessage) or isinstance(message, AIMessage) and not message.tool_calls
    ]
    observations = []
    historical_evidence = []
    for observation in state.get("historical_observations", []):
        references = _historical_sources(observation)
        historical_evidence.extend(references)
        observations.append({**observation, "source_ids": [item["source_id"] for item in references]})
    model_context = {key: value for key, value in context.items() if key != "evidence"}
    model_context.update(current_turn_evidence=current_evidence, historical_observations=observations)
    return model_context, [*earlier_messages, *messages[boundary:]], [*current_evidence, *historical_evidence]
