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
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from agent.decide import create_decide_node
from agent.graph import build_graph
from agent.mcp_client import MCPClient
from agent.state import Evidence
from dotenv import load_dotenv

load_dotenv()
RUN_TIMEOUT_SECONDS = 120


@asynccontextmanager
async def agent_session() -> AsyncIterator[Callable[[str], Awaitable[dict[str, Any]]]]:
    """Keep one MCP connection, graph, and conversation for a session."""

    model_name = os.environ["OPENAI_MODEL"]

    model = ChatOpenAI(
        model=model_name,
        max_retries=1,
        timeout=20,
    )

    async with MCPClient() as mcp_client:
        mcp_tools = await mcp_client.list_tools()

        # create_decide_node는 여기서 호출한다.
        decide = create_decide_node(
            model=model,
            mcp_tools=mcp_tools,
        )

        graph = build_graph(
            decide=decide,
            mcp_client=mcp_client,
            checkpointer=InMemorySaver(
                serde=JsonPlusSerializer(allowed_msgpack_modules=[Evidence]),
            ),
        )
        config = {
            "configurable": {"thread_id": uuid4().hex},
            "recursion_limit": 15,
        }

        async def ask(question: str) -> dict[str, Any]:
            return await asyncio.wait_for(
                graph.ainvoke(
                    {"messages": [HumanMessage(content=question)]},
                    config=config,
                ),
                timeout=RUN_TIMEOUT_SECONDS,
            )

        yield ask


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
                result = await ask(question)
                print(f"\n{result['messages'][-1].text}\n")


if __name__ == "__main__":
    asyncio.run(main())
