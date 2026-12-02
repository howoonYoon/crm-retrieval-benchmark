import unittest
from unittest.mock import AsyncMock

from salesforce_client import SalesforceClient


CASE_ID = "500000000000001AAA"


class FixtureSalesforceClient(SalesforceClient):
    def __init__(self):
        self.bodies = {
            "07L000000000001AAA": (
                f"USER_DEBUG case={CASE_ID}\n"
                "FATAL_ERROR System.NullPointerException: fixture"
            ),
            "07L000000000002AAA": "USER_DEBUG completed without errors",
            "07L000000000003AAA": (
                "CODE_UNIT_STARTED|CaseTrigger\n"
                "FLOW_ELEMENT_ERROR Case automation failure"
            ),
            "07L000000000004AAA": (
                "FLOW_ELEMENT_ERROR unrelated Account failure"
            ),
        }

    async def list_apex_logs(self, limit=20):
        return [
            {
                "Id": log_id,
                "StartTime": f"2026-11-14T12:0{index}:00Z",
                "Status": "Success",
                "Operation": "Api",
                "RequestIdentifier": f"request-{index}",
            }
            for index, log_id in enumerate(self.bodies, start=1)
        ]

    async def get_apex_log_body(self, log_id):
        return self.bodies[log_id]


class SalesforceMetadataTests(unittest.IsolatedAsyncioTestCase):
    async def test_case_describe_preserves_custom_fields_and_picklist_entries(self):
        client = FixtureSalesforceClient()
        values = [
            {"value": "Premium", "label": "Premium", "active": True},
            {"value": "VIP", "label": "VIP", "active": False},
        ]
        client.get = AsyncMock(return_value={"fields": [
            {"name": "Support_Tier__c", "label": "Support Tier", "type": "picklist",
             "updateable": True, "nillable": True, "picklistValues": values,
             "restrictedPicklist": True},
            {"name": "Resolution_Notes__c", "label": "Resolution Notes", "type": "textarea",
             "updateable": True, "nillable": True},
        ]})

        metadata = await client.get_case_metadata()

        client.get.assert_awaited_once_with("/sobjects/Case/describe")
        tier, notes = metadata["fields"]
        self.assertEqual(tier["picklistValues"], values)
        self.assertTrue(tier["restrictedPicklist"])
        self.assertEqual(notes["name"], "Resolution_Notes__c")
        self.assertNotIn("picklistValues", notes)


class SalesforceErrorLogTests(unittest.IsolatedAsyncioTestCase):
    async def test_recent_scope_keeps_only_logs_with_error_events(self):
        result = await FixtureSalesforceClient().get_error_logs()

        self.assertEqual(result["scope"], "recent")
        self.assertEqual(result["scanned_logs"], 4)
        self.assertEqual(len(result["matching_logs"]), 3)

    async def test_case_scope_keeps_only_logs_containing_case_id(self):
        result = await FixtureSalesforceClient().get_error_logs(CASE_ID)

        self.assertEqual(result["scope"], "case")
        self.assertEqual(result["case_id"], CASE_ID)
        self.assertEqual(len(result["matching_logs"]), 2)
        direct_match = result["matching_logs"][0]
        object_match = result["matching_logs"][1]
        self.assertIn("FATAL_ERROR", direct_match["errors"][0])
        self.assertEqual(direct_match["matched_by"], ["case_id"])
        self.assertEqual(object_match["matched_by"], ["case_object"])

    async def test_invalid_case_id_is_rejected(self):
        with self.assertRaises(ValueError):
            await FixtureSalesforceClient().get_error_logs("invalid")

    async def test_only_failed_validation_context_is_returned(self):
        client = FixtureSalesforceClient()
        log_id = "07L000000000001AAA"
        client.bodies[log_id] = "\n".join(
            [
                f"USER_DEBUG case={CASE_ID}",
                "0:00|VALIDATION_RULE|id1|PassedRule",
                "0:00|VALIDATION_FORMULA|true",
                "0:00|VALIDATION_PASS",
                "0:00|VALIDATION_RULE|id2|FailedRule",
                '0:00|VALIDATION_FORMULA|Subject = "ERROR"|Subject=ERROR',
                "0:00|VALIDATION_FAIL",
                "0:00|VALIDATION_FAIL",
            ]
        )
        result = await client.get_error_logs(CASE_ID)
        log = result["matching_logs"][0]
        self.assertEqual(log["errors"], ["0:00|VALIDATION_FAIL"] * 2)
        self.assertEqual(
            log["validation_failures"],
            [
                {
                    "rule": "0:00|VALIDATION_RULE|id2|FailedRule",
                    "formula": '0:00|VALIDATION_FORMULA|Subject = "ERROR"|Subject=ERROR',
                    "failure": "0:00|VALIDATION_FAIL",
                },
                {"failure": "0:00|VALIDATION_FAIL"},
            ],
        )


if __name__ == "__main__":
    unittest.main()
