import unittest

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from agent.graph import build_graph
from agent.state import Evidence


def initial_state(question: str) -> dict:
    return {
        "messages": [HumanMessage(content=question)],
        "case_id": None,
        "evidence": [],
        "attempted_calls": set(),
        "tool_call_count": 0,
    }


class FailingClient:
    async def call_tool(self, name, arguments):
        raise AssertionError("MCP should not be called")


class AgentGraphTests(unittest.IsolatedAsyncioTestCase):
    async def test_empty_question_ends_before_decide(self):
        async def decide(_state):
            raise AssertionError("decide should not be called")

        graph = build_graph(decide, FailingClient())
        result = await graph.ainvoke(initial_state("   "))

        self.assertIsInstance(result["messages"][-1], AIMessage)
        self.assertIn("question", result["messages"][-1].content.lower())

    async def test_tool_result_returns_to_decide_then_ends(self):
        case_id = "500000000000001AAA"

        class CaseClient:
            async def call_tool(self, name, arguments):
                return type(
                    "Result",
                    (),
                    {
                        "is_error": False,
                        "structured_content": {
                            "status": "ok",
                            "record": {
                                "Id": case_id,
                                "CaseNumber": "00001042",
                                "Status": "New",
                                "Priority": "High",
                            },
                        },
                        "content": [],
                    },
                )()

        async def decide(state):
            if isinstance(state["messages"][-1], ToolMessage):
                return {
                    "messages": [AIMessage(content="Case status is New.")]
                }

            return {
                "messages": [
                    AIMessage(
                        content="",
                        tool_calls=[
                            {
                                "name": "get_case_record",
                                "args": {"case_id": case_id},
                                "id": "call-1",
                            }
                        ],
                    )
                ]
            }

        checkpointer = InMemorySaver(
            serde=JsonPlusSerializer(allowed_msgpack_modules=[Evidence]),
        )
        graph = build_graph(decide, CaseClient(), checkpointer=checkpointer)
        config = {"configurable": {"thread_id": "case-conversation"}}
        state = initial_state(f"{case_id} Case 상태는?")
        result = await graph.ainvoke(state, config=config)

        self.assertEqual(result["tool_call_count"], 1)
        self.assertEqual(len(result["evidence"]), 1)
        self.assertEqual(result["messages"][-1].content, "Case status is New.")

        follow_up = await graph.ainvoke(
            {"messages": [HumanMessage(content="Can you check again?")]},
            config=config,
        )
        self.assertEqual(follow_up["case_id"], case_id)
        self.assertEqual(follow_up["tool_call_count"], 1)
        self.assertEqual(len(follow_up["messages"]), 8)
        self.assertEqual(follow_up["messages"][-1].content, "Case status is New.")


if __name__ == "__main__":
    unittest.main()
