"""Build the bounded CRM troubleshooting graph."""
# '''LangGraph를 통해 실행 흐름 정의'''

from __future__ import annotations

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from agent.execute_mcp import create_execute_mcp_node
from agent.parse_request import parse_request
from agent.routing import route_after_decide, route_after_parse
from agent.state import AgentState


def build_graph(
    decide: Any,
    mcp_client: Any,
    *,
    checkpointer: BaseCheckpointSaver | None = None,
    context_separation: bool = False,
    full_policy: bool = False,
    planner: Any = None,
):
    """Build and compile the CRM troubleshooting graph."""

    execute_mcp = create_execute_mcp_node(
        mcp_client
    )

    schema = AgentState
    parse = parse_request
    planned = full_policy or planner is not None
    if context_separation or planned:
        from agent.context_separation import SeparatedState, observe_execution, parse_separated_turn

        schema = SeparatedState
        parse = parse_separated_turn
        execute_mcp = observe_execution(execute_mcp)
    if planned:
        from agent.full_policy import PolicyState, guard_policy_failures, parse_policy_turn, queue_required, route_required

        schema = PolicyState
        parse = planner if planner is not None else parse_policy_turn
        decide = guard_policy_failures(decide)
    builder = StateGraph(schema)

    builder.add_node(
        "parse_request",
        parse,
    )
    builder.add_node(
        "decide",
        decide,
        **({"input_schema": schema} if context_separation or planned else {}),
    )
    builder.add_node(
        "execute_mcp",
        execute_mcp,
    )

    builder.add_edge(
        START,
        "parse_request",
    )
    if planned:
        builder.add_node("queue_required", queue_required)
        builder.add_conditional_edges(
            "parse_request",
            lambda state: "end" if route_after_parse(state) == "end" else route_required(state),
            {"queue_required": "queue_required", "decide": "decide", "end": END},
        )
        builder.add_edge("queue_required", "execute_mcp")
        builder.add_conditional_edges(
            "execute_mcp", route_required, {"queue_required": "queue_required", "decide": "decide"},
        )
    else:
        builder.add_conditional_edges(
            "parse_request", route_after_parse, {"decide": "decide", "end": END},
        )
        builder.add_edge("execute_mcp", "decide")

    builder.add_conditional_edges(
        "decide",
        route_after_decide,
        {
            "execute_mcp": "execute_mcp",
            "end": END,
        },
    )

    return builder.compile(checkpointer=checkpointer)
