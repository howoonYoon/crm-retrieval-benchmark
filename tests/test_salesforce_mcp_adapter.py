import unittest
from unittest.mock import patch

import mcp_server


CASE_ID = "500000000000001AAA"


class FakeSalesforceClient:
    async def get_case_record(self, case_id):
        return {
            "Id": case_id,
            "CaseNumber": "00001042",
            "Status": "Working",
            "Priority": "High",
        }

    async def get_case_metadata(self):
        return {
            "object": "Case",
            "fields": [
                {
                    "name": "Status",
                    "label": "Status",
                    "type": "picklist",
                    "updateable": True,
                    "nillable": False,
                }
            ],
        }

    async def get_error_logs(self, case_id=None, occurred_at=None):
        return {
            "scope": "case" if case_id else "recent",
            "case_id": case_id,
            "matching_logs": [
                {
                    "log_id": "07L000000000001AAA",
                    "start_time": "2026-11-14T12:00:00Z",
                    "status": "Success",
                    "operation": "Api",
                    "request_id": "request-1",
                    "errors": ["FATAL_ERROR fixture failure"],
                }
            ],
            "scanned_logs": 3,
            "note": "fixture",
        }


class SalesforceMCPAdapterTests(unittest.IsolatedAsyncioTestCase):
    async def test_live_case_record_is_wrapped_for_agent_evidence(self):
        with (
            patch.dict("os.environ", {"CRM_DATA_SOURCE": "salesforce"}),
            patch.object(
                mcp_server,
                "_salesforce_client",
                FakeSalesforceClient(),
            ),
        ):
            result = await mcp_server.mcp.call_tool(
                "get_case_record",
                {"case_id": CASE_ID},
            )

        self.assertFalse(result.is_error)
        self.assertEqual(result.structured_content["status"], "ok")
        self.assertEqual(
            result.structured_content["data_source"],
            "salesforce",
        )
        self.assertFalse(result.structured_content["is_mock"])
        self.assertEqual(result.structured_content["record"]["Id"], CASE_ID)

    async def test_live_metadata_is_wrapped_for_agent_evidence(self):
        with (
            patch.dict("os.environ", {"CRM_DATA_SOURCE": "salesforce"}),
            patch.object(
                mcp_server,
                "_salesforce_client",
                FakeSalesforceClient(),
            ),
        ):
            result = await mcp_server.mcp.call_tool(
                "get_case_metadata",
                {},
            )

        self.assertFalse(result.is_error)
        self.assertEqual(
            result.structured_content["object"]["api_name"],
            "Case",
        )
        self.assertEqual(
            result.structured_content["object"]["fields"][0]["name"],
            "Status",
        )

    async def test_live_recent_error_logs_do_not_require_case_id(self):
        with (
            patch.dict("os.environ", {"CRM_DATA_SOURCE": "salesforce"}),
            patch.object(
                mcp_server,
                "_salesforce_client",
                FakeSalesforceClient(),
            ),
        ):
            result = await mcp_server.mcp.call_tool("get_error_logs", {})

        self.assertFalse(result.is_error)
        self.assertEqual(result.structured_content["scope"], "recent")
        self.assertIsNone(result.structured_content["case_id"])
        self.assertEqual(result.structured_content["count"], 1)
        self.assertEqual(result.structured_content["scanned_logs"], 3)


if __name__ == "__main__":
    unittest.main()
