"""Run the bounded CRM troubleshooting agent."""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any
from uuid import uuid4

from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from openai import APIError

from agent.decide import create_decide_node
from agent.graph import build_graph
from agent.mcp_client import MCPClient
from agent.state import Evidence
from agent.tracing import flush_agent_traces, trace_agent_turn
from dotenv import load_dotenv

load_dotenv()
LOGGER = logging.getLogger(__name__)
RUN_TIMEOUT_SECONDS = 120


@asynccontextmanager
async def agent_runtime(
    checkpointer: BaseCheckpointSaver | None = None,
    *,
    mcp_client: MCPClient | None = None,
) -> AsyncIterator[Any]:
    """Keep one MCP connection and checkpointed graph open."""

    model_name = os.environ["OPENAI_MODEL"]

    model = ChatOpenAI(
        model=model_name,
        max_retries=1,
        timeout=20,
    )

    async with (mcp_client if mcp_client is not None else MCPClient()) as client:
        mcp_tools = await client.list_tools()
        if os.getenv("CRM_WARM_DOCUMENT_SEARCH", "").lower() == "true":
            LOGGER.info("Preparing Salesforce document retrieval")
            await client.warm_document_search()
            LOGGER.info("Salesforce document retrieval is ready")
        context_separation = os.getenv("CRM_CONTEXT_SEPARATION", "true").lower() == "true"
        full_policy = os.getenv("CRM_FULL_POLICY", "").lower() == "true"
        planner = None
        if os.getenv("CRM_LLM_PLANNER", "true").lower() == "true":
            if full_policy:
                raise ValueError("Choose either CRM_LLM_PLANNER or CRM_FULL_POLICY.")
            from agent.planner import create_planner

            planner = create_planner(model, mcp_tools)
        decide_options = {}
        if full_policy or planner is not None:
            from agent.full_policy import POLICY_PROMPT, allow_optional_tools, policy_context

            decide_options = {"context_view": policy_context, "system_prompt": POLICY_PROMPT,
                              "tools_allowed": allow_optional_tools}
        elif context_separation:
            from agent.context_separation import CONTEXT_PROMPT, separated_model_context

            decide_options = {"context_view": separated_model_context, "system_prompt": CONTEXT_PROMPT}

        # create_decide_node는 여기서 호출한다.
        decide = create_decide_node(
            model=model,
            mcp_tools=mcp_tools,
            **decide_options,
        )

        graph = build_graph(
            decide=decide,
            mcp_client=client,
            checkpointer=checkpointer if checkpointer is not None else InMemorySaver(
                serde=JsonPlusSerializer(allowed_msgpack_modules=[Evidence]),
            ),
            context_separation=context_separation,
            full_policy=full_policy,
            planner=planner,
        )
        try:
            yield graph
        finally:
            await flush_agent_traces()


async def run_turn(graph: Any, question: str, config: dict[str, Any]) -> dict[str, Any]:
    try:
        with trace_agent_turn():
            return await asyncio.wait_for(
                graph.ainvoke(
                    {"messages": [HumanMessage(content=question)]},
                    config={**config, "run_name": "Salesforce troubleshooting turn"},
                ),
                timeout=RUN_TIMEOUT_SECONDS,
            )
    finally:
        await flush_agent_traces()


def create_conversation(graph: Any) -> Callable[[str], Awaitable[dict[str, Any]]]:
    """Run sequential turns against an isolated conversation checkpoint."""
    config = {
        "configurable": {"thread_id": uuid4().hex},
        "recursion_limit": 15,
    }
    completed_checkpoint = None
    turn_lock = asyncio.Lock()

    async def ask(question: str) -> dict[str, Any]:
        nonlocal completed_checkpoint
        async with turn_lock:
            try:
                result = await run_turn(graph, question, completed_checkpoint or config)
            except (TimeoutError, APIError):
                if completed_checkpoint is None:
                    config["configurable"]["thread_id"] = uuid4().hex
                raise

            # Resume from the last completed turn if a later turn only partially runs.
            snapshot = await graph.aget_state(config)
            completed_checkpoint = {**config, **snapshot.config}
            return result

    return ask


@asynccontextmanager
async def agent_session() -> AsyncIterator[Callable[[str], Awaitable[dict[str, Any]]]]:
    """Keep one conversation open for the CLI."""
    async with agent_runtime() as graph:
        yield create_conversation(graph)


async def run_agent(question: str) -> dict[str, Any]:
    """Run a single question in its own session."""
    async with agent_session() as ask:
        return await ask(question)


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    print("Type /exit to end the session.")
    async with agent_session() as ask:
        while True:
            try:
                question = (await asyncio.to_thread(input, "Question: ")).strip()
            except EOFError:
                break
            if question == "/exit":
                break
            if question:
                try:
                    result = await ask(question)
                except TimeoutError:
                    print("The request timed out. Please try again.")
                    continue
                except APIError:
                    print("The OpenAI request failed. Please try again.")
                    continue
                print(f"\n{result['messages'][-1].text}\n")


if __name__ == "__main__":
    asyncio.run(main())
