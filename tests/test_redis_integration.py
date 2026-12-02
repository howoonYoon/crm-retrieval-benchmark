import os
import unittest
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from openai import APIConnectionError
from redis import Redis
import httpx

from agent.graph import build_graph
from backend.api import app
from search_documents import DocumentSearchService


class DocumentCacheTests(unittest.TestCase):
    def test_cache_hit_skips_retrieval_and_different_search_sizes_miss(self):
        stored = {}
        cache = Mock()
        cache.get.side_effect = stored.get
        cache.set.side_effect = lambda key, value, **_: stored.update({key: value})

        search = DocumentSearchService(result_cache=cache)
        first = search.search_documents("Email-to-Case", strategy="bm25", top_k=1)
        with patch.object(search, "_get_retriever", wraps=search._get_retriever) as retriever:
            self.assertEqual(search.search_documents("Email-to-Case", strategy="bm25", top_k=1), first)
            retriever.assert_not_called()
            search.search_documents("Email-to-Case", strategy="bm25", top_k=2)
            retriever.assert_called_once_with("bm25")
        self.assertEqual(cache.set.call_count, 2)
        self.assertEqual(cache.set.call_args.kwargs["ex"], 900)


@unittest.skipUnless(os.getenv("TEST_REDIS_URL"), "requires a Redis 8 test server")
class RedisIntegrationTests(unittest.TestCase):
    def test_document_cache_survives_search_service_restart(self):
        with Redis.from_url(os.environ["TEST_REDIS_URL"]) as redis:
            first = DocumentSearchService(result_cache=redis)
            query = f"Email-to-Case {uuid4()}"
            expected = first.search_documents(query, strategy="bm25")
            restarted = DocumentSearchService(result_cache=redis)
            with patch.object(restarted, "_get_retriever") as retriever:
                self.assertEqual(restarted.search_documents(query, strategy="bm25"), expected)
                retriever.assert_not_called()

    def test_session_resumes_last_successful_turn_across_app_restarts(self):
        case_id = "500000000000001AAA"

        async def decide(state):
            message = state["messages"][-1]
            if isinstance(message, ToolMessage):
                return {"messages": [AIMessage(content="Case loaded.")]}
            if message.text == "Fail this turn":
                raise APIConnectionError(request=httpx.Request("POST", "https://example.com"))
            if message.text == "Follow up":
                self.assertEqual(state["case_id"], case_id)
                self.assertEqual(len(state["evidence"]), 1)
                self.assertNotIn("Fail this turn", [m.text for m in state["messages"] if isinstance(m, HumanMessage)])
                return {"messages": [AIMessage(content="Case retained.")]}
            return {"messages": [AIMessage(content="", tool_calls=[{
                "name": "get_case_record", "args": {"case_id": case_id}, "id": "load-case",
            }])]}

        @asynccontextmanager
        async def runtime(checkpointer):
            tool = AsyncMock(return_value=SimpleNamespace(
                is_error=False, structured_content={"status": "ok", "record": {"Id": case_id}},
            ))
            yield build_graph(decide, SimpleNamespace(call_tool=tool), checkpointer=checkpointer)

        with (
            patch.dict(os.environ, {"REDIS_URL": os.environ["TEST_REDIS_URL"], "CRM_DATA_SOURCE": "mock"}),
            patch("backend.api.agent_runtime", runtime),
        ):
            with TestClient(app) as client:
                first = client.post("/chat", json={"question": f"Check {case_id}"})
                self.assertEqual(first.status_code, 200, first.text)
                session_id = first.json()["session_id"]
                failed = client.post("/chat", json={"question": "Fail this turn", "session_id": session_id})
                self.assertEqual(failed.status_code, 502, failed.text)

            with TestClient(app) as client:
                follow_up = client.post("/chat", json={"question": "Follow up", "session_id": session_id})
                self.assertEqual(follow_up.json(), {"answer": "Case retained.", "session_id": session_id})
