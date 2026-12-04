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
    def test_restores_evidence_from_legacy_redis_checkpoint(self):
        case_id = "500000000000001AAA"
        state = make_state("What is its status?")
        state["case_id"] = case_id
        evidence = {
            "evidence_type": "case",
            "source_ref": case_id,
            "summary": "Case is New",
            "data": {"Id": case_id, "Status": "New"},
        }
        state["evidence"] = [
            {"lc": 2, "type": "constructor", "id": ["agent", "state", "Evidence"], "kwargs": evidence}
        ]
        self.assertEqual(parse_request(state)["evidence"], [evidence])

    def test_comparison_keeps_both_named_cases_for_a_follow_up(self):
        first, second = "500000000000001AAA", "500000000000002AAA"
        state = make_state(f"Compare {first} and {second} ({first} again).")
        state.update(parse_request(state))
        self.assertEqual(state["case_ids"], [first, second])
        state["messages"] = [HumanMessage(content="What differs?")]
        self.assertEqual(parse_request(state)["case_ids"], [first, second])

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
