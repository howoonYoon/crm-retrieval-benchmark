import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock

from evaluation.agent.judge import Judge, Judgment, judge_input, judge_results_dir, majority
from evaluation.agent.judge_agreement import agreement_metrics, kappa

CASE = {
    "id": "Q01",
    "question": "Why did the Case fail to close?",
    "category": "troubleshooting",
    "expected_outcome": "diagnosed",
    "expected_answer": {"facts": ["Resolution notes were blank."], "root_cause": "Validation rule", "recommended_actions": []},
    "expected_evidence": {"log_evidence": ["Validation failure"]},
    "must_not_claim": ["Claiming a Flow failed."],
    "grading_notes": [],
}
RAW = {
    "case_id": "Q01",
    "question": CASE["question"],
    "status": "completed",
    "answer": "The closure validation rule rejected blank resolution notes.",
    "tool_calls": [{"tool": "get_error_logs", "status": "success"}],
    "evidence": [{"source_ref": "log-1", "summary": "FIELD_CUSTOM_VALIDATION_EXCEPTION"}],
}


def judgment(verdict, met=True):
    criteria = [{"criterion": name, "met": met, "note": "ok"} for name in
                ("outcome", "facts", "grounding", "prohibited_claims", "gaps")]
    return Judgment.model_validate({"criteria": criteria, "verdict": verdict, "reason": "r"})


def fake_judge(cache_file, responses, repeats=1):
    model = Mock()
    model.with_structured_output.return_value.ainvoke = AsyncMock(side_effect=responses)
    return Judge(model, "fake-model", cache_file, repeats=repeats), model.with_structured_output.return_value.ainvoke


class JudgeTests(unittest.IsolatedAsyncioTestCase):
    def test_input_carries_reference_and_recorded_turn(self):
        payload = judge_input(CASE, RAW)
        self.assertEqual(payload["expected_root_cause"], "Validation rule")
        self.assertEqual(payload["evidence"], RAW["evidence"])
        self.assertNotIn("case_unchanged", payload)
        self.assertIs(judge_input(CASE, {**RAW, "case_unchanged": True})["case_unchanged"], True)

    def test_majority_breaks_ties_as_fail(self):
        self.assertEqual(majority(["pass", "pass", "fail"]), "pass")
        self.assertEqual(majority(["pass", "fail"]), "fail")

    async def test_pass_with_unmet_criterion_becomes_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            judge, _ = fake_judge(Path(tmp) / "cache.jsonl", [judgment("pass", met=False)])
            result = await judge.grade(judge_input(CASE, RAW))
        self.assertEqual(result["verdict"], "fail")
        self.assertEqual(result["failed_criteria"], ["facts", "gaps", "grounding", "outcome", "prohibited_claims"])

    async def test_repeats_vote_and_cache_avoids_second_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "cache.jsonl"
            judge, call = fake_judge(cache, [judgment("pass"), judgment("fail", met=False), judgment("pass")], repeats=3)
            result = await judge.grade(judge_input(CASE, RAW))
            self.assertEqual((result["verdict"], result["unanimous"]), ("pass", False))
            again, second_call = fake_judge(cache, [], repeats=3)
            self.assertEqual((await again.grade(judge_input(CASE, RAW)))["votes"], result["votes"])
            second_call.assert_not_called()
        self.assertEqual(call.await_count, 3)

    async def test_results_dir_keeps_human_verdict_and_adds_judge_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            (run / "raw_results.jsonl").write_text(json.dumps(RAW) + "\n", encoding="utf-8")
            with (run / "scored_results.csv").open("w", encoding="utf-8", newline="") as stream:
                csv.writer(stream).writerows([["case_id", "answer_verdict"], ["Q01", "pass"]])
            judge, _ = fake_judge(run / "cache.jsonl", [judgment("pass")])
            summary = await judge_results_dir(judge, run, {"Q01": CASE})
            with (run / "scored_results.csv").open(encoding="utf-8", newline="") as stream:
                row = next(csv.DictReader(stream))
        self.assertEqual((row["answer_verdict"], row["judge_verdict"]), ("pass", "pass"))
        self.assertEqual((summary["judge_passes"], summary["judge_decided"]), (1, 1))


class AgreementTests(unittest.TestCase):
    def test_kappa_matches_hand_calculation(self):
        human = ["pass"] * 8 + ["fail"] * 2
        judge = ["pass"] * 7 + ["fail"] * 3
        # observed 0.9, expected 0.8*0.7 + 0.2*0.3 = 0.62
        self.assertAlmostEqual(kappa(human, judge), (0.9 - 0.62) / 0.38)

    def test_constant_judge_has_zero_kappa_despite_high_accuracy(self):
        human = ["pass"] * 9 + ["fail"]
        metrics = agreement_metrics(human, ["pass"] * 10, resamples=50)
        self.assertEqual(metrics["accuracy"], 0.9)
        self.assertEqual(metrics["cohen_kappa"], 0.0)
        self.assertEqual(metrics["fail_recall"], 0.0)
        self.assertIsNone(metrics["fail_precision"])


if __name__ == "__main__":
    unittest.main()
