import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from langchain_core.messages import AIMessage, ToolMessage
from langsmith import Client

from agent.graph import build_graph
from agent.runner import run_turn
from agent.tracing import redact_run_details


class AgentTracingTests(unittest.IsolatedAsyncioTestCase):
    async def test_trace_records_tool_diagnostics_without_payloads(self):
        sentinel = "sensitive-example"

        async def decide(state):
            if isinstance(state["messages"][-1], ToolMessage):
                return {"messages": [AIMessage(content=sentinel)]}
            if state["messages"][-1].text == "Trigger an error":
                raise RuntimeError(sentinel)
            return {"messages": [AIMessage(content="", tool_calls=[{
                "name": "search_documents", "args": {"query": sentinel, "strategy": "bm25"}, "id": "search",
            }])]}

        mcp = SimpleNamespace(call_tool=AsyncMock(return_value=SimpleNamespace(
            is_error=False, structured_content={"status": "ok", "evidence": []},
        )))
        client = Client(
            api_url="http://127.0.0.1:1",
            api_key="test-key",
            hide_inputs=True,
            hide_outputs=True,
            hide_metadata=True,
            omit_traced_runtime_info=True,
            process_buffered_run_ops=redact_run_details,
            run_ops_buffer_size=100,
            info={"batch_ingest_config": {
                "use_multipart_endpoint": False,
                "size_limit": 100,
                "scale_up_nthreads_limit": 0,
                "scale_up_qsize_trigger": 200,
            }},
            tracing_mode="langsmith",
        )
        with (
            patch.dict(os.environ, {"LANGSMITH_TRACING": "true", "LANGSMITH_PROJECT": "test-project"}),
            patch("agent.tracing.tracing_client", return_value=client),
            patch.object(Client, "_post_batch_ingest_runs") as sent,
        ):
            graph = build_graph(decide, mcp)
            await run_turn(graph, sentinel, {})
            with self.assertRaisesRegex(RuntimeError, sentinel):
                await run_turn(graph, "Trigger an error", {})

        self.assertTrue(sent.called)
        packets = [json.loads(call.args[0]) for call in sent.call_args_list]
        self.assertNotIn(sentinel, json.dumps(packets))
        runs = [run for packet in packets for kind in ("post", "patch") for run in packet.get(kind, [])]
        self.assertTrue(any(run.get("session_name") == "test-project" for run in runs))
        self.assertTrue(any(run.get("name") == "Salesforce troubleshooting turn" and run.get("end_time") for run in runs))
        self.assertTrue(any(run.get("error") == "Run failed." for run in runs))
        self.assertTrue(any(
            {"tool:search_documents", "strategy:bm25", "status:empty"}.issubset(run.get("tags") or [])
            for run in runs
        ))
