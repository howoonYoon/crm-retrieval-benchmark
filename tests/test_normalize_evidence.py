import unittest

from agent.normalize_evidence import normalize_evidence


class NormalizeEvidenceTests(unittest.TestCase):
    def test_normalizes_case_record(self):
        evidence = normalize_evidence(
            "get_case_record",
            {
                "status": "ok",
                "record": {
                    "Id": "500000000000001AAA",
                    "CaseNumber": "00001042",
                    "Status": "New",
                    "Priority": "High",
                },
            },
        )

        self.assertEqual(len(evidence), 1)
        self.assertEqual(evidence[0].evidence_type, "case")
        self.assertIn("status=New", evidence[0].summary)

    def test_empty_logs_are_a_valid_empty_result(self):
        evidence = normalize_evidence(
            "get_error_logs",
            {"status": "ok", "logs": []},
        )
        self.assertEqual(evidence, [])

    def test_invalid_schema_is_rejected(self):
        with self.assertRaises(ValueError):
            normalize_evidence(
                "get_case_record",
                {"status": "ok"},
            )


if __name__ == "__main__":
    unittest.main()
