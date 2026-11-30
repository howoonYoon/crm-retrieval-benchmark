import unittest

from langchain_core.messages import HumanMessage

from agent.state import AgentState


class AgentStateTests(unittest.TestCase):
    def test_initial_state_has_no_tool_attempts(self):
        state: AgentState = {
            "messages": [HumanMessage(content="Case 오류를 분석해줘")],
            "case_id": None,
            "evidence": [],
            "attempted_calls": set(),
            "tool_call_count": 0,
        }

        self.assertEqual(state["tool_call_count"], 0)
        self.assertEqual(state["attempted_calls"], set())
        self.assertIsNone(state["case_id"])


if __name__ == "__main__":
    unittest.main()
