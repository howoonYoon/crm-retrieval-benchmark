import unittest

from langchain_core.messages import AIMessage, HumanMessage

from agent.routing import route_after_decide


class AgentRoutingTests(unittest.TestCase):
    def test_tool_call_routes_to_execute_mcp(self):
        state = {
            "messages": [
                HumanMessage(content="Case를 확인해줘"),
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "get_case_record",
                            "args": {"case_id": "500000000000001AAA"},
                            "id": "call-1",
                        }
                    ],
                ),
            ]
        }

        self.assertEqual(route_after_decide(state), "execute_mcp")

    def test_text_response_routes_to_end(self):
        state = {
            "messages": [
                HumanMessage(content="이 Case를 확인해줘"),
                AIMessage(content="확인할 Case ID를 알려주세요."),
            ]
        }

        self.assertEqual(route_after_decide(state), "end")


if __name__ == "__main__":
    unittest.main()
