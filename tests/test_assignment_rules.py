import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import mcp_server  # noqa: E402
from agent.execute_mcp import ALLOWED_TOOL_NAMES  # noqa: E402
from agent.normalize_evidence import normalize_evidence  # noqa: E402
from salesforce_client import parse_assignment_rules  # noqa: E402

RESPONSE = """<?xml version="1.0" encoding="UTF-8"?>
<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/"
 xmlns="http://soap.sforce.com/2006/04/metadata" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<soapenv:Body><readMetadataResponse><result><records xsi:type="AssignmentRules"><fullName>Case</fullName>
<assignmentRule><fullName>Active_Rule</fullName><active>true</active>
<ruleEntry><assignedTo>Technical_Support</assignedTo><assignedToType>Queue</assignedToType>
<criteriaItems><field>Case.Priority</field><operation>equals</operation><value>High</value></criteriaItems></ruleEntry>
</assignmentRule>
<assignmentRule><fullName>Old_Rule</fullName><active>false</active>
<ruleEntry><assignedTo>someone@example.com</assignedTo><assignedToType>User</assignedToType>
<criteriaItems><field>Account.Type</field><operation>contains</operation><value>Partner</value></criteriaItems>
<criteriaItems><field>Account.SLA__c</field><operation>equals</operation><value>Gold,Platinum</value></criteriaItems></ruleEntry>
<ruleEntry><assignedTo>Fallback</assignedTo><assignedToType>Queue</assignedToType></ruleEntry>
</assignmentRule>
</records></result></readMetadataResponse></soapenv:Body></soapenv:Envelope>"""

FAULT = """<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/"><soapenv:Body>
<soapenv:Fault><faultcode>sf:INVALID_SESSION_ID</faultcode></soapenv:Fault></soapenv:Body></soapenv:Envelope>"""


class FakeClient:
    async def get_assignment_rules(self):
        return parse_assignment_rules(RESPONSE)


class ParseTests(unittest.TestCase):
    def test_rules_entries_and_criteria_are_parsed_in_order(self):
        data = parse_assignment_rules(RESPONSE)
        active, old = data["rules"]
        self.assertEqual((active["name"], active["active"], old["active"]), ("Active_Rule", True, False))
        entry = active["entries"][0]
        self.assertEqual(entry["criteria"], [{"field": "Case.Priority", "operation": "equals", "value": "High"}])
        self.assertEqual((entry["assigned_to_type"], entry["assigned_to"]), ("Queue", "Technical_Support"))
        self.assertEqual([item["order"] for item in old["entries"]], [1, 2])
        self.assertEqual(len(old["entries"][0]["criteria"]), 2)
        self.assertEqual(old["entries"][1]["criteria"], [])

    def test_usernames_never_leave_the_client(self):
        data = parse_assignment_rules(RESPONSE)
        self.assertEqual(data["rules"][1]["entries"][0]["assigned_to"], "[user]")
        self.assertNotIn("someone@example.com", str(data))

    def test_fault_is_an_error_not_an_empty_rule_list(self):
        with self.assertRaises(RuntimeError):
            parse_assignment_rules(FAULT)


class ToolTests(unittest.IsolatedAsyncioTestCase):
    async def test_mock_mode_returns_rules(self):
        with patch.dict("os.environ", {"CRM_DATA_SOURCE": "mock"}):
            result = await mcp_server.mcp.call_tool("get_assignment_rules", {})
        self.assertFalse(result.is_error)
        self.assertTrue(result.structured_content["is_mock"])
        self.assertTrue(result.structured_content["rules"][0]["active"])

    async def test_live_mode_wraps_rules_for_the_agent(self):
        with (
            patch.dict("os.environ", {"CRM_DATA_SOURCE": "salesforce"}),
            patch.object(mcp_server, "_salesforce_client", FakeClient()),
        ):
            result = await mcp_server.mcp.call_tool("get_assignment_rules", {})
        self.assertFalse(result.is_error)
        self.assertEqual(result.structured_content["data_source"], "salesforce")
        self.assertEqual(result.structured_content["rules"][0]["name"], "Active_Rule")

    def test_tool_is_allowed_and_no_write_tool_exists(self):
        self.assertIn("get_assignment_rules", ALLOWED_TOOL_NAMES)
        self.assertFalse([name for name in ALLOWED_TOOL_NAMES if name.startswith(("create", "update", "delete"))])


class EvidenceTests(unittest.TestCase):
    def test_each_rule_becomes_evidence_whose_summary_states_the_criteria(self):
        data = {"status": "ok", **parse_assignment_rules(RESPONSE)}
        evidence = normalize_evidence("get_assignment_rules", data)
        self.assertEqual([item.source_ref for item in evidence], [
            "salesforce:Case:assignment_rule:Active_Rule", "salesforce:Case:assignment_rule:Old_Rule"])
        self.assertEqual(
            evidence[0].summary,
            "Case assignment rule Active_Rule (active): entry 1: Case.Priority equals High -> Queue Technical_Support",
        )
        self.assertIn("(inactive)", evidence[1].summary)

    def test_missing_rules_are_rejected(self):
        with self.assertRaises(ValueError):
            normalize_evidence("get_assignment_rules", {"status": "ok"})


if __name__ == "__main__":
    unittest.main()
