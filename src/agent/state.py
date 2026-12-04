"""State and structured result models for the bounded CRM agent."""

from typing import Annotated, Any, Literal, NotRequired, TypedDict
from pydantic import BaseModel, Field
from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages



EvidenceType = Literal[
    "document",
    "case",
    "metadata",
    "log"
]


# MCP 결과를 통일된 근거 형식으로 표현
class Evidence(BaseModel):
    evidence_type: EvidenceType
    summary: str
    source_ref: str
    data: dict[str,Any] = Field(default_factory=dict)


class CheckpointEvidence(TypedDict):
    evidence_type: EvidenceType
    summary: str
    source_ref: str
    data: dict[str, Any]


# LangGraph 노드들이 공유하는 상태
class AgentState(TypedDict):
    messages: Annotated[list[AnyMessage],add_messages]
    
    case_id: str |None
    case_ids: NotRequired[list[str]]
    evidence: list[CheckpointEvidence]

    attempted_calls: set[str]
    tool_call_count: int

