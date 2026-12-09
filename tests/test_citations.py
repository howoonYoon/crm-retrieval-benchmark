import json
import unittest
from unittest.mock import AsyncMock, Mock

from langchain_core.messages import AIMessage, HumanMessage

from agent.citations import UNVERIFIED_ANSWER
from agent.decide import create_decide_node
from agent.parse_request import parse_request
from agent.state import Evidence


class CitationTests(unittest.IsolatedAsyncioTestCase):
    async def test_follow_up_cites_only_tool_evidence_and_clears_it_on_case_change(self):
        url = "https://example.com/guide#page=42"
        evidence = [
            Evidence(
                evidence_type="document",
                summary="Flow setup guidance",
                source_ref=url,
                data={"evidence_id": "docs:guide", "title": "Flow Guide", "url": url},
            ),
            Evidence(evidence_type="log", summary="Flow failed", source_ref="crm-log-0001"),
        ]
        model = Mock()
        model.bind_tools.return_value.ainvoke = AsyncMock(return_value=AIMessage(content=json.dumps({
            "answer": "Check the flow settings.",
            "source_ids": ["docs:guide", "crm-log-0001", "crm-log-fake", "docs:guide"],
        })))
        decide = create_decide_node(model, [])
        state = {
            "case_id": "500000000000001AAA",
            "messages": [HumanMessage(content="What next?")],
            "evidence": evidence,
        }
        state.update(parse_request(state))
        response = await decide(state)
        self.assertEqual(
            response["messages"][0].content,
            f"Check the flow settings.\n\n### Sources\n- [Flow Guide](<{url}>)\n- crm-log-0001",
        )

        state["messages"].extend([response["messages"][0], HumanMessage(content="Check Case 500000000000002AAA")])
        state.update(parse_request(state))
        response = await decide(state)
        self.assertEqual(response["messages"][0].content, "Check the flow settings.")
        model_messages = model.bind_tools.return_value.ainvoke.await_args.args[0]
        self.assertEqual(model_messages[-2].text, "Check the flow settings.")

    async def test_model_generated_link_is_not_displayed(self):
        model = Mock()
        model.bind_tools.return_value.ainvoke = AsyncMock(return_value=AIMessage(content=json.dumps({
            "answer": "Read [this guide](https://example.com/invented).",
            "source_ids": [],
        })))
        model.ainvoke = AsyncMock(return_value=model.bind_tools.return_value.ainvoke.return_value)
        decide = create_decide_node(model, [])
        state = {"case_id": None, "messages": [HumanMessage(content="Help")], "evidence": []}
        state.update(parse_request(state))
        response = await decide(state)
        self.assertEqual(response["messages"][0].content, UNVERIFIED_ANSWER)
        model.ainvoke.assert_awaited_once()

    async def test_missing_source_ids_gets_one_retry(self):
        model = Mock()
        model.bind_tools.return_value.ainvoke = AsyncMock(
            return_value=AIMessage(content='{"answer": "Check the flow."}')
        )
        model.ainvoke = AsyncMock(
            return_value=AIMessage(content='{"answer": "Check the flow.", "source_ids": []}')
        )
        state = {"messages": [HumanMessage(content="What should I check next?")]}
        state.update(parse_request(state))
        result = await create_decide_node(model, [])(state)
        self.assertEqual(result["messages"][0].text, "Check the flow.")
        model.ainvoke.assert_awaited_once()
