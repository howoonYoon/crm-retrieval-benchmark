import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from agent.full_policy import required_outcomes, route_required
from agent.graph import build_graph
from agent.planner import Investigation, Read, compile_reads, create_planner
from agent.runner import create_conversation


A, B = "500000000000001AAA", "500000000000002AAA"
TOOLS = {"get_case_record", "get_error_logs", "get_assignment_rules", "search_documents"}


def read(tool, *ids, **kwargs):
    return Read(tool=tool, case_ids=list(ids), **{
        "occurred_at": None, "log_id": None, "query": None, "strategy": None, **kwargs,
    })


def plan(*reads, intent="current_state"):
    return Investigation(intent=intent, needs_scope=False, reads=list(reads))


class PlannerTests(unittest.IsolatedAsyncioTestCase):
    def test_scopes_deduplication_and_budget(self):
        reads = plan(read("get_case_record", A, B), read("get_case_record", A),
                     read("get_assignment_rules"))
        self.assertEqual(compile_reads(reads, [A, B], set(), TOOLS), [
            {"tool": "get_case_record", "args": {"case_id": A}},
            {"tool": "get_case_record", "args": {"case_id": B}},
            {"tool": "get_assignment_rules", "args": {}},
        ])
        reads.reads.append(read("get_error_logs", A, B))
        with self.assertRaises(ValueError):
            compile_reads(reads, [A, B], set(), TOOLS)

    def test_invalid_scopes_are_not_dispatched(self):
        for item in [read("get_case_record"), read("get_error_logs", B),
                     read("get_error_logs", A, occurred_at="2026-12-14T01:00"),
                     read("get_apex_log_body", log_id="07L000000000001AAA")]:
            with self.subTest(item=item), self.assertRaises(ValueError):
                compile_reads(plan(item), [A], set(), TOOLS | {"get_apex_log_body"})

    def test_previous_turn_and_wrong_arguments_do_not_cover_a_read(self):
        state = {"policy_plan": {"turn_id": "now", "required": [
            {"tool": "get_case_record", "args": {"case_id": B}},
        ]}, "turn_observations": [
            {"turn_id": turn, "tool": "get_case_record", "arguments": {"case_id": case},
             "result": {"status": "success"}} for turn, case in [("then", B), ("now", A)]
        ]}
        self.assertEqual(route_required(state), "queue_required")
        self.assertIsNone(required_outcomes(state)[0]["status"])

    async def test_plan_runs_before_decision_and_history_requires_no_calls(self):
        model = Mock()
        model.with_structured_output.return_value.ainvoke = AsyncMock(side_effect=[
            plan(read("get_case_record", A, B)),
            plan(intent="historical_follow_up"),
            plan(read("get_case_record", B), intent="recheck"),
        ])
        planner = create_planner(model, [SimpleNamespace(name=name) for name in TOOLS])
        client = AsyncMock()
        client.call_tool.side_effect = [
            SimpleNamespace(is_error=False, structured_content={"status": "ok", "record": {"Id": A}}),
            TimeoutError(),
            SimpleNamespace(is_error=False, structured_content={"status": "ok", "record": {"Id": B}}),
        ]
        outcomes = []

        async def decide(state):
            outcomes.append([item["status"] for item in required_outcomes(state)])
            return {"messages": [AIMessage(content="Done")]}

        graph = build_graph(decide, client, planner=planner, checkpointer=InMemorySaver())
        ask = create_conversation(graph)
        await ask(f"Compare {A} and {B}")
        history = await ask("What did we see?")
        self.assertFalse(history["policy_plan"]["allow_optional_tools"])
        await ask("Retry the second one")
        self.assertEqual(outcomes, [["success", "timeout"], [], ["success"]])
        self.assertEqual([call.args[1]["case_id"] for call in client.call_tool.await_args_list], [A, B, B])
