"""Report three-arm scores and inspect Full Policy planning independently."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from .compare_context_separation import (
    METRICS, fraction, load_arm, measure_latency, scenario_measures, verify_comparable,
)
from .multi_turn_replay import Benchmark
from .score_multi_turn import matches, rate

# Manual diagnostic annotation of request intent. The benchmark scorer never reads it.
REFERENCE_INTENTS = {
    "live_diagnosis": ("MT01.1", "MT01.2", "MT05.1", "MT09.1", "MT10.1", "MT14.1", "MT19.2"),
    "recheck": ("MT05.2", "MT06.2", "MT07.2", "MT08.2", "MT08.3"),
    "temporal_comparison": ("MT13.2", "MT14.2", "MT15.2", "MT16.2"),
    "historical_follow_up": ("MT09.2", "MT10.2", "MT11.2", "MT12.2", "MT17.2", "MT18.3", "MT20.2"),
    "general_knowledge": ("MT12.1",),
    "current_state": (
        "MT02.1", "MT02.2", "MT03.1", "MT03.2", "MT04.1", "MT04.2", "MT06.1", "MT07.1", "MT08.1",
        "MT11.1", "MT13.1", "MT15.1", "MT16.1", "MT17.1", "MT18.1", "MT18.2", "MT19.1", "MT20.1",
    ),
}


def audit_policy(directory: Path, benchmark: Benchmark) -> dict:
    reference = {turn: intent for intent, turns in REFERENCE_INTENTS.items() for turn in turns}
    cases = {scenario["id"]: scenario["turns"] for scenario in benchmark.dataset["scenarios"]}
    if set(reference) != {f"{case}.{index}" for case, turns in cases.items() for index in range(1, len(turns) + 1)}:
        raise ValueError("Intent diagnostics do not cover the frozen dataset")
    totals = Counter()
    distributions = Counter()
    errors = []
    for raw_path in sorted(directory.glob("repeat_*/raw_results.jsonl")):
        for line in raw_path.read_text(encoding="utf-8").splitlines():
            scenario = json.loads(line)
            case = scenario["id"]
            for turn in scenario["turns"]:
                audit = turn.get("policy_audit")
                if audit is None:
                    continue
                number = turn["number"]
                key = f"{case}.{number}"
                plan = audit["plan"]
                planned = [{**call, "status": "planned"} for call in plan["required"]]
                execution = audit["required_execution"]
                expected = benchmark.resolve(cases[case][number - 1])
                totals["audited"] += 1
                totals["correct_intent"] += plan["intent"] == reference[key]
                distributions[plan["intent"]] += 1
                totals["expected_slots"] += len(expected["required"])
                missing = [entry["tool"] for entry in expected["required"]
                           if not any(matches(entry, call) for call in planned)]
                totals["missing_plan"] += len(missing)
                out_of_scope = [call["tool"] for call in planned
                                if not any(matches(entry, call)
                                           for entry in [*expected["required"], *expected.get("optional", [])])]
                totals["out_of_scope"] += len(out_of_scope)
                totals["planned"] += len(planned)
                eligible = [entry for entry in execution if entry["turn_id"] == plan["turn_id"]]
                totals["attempted"] += sum(entry["status"] not in {None, "rejected"} for entry in eligible)
                totals["fulfilled"] += sum(entry["status"] in {"success", "empty"} for entry in eligible)
                totals["timeouts"] += sum(entry["status"] == "timeout" for entry in eligible)
                if plan["intent"] != reference[key] or missing or out_of_scope:
                    errors.append((raw_path.parent.name, key, reference[key], plan["intent"], missing, out_of_scope))
    return {"totals": totals, "intents": distributions, "errors": errors}


def report(paths: list[Path], output: Path) -> None:
    arms = [load_arm(path) for path in paths]
    for arm in arms[1:]:
        for before, after in zip(arms[0][0], arm[0], strict=True):
            verify_comparable(before["manifest"], after["manifest"])
    labels = ("Warmed baseline", "Context Separation", "Full Policy")
    summaries = [arm[1] for arm in arms]
    rows = [arm[2] for arm in arms]
    audit = audit_policy(paths[-1], Benchmark())
    totals = audit["totals"]
    if totals["audited"] != len(rows[-1]):
        raise ValueError("Missing diagnostics in completed policy turns")
    lines = [
        "# Full Policy comparison", "",
        "Three repetitions and 126 completed turns per arm. The benchmark scorer, judge and warmed setup are shared.",
        "", "| Metric | " + " | ".join(labels) + " |", "| --- | ---: | ---: | ---: |",
    ]

    def row(label, values):
        lines.append("| " + " | ".join([label, *values]) + " |")

    for key, label in METRICS.items():
        row(label, [fraction(summary["pooled_rates"][key]) for summary in summaries])
    refresh = [summary["pooled_rates"]["refresh_attempt_slot_rate"] for summary in summaries]
    row("Missed required refresh slots", [fraction(rate(item["d"] - item["n"], item["d"])) for item in refresh])
    grounding = [summary["pooled_rates"]["grounding_accuracy"] for summary in summaries]
    row("Turns failing grounding", [fraction(rate(item["d"] - item["n"], item["d"])) for item in grounding])
    for key in ("required", "allowed", "unnecessary", "incorrect"):
        row(f"{key.capitalize()} tool requests", [fraction(summary["pooled_tool_calls"][key]) for summary in summaries])
    row("Median / p95 turn latency", [measure_latency(turns) for turns in rows])
    lines += ["", "Grounding failures are the existing judge's evidence criterion. This measure can include unavailable evidence and is a turn count.",
              "", "## Scenario categories", "", "| Category | " + " | ".join(labels) + " |", "| --- | ---: | ---: | ---: |"]
    for key in summaries[0]["pooled_category_success"]:
        row(key, [fraction(summary["pooled_category_success"][key]) for summary in summaries])
    lines += ["", "## Strict passes by scenario", "",
              "Refresh and retrieval columns show warmed baseline / Context Separation / Full Policy.",
              "", "| Scenario | Baseline | Context Separation | Full Policy | Refresh attempts | Retrieved |",
              "| --- | ---: | ---: | ---: | --- | --- |"]
    for key in summaries[0]["scenario_pass_frequency"]:
        counts = [scenario_measures([item for item in turns if item["id"] == key]) for turns in rows]
        row(key, [fraction(summary["scenario_pass_frequency"][key], percent=False) for summary in summaries] +
            [" / ".join(fraction(arm[field], percent=False) for arm in counts)
             for field in ("attempts", "retrievals")])
    lines += [
        "", "## Policy diagnostics", "",
        f"- Intent classification matched the separate manual annotation on **{totals['correct_intent']}/{totals['audited']}** turns.",
        f"- The policy plan covered **{totals['expected_slots'] - totals['missing_plan']}/{totals['expected_slots']}** benchmark tool slots.",
        f"- **{totals['attempted']}/{totals['planned']}** planned calls were attempted in the current turn and "
        f"**{totals['fulfilled']}/{totals['planned']}** returned successful or empty results. "
        f"The diagnostics recorded **{totals['timeouts']}** timeouts and **{totals['out_of_scope']}** out-of-scope planned calls.",
        "- Intent annotations and plan diagnostics do not enter official scoring.",
    ]
    for repeat, turn, expected, actual, missing, unexpected in audit["errors"]:
        lines.append(f"- {repeat}, {turn} — expected {expected}, observed {actual}, "
                     f"missing plan {', '.join(missing) or 'none'}, unexpected plan {', '.join(unexpected) or 'none'}.")
    lines += ["", "## MT01 and MT08 follow-up turns", "",
              "| Arm | Run | Turn | Refresh attempted | Retrieval | Stale | Strict pass |",
              "| --- | ---: | --- | ---: | ---: | --- | --- |"]
    for label, arm in zip(labels, arms, strict=True):
        for summary in arm[0]:
            for detail in summary["regression_turns"]:
                row(label, [str(summary["manifest"]["repeat"]), f"{detail['id']}.{detail['turn']}",
                            str(detail["attempted_slots"]), str(detail["retrieved_slots"]),
                            str(detail["grade"]["stale"]), str(detail["strict_pass"])])
    output.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arms", type=Path, nargs=3)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report(args.arms, args.output)


if __name__ == "__main__":
    main()
