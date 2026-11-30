import unittest

from langchain_core.messages import AIMessage, HumanMessage

from agent.parse_request import extract_case_id, parse_request
from agent.routing import route_after_parse


def make_state(question: str) -> dict:
    return {
        "messages": [HumanMessage(content=question)],
        "case_id": None,
        "evidence": [],
        "attempted_calls": set(),
        "tool_call_count": 0,
    }


class ParseRequestTests(unittest.TestCase):
    def test_extracts_salesforce_case_id(self):
        case_id = "500000000000001AAA"
        self.assertEqual(
            extract_case_id(f"{case_id} Case를 확인해줘"),
            case_id,
        )

    def test_empty_question_returns_ai_message_and_ends(self):
        state = make_state("   ")
        update = parse_request(state)
        state.update(update)

        self.assertIsNone(update["case_id"])
        self.assertIsInstance(update["messages"][0], AIMessage)
        self.assertEqual(route_after_parse(state), "end")

    def test_non_empty_question_routes_to_decide(self):
        state = make_state("Email-to-Case 설정 방법은?")
        update = parse_request(state)
        state.update(update)

        self.assertIsNone(update["case_id"])
        self.assertEqual(route_after_parse(state), "decide")


if __name__ == "__main__":
    unittest.main()
