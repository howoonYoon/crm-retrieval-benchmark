import asyncio
import io
import json
import os
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from langchain_core.messages import AIMessage, HumanMessage
from openai import APIConnectionError

from agent.runner import agent_runtime, create_conversation, main
from agent.mcp_client import MCPClient


class AgentRunnerTests(unittest.IsolatedAsyncioTestCase):
    async def test_default_runtime_checks_planned_reads_before_answering(self):
        from agent.planner import Investigation

        client = AsyncMock()
        client.__aenter__.return_value = client
        client.list_tools.return_value = [SimpleNamespace(name="get_error_logs", description="", input_schema={})]
        client.call_tool.return_value = SimpleNamespace(
            is_error=False, structured_content={"status": "ok", "logs": []},
        )
        with (
            patch.dict(os.environ, {"OPENAI_MODEL": "test-model", "CRM_WARM_DOCUMENT_SEARCH": "false"}),
            patch("agent.runner.ChatOpenAI") as model,
        ):
            for name in ("CRM_LLM_PLANNER", "CRM_FULL_POLICY", "CRM_CONTEXT_SEPARATION"):
                os.environ.pop(name, None)
            model.return_value.with_structured_output.return_value.ainvoke = AsyncMock(
                return_value=Investigation(intent="live_diagnosis", needs_scope=False, reads=[{
                    "tool": "get_error_logs", "case_ids": [], "occurred_at": None,
                    "log_id": None, "query": None, "strategy": None,
                }])
            )
            answer = AsyncMock(return_value=AIMessage(content='{"answer":"No matches.","source_ids":[]}'))
            model.return_value.bind_tools.return_value.ainvoke = answer
            async with agent_runtime(mcp_client=client) as graph:
                await create_conversation(graph)("Check recent Salesforce errors")
        client.call_tool.assert_awaited_once_with("get_error_logs", {})
        context = json.loads(answer.await_args.args[0][1].text.split("\n", 1)[1])
        self.assertEqual(context["policy"]["intent"], "live_diagnosis")
        self.assertEqual(context["required_execution"][0]["status"], "empty")

    async def test_react_selects_reads_and_sees_separate_history(self):
        case_id = "500000000000001AAA"
        client = AsyncMock()
        client.__aenter__.return_value = client
        client.list_tools.return_value = []
        client.call_tool.return_value = SimpleNamespace(
            is_error=False, structured_content={"status": "ok", "logs": []},
        )
        answer = AIMessage(content=json.dumps({"answer": "No matches.", "source_ids": []}))
        with (
            patch.dict(os.environ, {"OPENAI_MODEL": "test-model", "CRM_WARM_DOCUMENT_SEARCH": "false"}),
            patch("agent.runner.ChatOpenAI") as model,
        ):
            os.environ.pop("CRM_FULL_POLICY", None)
            os.environ["CRM_LLM_PLANNER"] = "false"
            os.environ.pop("CRM_CONTEXT_SEPARATION", None)
            invoke = AsyncMock(side_effect=[
                AIMessage(content="", tool_calls=[{
                    "name": "get_error_logs", "args": {"case_id": case_id}, "id": "read",
                }]), answer, answer,
            ])
            model.return_value.bind_tools.return_value.ainvoke = invoke
            async with agent_runtime(mcp_client=client) as graph:
                ask = create_conversation(graph)
                await ask(f"Check error logs for {case_id}")
                await ask("What did that lookup show?")

        def context(index):
            messages = invoke.await_args_list[index].args[0]
            return json.loads(messages[1].text.split("\n", 1)[1])

        self.assertEqual(context(0)["tool_call_count"], 0)
        self.assertNotIn("policy", context(0))
        self.assertEqual(context(2)["current_turn_evidence"], [])
        self.assertEqual(context(2)["historical_observations"][0]["result"]["status"], "empty")
        self.assertEqual(context(2)["case_id"], case_id)
        client.call_tool.assert_awaited_once_with("get_error_logs", {"case_id": case_id})

    async def test_service_warms_retrieval_before_starting_the_graph(self):
        with (
            patch.dict("os.environ", {"OPENAI_MODEL": "test-model", "CRM_WARM_DOCUMENT_SEARCH": "true"}),
            patch("agent.runner.ChatOpenAI"),
            patch("agent.runner.MCPClient") as mcp_client,
        ):
            active = mcp_client.return_value.__aenter__.return_value
            active.list_tools = AsyncMock(return_value=[])
            active.warm_document_search = AsyncMock()
            async with agent_runtime():
                active.warm_document_search.assert_awaited_once()

    async def test_warmup_uses_the_active_worker_and_requires_results(self):
        client = MCPClient()
        response = SimpleNamespace(is_error=False, structured_content={"evidence": [{"doc_id": "doc"}]})
        client.client = SimpleNamespace(call_tool=AsyncMock(return_value=response))
        await client.warm_document_search()
        name, args = client.client.call_tool.await_args.args
        self.assertEqual(name, "search_documents")
        self.assertEqual(args["strategy"], "hybrid_rrf")
        self.assertEqual(client.client.call_tool.await_args.kwargs["read_timeout_seconds"], 180)
        response.structured_content["evidence"] = []
        with self.assertRaisesRegex(RuntimeError, "during service startup"):
            await client.warm_document_search()

    async def test_cli_recovers_from_timeout_and_openai_error(self):
        case_id = "500000000000001AAA"

        async def decide(state):
            question = state["messages"][-1].text
            if question == "timeout":
                await asyncio.sleep(10)
            if question == "api error":
                raise APIConnectionError(request=httpx.Request("POST", "https://example.com"))
            if question == "follow-up":
                self.assertEqual(state["case_id"], case_id)
                self.assertEqual(
                    [message.text for message in state["messages"] if isinstance(message, HumanMessage)],
                    [case_id, "follow-up"],
                )
            return {"messages": [AIMessage(content=f"Answered {question}")]}

        output = io.StringIO()
        with (
            patch.dict("os.environ", {"OPENAI_MODEL": "test-model", "CRM_LLM_PLANNER": "false"}),
            patch("agent.runner.ChatOpenAI"),
            patch("agent.runner.MCPClient") as mcp_client,
            patch("agent.runner.create_decide_node", return_value=decide),
            patch("agent.runner.RUN_TIMEOUT_SECONDS", 0.5),
            patch("builtins.input", side_effect=[case_id, "timeout", "api error", "follow-up", "/exit"]) as prompt,
            redirect_stdout(output),
        ):
            mcp_client.return_value.__aenter__.return_value.list_tools.return_value = []
            await main()

        self.assertEqual(prompt.call_count, 5)
        self.assertIn("The request timed out.", output.getvalue())
        self.assertIn("The OpenAI request failed.", output.getvalue())
        self.assertIn("Answered follow-up", output.getvalue())
