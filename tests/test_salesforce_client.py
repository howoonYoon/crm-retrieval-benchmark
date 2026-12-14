import asyncio
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from redis.exceptions import ConnectionError as RedisConnectionError

from salesforce.client import SalesforceClient, extract_log_errors


CASE_ID = "500000000000001AAA"


class LogContextTests(unittest.TestCase):
    def test_cross_object_validation_keeps_trigger_dml_and_evaluated_values(self):
        body = (
            "1:00|CODE_UNIT_STARTED|RatingSync on Case trigger event AfterUpdate\n"
            "1:00|DML_BEGIN|Op:Update|Type:Account\n"
            "1:00|VALIDATION_RULE|RequiresPhone\n"
            "1:00|VALIDATION_FORMULA|AND(\nISBLANK(Phone),\nISPICKVAL(Rating,'Hot')\n"
            ")|Phone=null, Rating=Hot\n1:00|VALIDATION_FAIL\n1:00|USER_DEBUG|unrelated"
        )
        errors, failures = extract_log_errors(body)
        self.assertEqual(errors, ["1:00|VALIDATION_FAIL"])
        self.assertIn("RatingSync", failures[0]["preceding_events"])
        self.assertIn("Type:Account", failures[0]["preceding_events"])
        self.assertTrue(failures[0]["formula"].endswith("Phone=null, Rating=Hot"))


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

    async def get_apex_log_body(self, log_id, *, transport=None):
        return self.bodies[log_id]


class SalesforceMetadataTests(unittest.IsolatedAsyncioTestCase):
    async def test_case_query_requests_owner_and_linked_account_support_eligibility(self):
        client = FixtureSalesforceClient()
        record = {"Id": CASE_ID, "OwnerId": "00G000000000001AAA", "Owner": {"Name": "Support Queue"},
                  "Account": {"Allowed_Support__c": False}}
        client.get = AsyncMock(return_value={"records": [record]})
        self.assertEqual(await client.get_case_record(CASE_ID), record)
        self.assertIn("OwnerId, Owner.Name, Account.Allowed_Support__c", client.get.await_args.kwargs["params"]["q"])

    async def test_case_query_retries_without_unavailable_custom_field(self):
        client = FixtureSalesforceClient()
        response = httpx.Response(400, request=httpx.Request("GET", "https://example.com/query"),
                                  json=[{"errorCode": "INVALID_FIELD", "message": "No such column Allowed_Support__c"}])
        client.get = AsyncMock(side_effect=[
            httpx.HTTPStatusError("Invalid field", request=response.request, response=response),
            {"records": [{"Id": CASE_ID}]},
        ])
        self.assertEqual(await client.get_case_record(CASE_ID), {"Id": CASE_ID})
        self.assertNotIn("Allowed_Support__c", client.get.await_args.kwargs["params"]["q"])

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
    async def test_cache_hits_reuse_bodies_and_redis_errors_fall_back(self):
        client = FixtureSalesforceClient()
        client.domain = "https://test.example"
        client.client_id = "fixture"
        client.get_apex_log_body = AsyncMock(wraps=client.get_apex_log_body)
        cached = AsyncMock()
        cached.get.side_effect = [
            body.encode() if index < 3 else RedisConnectionError()
            for index, body in enumerate(client.bodies.values())
        ]
        result = await client._scan_error_logs(None, None, cached)
        client.get_apex_log_body.assert_awaited_once_with("07L000000000004AAA", transport=None)
        self.assertEqual(result["scanned_logs"], 4)
        self.assertEqual(len(result["matching_logs"]), 3)

    async def test_candidates_cannot_end_scan_before_exact_match(self):
        client = FixtureSalesforceClient()
        client.bodies = {
            f"07L{i:012d}AAA": "CODE_UNIT_STARTED|CaseTrigger\nFLOW_ELEMENT_ERROR candidate"
            for i in range(1, 7)
        }
        client.bodies["07L000000000007AAA"] = f"{CASE_ID[:15]}\nFATAL_ERROR exact match"
        client.bodies["07L000000000008AAA"] = (
            "500000000000002AAA\nCODE_UNIT_STARTED|CaseTrigger\nFATAL_ERROR other Case"
        )
        result = await client.get_error_logs(CASE_ID)
        self.assertEqual(result["scanned_logs"], 8)
        self.assertEqual(result["matching_logs"][0]["log_id"], "07L000000000007AAA")
        self.assertNotIn("07L000000000008AAA", [log["log_id"] for log in result["matching_logs"]])

    async def test_timeout_retains_results_and_reports_coverage(self):
        client = FixtureSalesforceClient()
        fetch = client.get_apex_log_body

        async def fetch_with_timeout(log_id, *, transport=None):
            if log_id == "07L000000000002AAA":
                raise TimeoutError
            return await fetch(log_id)

        client.get_apex_log_body = fetch_with_timeout
        result = await client.get_error_logs()
        self.assertTrue(result["partial"])
        self.assertEqual(result["failed_logs"], 1)
        self.assertEqual(result["scanned_logs"], 3)
        self.assertEqual(len(result["matching_logs"]), 3)

    async def test_timestamp_prioritizes_nearest_logs_even_with_success_status(self):
        result = await FixtureSalesforceClient().get_error_logs(occurred_at="2026-11-14T12:04:00Z")
        self.assertEqual(result["matching_logs"][0]["log_id"], "07L000000000004AAA")

    async def test_scan_deadline_returns_early_with_available_matches(self):
        client = FixtureSalesforceClient()
        original_fetch = client.get_apex_log_body

        async def fetch(log_id, *, transport=None):
            if log_id != "07L000000000001AAA":
                await asyncio.sleep(1)
            return await original_fetch(log_id)

        client.get_apex_log_body = fetch
        with patch("salesforce.client.LOG_SCAN_TIMEOUT", 0.05), patch(
            "salesforce.client.LOG_BODY_CONCURRENCY", 2
        ):
            result = await client.get_error_logs(CASE_ID)
        self.assertTrue(result["partial"])
        self.assertEqual(result["scanned_logs"], 1)
        self.assertEqual(result["failed_logs"], 1)
        self.assertEqual(result["uninspected_logs"], 2)
        self.assertEqual(len(result["matching_logs"]), 1)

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
