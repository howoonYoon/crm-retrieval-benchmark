"""Parse a user request before the agent selects an MCP tool."""
# '''사용자 질문에서 Case ID 추출'''

from __future__ import annotations

import re
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage

from agent.state import AgentState, Evidence


# Salesforce Case ID는 500으로 시작하는 15자 또는 18자 ID
CASE_ID_PATTERN = re.compile(
    r"(?<![A-Za-z0-9])"
    r"(500[A-Za-z0-9]{12}(?:[A-Za-z0-9]{3})?)"
    r"(?![A-Za-z0-9])"
)


def get_latest_user_text(state: AgentState) -> str:
    """Return the latest non-empty user message."""

    for message in reversed(state["messages"]):
        if not isinstance(message, HumanMessage):
            continue

        if isinstance(message.content, str):
            return message.content.strip()

    return ""


def extract_case_id(text: str) -> str | None:
    """Extract a Salesforce Case ID from text."""

    match = CASE_ID_PATTERN.search(text)

    if match is None:
        return None

    return match.group(1)



def restore_evidence(items: list) -> list:
    """Restore evidence stored by Redis before checkpoints used plain dictionaries."""
    restored = []
    for item in items:
        if isinstance(item, Evidence):
            item = item.model_dump()
        if isinstance(item, dict) and (
            item.get("lc") == 2
            and item.get("type") == "constructor"
            and item.get("id") == ["agent", "state", "Evidence"]
        ):
            item = item.get("kwargs")
        if isinstance(item, dict) and all(key in item for key in ("evidence_type", "source_ref", "summary", "data")):
            restored.append(item)
    return restored


def parse_request(state: AgentState) -> dict[str, Any]:
    """Validate the request and initialize per-question tool state."""

    question = get_latest_user_text(state)
    previous_case_id = state.get("case_id")
    previous_ids = state.get("case_ids") or ([previous_case_id] if previous_case_id else [])
    case_ids = list(dict.fromkeys(CASE_ID_PATTERN.findall(question))) or previous_ids
    turn_state: dict[str, Any] = {
        "case_id": case_ids[0] if case_ids else None,
        "case_ids": case_ids,
        "evidence": restore_evidence(state.get("evidence", [])) if set(case_ids) == set(previous_ids) else [],
        "attempted_calls": set(),
        "tool_call_count": 0,
    }

    if not question:
        turn_state["messages"] = [AIMessage(content="Enter a question")]

    return turn_state
