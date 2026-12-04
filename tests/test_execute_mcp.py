import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage

from agent.execute_mcp import (
    MAX_TOOL_CALLS,
    create_execute_mcp_node,
    make_call_key,
)


CASE_ID = "500000000000001AAA"


class FakeMCPClient:
    def __init__(self, result):
        self.result = result
        self.calls = []

    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        return self.result


class SlowMCPClient:
    async def call_tool(self, name, arguments):
        await asyncio.sleep(0.1)


def tool_call_message(name: str, args: dict) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": "call-1"}],
    )


def make_state(message: AIMessage, **updates) -> dict:
    state = {
        "messages": [HumanMessage(content="질문"), message],
        "case_id": CASE_ID,
        "evidence": [],
        "attempted_calls": set(),
        "tool_call_count": 0,
    }
    state.update(updates)
    return state


class ExecuteMCPTests(unittest.IsolatedAsyncioTestCase):
    async def test_comparison_allows_second_named_case_but_rejects_unlisted_case(self):
        second, unlisted = "500000000000002AAA", "500000000000003AAA"
        client = FakeMCPClient(SimpleNamespace(
            is_error=False, structured_content={"status": "ok", "record": {"Id": second}},
        ))
        execute = create_execute_mcp_node(client)
        for case_id, status in ((second, "success"), (unlisted, "rejected")):
            message = tool_call_message("get_case_record", {"case_id": case_id})
            result = await execute(make_state(message, case_ids=[CASE_ID, second]))
            self.assertEqual(json.loads(result["messages"][0].content)["status"], status)
        self.assertEqual(client.calls, [("get_case_record", {"case_id": second})])

    async def test_successful_call_adds_evidence_and_attempt(self):
        client = FakeMCPClient(
            SimpleNamespace(
                is_error=False,
                structured_content={
                    "status": "ok",
                    "record": {
                        "Id": CASE_ID,
                        "CaseNumber": "00001042",
                        "Status": "New",
                        "Priority": "High",
                    },
                },
                content=[],
            )
        )
        message = tool_call_message(
            "get_case_record",
            {"case_id": CASE_ID},
        )
        execute = create_execute_mcp_node(client)

        update = await execute(make_state(message))

        self.assertEqual(update["tool_call_count"], 1)
        self.assertEqual(len(update["evidence"]), 1)
        self.assertEqual(update["evidence"][0]["evidence_type"], "case")
        self.assertEqual(len(update["attempted_calls"]), 1)
        self.assertEqual(len(client.calls), 1)

    async def test_duplicate_call_is_rejected_and_counted(self):
        client = FakeMCPClient(None)
        args = {"query": "Email-to-Case"}
        normalized_args = {**args, "strategy": "hybrid_rrf"}
        message = tool_call_message("search_documents", args)
        execute = create_execute_mcp_node(client)
        state = make_state(
            message,
            attempted_calls={
                make_call_key("search_documents", normalized_args)
            },
            tool_call_count=1,
        )

        update = await execute(state)
        payload = json.loads(update["messages"][0].content)

        self.assertEqual(payload["status"], "rejected")
        self.assertEqual(update["tool_call_count"], 2)
        self.assertEqual(client.calls, [])

    async def test_document_search_defaults_to_hybrid_rrf(self):
        client = FakeMCPClient(
            SimpleNamespace(
                is_error=False,
                structured_content={"status": "ok", "evidence": []},
                content=[],
            )
        )
        message = tool_call_message(
            "search_documents",
            {"query": "Email-to-Case"},
        )
        execute = create_execute_mcp_node(client)

        await execute(make_state(message))

        self.assertEqual(
            client.calls,
            [
                (
                    "search_documents",
                    {
                        "query": "Email-to-Case",
                        "strategy": "hybrid_rrf",
                    },
                )
            ],
        )

    async def test_error_logs_can_search_recent_errors_without_case_id(self):
        client = FakeMCPClient(
            SimpleNamespace(
                is_error=False,
                structured_content={"status": "ok", "logs": []},
                content=[],
            )
        )
        message = tool_call_message("get_error_logs", {})
        execute = create_execute_mcp_node(client)

        update = await execute(make_state(message, case_id=None))
        payload = json.loads(update["messages"][0].content)

        self.assertEqual(payload["status"], "empty")
        self.assertEqual(update["tool_call_count"], 1)
        self.assertEqual(client.calls, [("get_error_logs", {})])

    async def test_limit_rejection_does_not_exceed_limit(self):
        client = FakeMCPClient(None)
        message = tool_call_message(
            "search_documents",
            {"query": "Case"},
        )
        execute = create_execute_mcp_node(client)

        update = await execute(
            make_state(message, tool_call_count=MAX_TOOL_CALLS)
        )
        payload = json.loads(update["messages"][0].content)

        self.assertEqual(payload["status"], "rejected")
        self.assertEqual(update["tool_call_count"], MAX_TOOL_CALLS)
        self.assertEqual(client.calls, [])

    async def test_invalid_schema_is_distinguished(self):
        client = FakeMCPClient(
            SimpleNamespace(
                is_error=False,
                structured_content={"status": "ok"},
                content=[],
            )
        )
        message = tool_call_message(
            "get_case_record",
            {"case_id": CASE_ID},
        )
        execute = create_execute_mcp_node(client)

        update = await execute(make_state(message))
        payload = json.loads(update["messages"][0].content)

        self.assertEqual(payload["status"], "invalid_schema")
        self.assertEqual(update["tool_call_count"], 1)

    async def test_timeout_is_distinguished(self):
        message = tool_call_message(
            "search_documents",
            {"query": "Case"},
        )
        execute = create_execute_mcp_node(SlowMCPClient())

        state = make_state(message)
        state["messages"][0].id = "test-turn"
        with self.assertLogs("agent.execute_mcp", level="INFO") as logs:
            with patch("agent.execute_mcp.TOOL_TIMEOUT_SECONDS", 0.01):
                update = await execute(state)

        payload = json.loads(update["messages"][0].content)
        self.assertEqual(payload["status"], "timeout")
        self.assertEqual(update["tool_call_count"], 1)
        self.assertEqual(len(logs.output), 1)
        self.assertRegex(
            logs.output[0],
            r"turn=test-turn tool='search_documents' strategy=hybrid_rrf "
            r"status=timeout duration_ms=\d+\.\d$",
        )
        self.assertNotIn("Case", logs.output[0])

    async def test_mcp_error_is_distinguished(self):
        client = FakeMCPClient(
            SimpleNamespace(
                is_error=True,
                structured_content=None,
                content=["server failed"],
            )
        )
        message = tool_call_message(
            "search_documents",
            {"query": "Case"},
        )
        execute = create_execute_mcp_node(client)

        update = await execute(make_state(message))
        payload = json.loads(update["messages"][0].content)

        self.assertEqual(payload["status"], "tool_error")
        self.assertEqual(update["tool_call_count"], 1)

    async def test_empty_result_is_distinguished(self):
        client = FakeMCPClient(
            SimpleNamespace(
                is_error=False,
                structured_content={"status": "ok", "logs": []},
                content=[],
            )
        )
        message = tool_call_message(
            "get_error_logs",
            {"case_id": CASE_ID},
        )
        execute = create_execute_mcp_node(client)

        update = await execute(make_state(message))
        payload = json.loads(update["messages"][0].content)

        self.assertEqual(payload["status"], "empty")
        self.assertEqual(update["tool_call_count"], 1)


if __name__ == "__main__":
    unittest.main()
