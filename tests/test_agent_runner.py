import asyncio
import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import httpx
from langchain_core.messages import AIMessage, HumanMessage
from openai import APIConnectionError

from agent.runner import main


class AgentRunnerTests(unittest.IsolatedAsyncioTestCase):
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
            patch.dict("os.environ", {"OPENAI_MODEL": "test-model"}),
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
