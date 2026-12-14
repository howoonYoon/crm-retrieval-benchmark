"""Combine multi-turn evaluation repetitions without averaging denominators."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .run_multi_turn import write_json
from .score_multi_turn import rate


def combine(summaries: list[dict]) -> dict:
    if not summaries:
        raise ValueError("At least one repetition is required")
    reference = summaries[0]["manifest"]
    repeat_ids = [entry["manifest"]["repeat"] for entry in summaries]
    fields = ("agent_commit", "agent_source_sha256", "agent_model", "variant", "retrieval_setup",
              "judge_model", "judge_output_method",
              "judge_provider", "judge_settings", "scorer_sha256", "input_sha256", "tool_schema_sha256")
    if len(set(repeat_ids)) != len(repeat_ids) or any(
        entry["manifest"].get(key) != reference.get(key) for entry in summaries for key in fields
    ):
        raise ValueError("The repetitions must have distinct IDs and matching benchmark and scoring inputs")
    if any(entry["manifest"]["status"] != "completed" or entry["judge_error_turns"] for entry in summaries):
        raise ValueError("Scoring is incomplete for one or more repetitions")
    scenarios = summaries[0]["scenario_pass"]
    if any(entry["scenario_pass"].keys() != scenarios.keys() for entry in summaries):
        raise ValueError("Scenarios differ between repetitions")

    def pool(values):
        values = list(values)
        return rate(sum(value["n"] for value in values), sum(value["d"] for value in values))

    rates = [key for key, value in summaries[0].items() if isinstance(value, dict) and {"n", "d"} <= value.keys()]
    return {
        "inputs": {key: reference.get(key) for key in fields},
        "repetitions": [{
            "repeat": summary["manifest"]["repeat"],
            **{key: summary[key] for key in rates},
            "p95_turn_ms": summary["p95_turn_ms"],
            "regression_turns": summary["regression_turns"],
        } for summary in summaries],
        "pooled_rates": {key: pool(item[key] for item in summaries) for key in rates},
        "pooled_tool_calls": {
            key: pool(item["tool_call_classification"][key] for item in summaries)
            for key in summaries[0]["tool_call_classification"]
        },
        "pooled_category_success": {
            key: pool(item["strict_category_success"][key] for item in summaries)
            for key in summaries[0]["strict_category_success"]
        },
        "scenario_pass_frequency": {
            case_id: rate(sum(item["scenario_pass"][case_id] for item in summaries), len(summaries))
            for case_id in scenarios
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directories", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    summaries = [json.loads((path / "summary.json").read_text(encoding="utf-8")) for path in args.directories]
    write_json(args.output, combine(summaries))


if __name__ == "__main__":
    main()
