"""Parse a user request before the agent selects an MCP tool."""
# '''사용자 질문에서 Case ID 추출'''

from __future__ import annotations

import re
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage

from agent.state import AgentState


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



def parse_request(state: AgentState) -> dict[str, Any]:
    """Validate the request and initialize per-question tool state."""

    question = get_latest_user_text(state)
    previous_case_id = state.get("case_id")
    case_id = extract_case_id(question) or previous_case_id
    turn_state: dict[str, Any] = {
        "case_id": case_id,
        "evidence": state.get("evidence", []) if case_id == previous_case_id else [],
        "attempted_calls": set(),
        "tool_call_count": 0,
    }

    if not question:
        turn_state["messages"] = [AIMessage(content="Enter a question")]

    return turn_state
