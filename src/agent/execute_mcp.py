
"""Validate and execute MCP tool calls."""
# MCP Tool 실행 후 결과를 LangGraph의 AgentState 에 반영하도록 반환

import asyncio
import json
import logging
from time import perf_counter
from typing import Any, Callable

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langsmith.run_helpers import get_current_run_tree

from agent.mcp_client import MCPClient
from agent.normalize_evidence import normalize_evidence
from agent.state import AgentState, Evidence


LOGGER = logging.getLogger(__name__)
MAX_TOOL_CALLS = 6
TOOL_TIMEOUT_SECONDS = 60
ALLOWED_TOOL_NAMES = {
    "search_documents", "get_case_record", "get_case_metadata", "get_assignment_rules",
    "get_error_logs", "get_apex_log_body",
}

CASE_ID_TOOLS = {
    "get_case_record",
}

# 중복 호출 구분
def make_call_key(name: str, args: dict) -> str:
    """Create a unique key for duplicate detection."""
    return json.dumps(
        {"tool": name, "arguments": args},
        sort_keys=True,
        ensure_ascii=False,
    ) #json 문자열 생성


# tool 실행 결과를 state 업데이트로 변환
def build_result(
    state: AgentState,
    call: dict, # llm 이 요청한 tool call
    status: str, # 실행결과 상태
    data: Any = None, #서버에서 반환한 데이터
    error: str | None = None,
    evidence: list[Evidence] | None = None,
    attempted: bool = False,
) -> dict[str, Any]:
    """Build a ToolMessage and State update."""

    # 실제 도구 실행 결과를 LLM 에게 전달하기 위한 메시지
    message = ToolMessage(
        content=json.dumps(
            {
                "status": status,
                "data": data,
                "error": error,
            },
            ensure_ascii=False,
            default=str,
        ),
        tool_call_id=call["id"], #LLM이 요청한 Tool call
    )

    updates = {
        "messages": [message],
        "tool_call_count": min(
            MAX_TOOL_CALLS,
            state["tool_call_count"] + 1,
        ),
    }

    if attempted:

        new_key = make_call_key(
            call["name"],
            call.get("args", {})
        )

        updates["attempted_calls"] = (
            state["attempted_calls"] | {new_key}
        )

    if evidence:
        updates["evidence"] = [
            *state["evidence"],
            *(item.model_dump() for item in evidence),
        ]

    return updates


# LangGraph에서 LLM이 요청한 MCP Tool을 검증, 실행, 결과를 AgentState에 반환하는 노드를 만드는 함수
def create_execute_mcp_node(
    mcp_client: MCPClient,
) -> Callable: # 노드로 사용할 함수를 반환하는 factory function
    """Create a LangGraph MCP execution node."""

    #Closure 구조: mcp_client 는 처음에 한번 전달하고, state는 langGraph가 노드를 실행할때마다 전달
    async def execute_mcp(state: AgentState)-> dict[str,Any]:
        # 1. Get tool call
        last_message = state['messages'][-1]

        if not isinstance(last_message,AIMessage) or not last_message.tool_calls:
            raise RuntimeError('Expected AIMessage with tool calls')

        calls = last_message.tool_calls

        # Reject multiple calls
        if len(calls)>1:
            return {
                'messages':[
                    build_result(
                        state,call, 'rejected',
                        error ='Only one tool call is allowed',
                        attempted = False
                    )['messages'][0]
                    for call in calls
                ],
                "tool_call_count": min(
                    MAX_TOOL_CALLS,
                    state["tool_call_count"] + len(calls),
                ),
            }

        call = calls[0]
        name = call['name']
        args = dict(call.get('args', {}))

        # Dense retrieval can spend most of a bounded run loading its model.
        # Keep agent document searches deterministic and within the tool timeout.
        if name == "search_documents":
            args.setdefault("strategy", "hybrid_rrf")
            call = {**call, "args": args}

        # 2. Validate tool call
        if state['tool_call_count']>= MAX_TOOL_CALLS:
            return build_result(
                state, call, 'rejected',
                error = 'Tool call limit reached',
                attempted = False
            )

        if name not in ALLOWED_TOOL_NAMES:
            return build_result(state, call, "rejected", error="Tool is not available.")

        if make_call_key(name,args) in state['attempted_calls']:
            return build_result(
                state, call, 'rejected',
                error = 'Duplicate tool call.',
                attempted = True
            )

        # 3. Validate Case ID
        if name in CASE_ID_TOOLS:
            case_id = state.get("case_id")
            case_ids = state.get("case_ids") or ([case_id] if case_id else [])

            if not case_ids:
                return build_result(
                    state, call, "rejected",
                    error="Case ID required. Ask the user.",
                    attempted=True,
                )

            if args.get("case_id") not in case_ids:
                return build_result(
                    state, call, "rejected",
                    error="Case ID mismatch.",
                    attempted=True,
                )

        # 4. Execute MCP tool
        turn_id = next(
            (message.id for message in reversed(state["messages"]) if isinstance(message, HumanMessage)),
            None,
        )
        strategy = args.get("strategy") if name == "search_documents" else None
        if strategy not in (None, "bm25", "dense", "hybrid_rrf"):
            strategy = "invalid"
        started_at = perf_counter()
        status = "cancelled"
        try:
            result = await asyncio.wait_for(
                mcp_client.call_tool(name,args),
                timeout= TOOL_TIMEOUT_SECONDS
            )

            if result.is_error:
                raise RuntimeError("MCP tool execution failed.")

            data = result.structured_content
            if not isinstance(data, dict):
                raise ValueError('Invalid MCP response schema')
            if data.get("status") == "error":
                status = "tool_error"
                return build_result(state, call, status, data=data, attempted=True)

            # 5. Normalize evidence
            evidence = normalize_evidence(name,data)
            status = "success" if evidence else "empty"

            return build_result(
                state,call,
                status = status,
                data = data,
                evidence = evidence,
                attempted = True
            )

        except TimeoutError:
            status, error = 'timeout','MCP tool timed out.'
        except ValueError:
            status, error = "invalid_schema", "Invalid tool response."
        except Exception:
            status, error = "tool_error", "MCP tool execution failed."
        finally:
            run = get_current_run_tree()
            if run is not None:
                run.add_tags([f"tool:{name}", f"status:{status}"])
                if strategy is not None:
                    run.add_tags([f"strategy:{strategy}"])
            LOGGER.info(
                "MCP tool call turn=%s tool=%r strategy=%s status=%s duration_ms=%.1f",
                turn_id or "-",
                name,
                strategy or "-",
                status,
                (perf_counter() - started_at) * 1000,
            )

        return build_result(
            state, call, status,
            error = error,
            attempted = True
        )

    return execute_mcp


