import unittest
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from openai import RateLimitError
import httpx

from agent.graph import build_graph
from backend.api import app


class ChatAPITests(unittest.TestCase):
    def test_failures_are_explained_and_chat_can_continue(self):
        case_id = "500000000000001AAA"

        async def decide(state):
            last = state["messages"][-1]
            if last.text == "Rate limited":
                response = httpx.Response(429, request=httpx.Request("POST", "https://example.com"))
                raise RateLimitError("limit", response=response, body=None)
            if last.text.startswith("Check Case"):
                return {"messages": [AIMessage(content="", tool_calls=[{
                    "name": "get_case_record", "args": {"case_id": case_id}, "id": last.id,
                }])]}
            return {"messages": [AIMessage(content="Lookup complete." if isinstance(last, ToolMessage) else "Ready.")]}

        @asynccontextmanager
        async def runtime():
            mcp = SimpleNamespace(call_tool=AsyncMock(side_effect=[
                SimpleNamespace(is_error=False, structured_content={"status": "error", "error_code": code})
                for code in ("case_not_found", "salesforce_authentication_failed", "salesforce_timeout")
            ]))
            yield build_graph(decide, mcp, checkpointer=InMemorySaver())

        with patch("backend.api.agent_runtime", runtime), TestClient(app) as client:
            with self.assertLogs("uvicorn.error", level="INFO") as logs:
                missing = client.post("/chat", json={"question": f"Check Case {case_id}"})
                session = {"session_id": missing.json()["session_id"]}
                auth = client.post("/chat", json={**session, "question": f"Check Case {case_id} again"})
                timed_out = client.post("/chat", json={**session, "question": f"Check Case {case_id} for a third time"})
                limited = client.post("/chat", json={**session, "question": "Rate limited"})
                recovered = client.post("/chat", json={**session, "question": "Continue"})
            self.assertIn("Case not found", missing.json()["answer"])
            self.assertIn("Salesforce authentication failed", auth.json()["answer"])
            self.assertIn("The Salesforce request timed out", timed_out.json()["answer"])
            self.assertEqual(limited.status_code, 429)
            self.assertEqual(recovered.json()["answer"], "Ready.")
            self.assertTrue(any("status=429 duration_ms=" in line for line in logs.output))
            self.assertTrue(any("status=200 duration_ms=" in line for line in logs.output))

    def test_follow_up_keeps_case_and_new_session_is_isolated(self):
        case_id = "500000000000001AAA"

        async def decide(state):
            return {"messages": [AIMessage(content=state["case_id"] or "No Case selected.")]}

        @asynccontextmanager
        async def runtime():
            yield build_graph(decide, Mock(), checkpointer=InMemorySaver())

        with patch("backend.api.agent_runtime", runtime), TestClient(app) as client:
            first = client.post("/chat", json={"question": f"Check Case {case_id}"})
            self.assertEqual(first.status_code, 200)
            session_id = first.json()["session_id"]
            follow_up = client.post("/chat", json={"question": "What next?", "session_id": session_id})
            self.assertEqual(follow_up.json(), {"answer": case_id, "session_id": session_id})

            new_session = client.post("/chat", json={"question": "What next?"})
            self.assertEqual(new_session.json()["answer"], "No Case selected.")
            self.assertNotEqual(new_session.json()["session_id"], session_id)
            self.assertEqual(client.post("/chat", json={"question": "   "}).status_code, 422)
            missing = client.post("/chat", json={"question": "What next?", "session_id": str(uuid4())})
            self.assertEqual(missing.status_code, 404)
