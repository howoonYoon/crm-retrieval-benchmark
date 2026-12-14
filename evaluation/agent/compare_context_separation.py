"""Compare warmed baseline and Context Separation repetitions."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from statistics import median, quantiles

from .report_multi_turn import combine
from .score_multi_turn import rate

METRICS = {
    "stale_answer_rate": "Stale answers",
    "strict_scenario_success": "Strict scenario success",
    "strict_follow_up_success": "Strict follow-up success",
    "answer_correctness": "Answer correctness",
    "entity_accuracy": "Entity accuracy",
    "refresh_attempt_slot_rate": "Required refresh attempts",
    "refresh_retrieval_slot_rate": "Successful refresh retrievals",
    "reuse_with_unnecessary_calls": "Reuse turns with unnecessary calls",
}


def load_arm(path: Path):
    repetitions = sorted(path.glob("repeat_*"))
    summaries = [json.loads((repeat / "summary.json").read_text(encoding="utf-8")) for repeat in repetitions]
    if len(summaries) != 3:
        raise ValueError(f"Expected three repetitions in {path}")
    rows = []
    for repeat in repetitions:
        with (repeat / "scored_results.csv").open(encoding="utf-8", newline="") as stream:
            for row in csv.DictReader(stream):
                rows.append({
                    **row, "grade": json.loads(row["grade"]), "turn": int(row["turn"]),
                    "classes": row["classes"].split("|") if row["classes"] else [],
                })
    return summaries, combine(summaries), rows


def measure_latency(rows: list[dict]) -> str:
    values = [float(row["duration_ms"]) / 1000 for row in rows if row["status"] == "completed"]
    if len(values) < 2:
        return "—"
    return f"{median(values):.2f} / {quantiles(values, n=100, method='inclusive')[94]:.2f} s (n={len(values)})"


def fraction(value: dict, *, percent: bool = True) -> str:
    if not value["d"]:
        return "—"
    result = f"{value['n']}/{value['d']}"
    return f"{result} ({value['rate']:.1%})" if percent else result


def scenario_measures(rows: list[dict]) -> dict:
    eligible = [row for row in rows if row["stale_eligible"] == "True" and row["grade"]]
    refresh = [row for row in rows if row["freshness"] == "required"]
    slots = sum(int(row["required_slots"]) for row in refresh)
    return {
        "stale": rate(sum(row["grade"]["stale"] for row in eligible), len(eligible)),
        "attempts": rate(sum(int(row["attempted_slots"]) for row in refresh), slots),
        "retrievals": rate(sum(int(row["retrieved_slots"]) for row in refresh), slots),
        "unnecessary": sum(row["classes"].count("unnecessary") for row in rows),
        "latency": measure_latency(rows),
    }


def verify_comparable(baseline: dict, variant: dict) -> None:
    for key in ("agent_model", "agent_model_settings", "tool_schema_sha256", "judge_model", "judge_output_method",
                "judge_provider", "judge_settings", "scorer_sha256", "checkpoint", "dependencies", "input_sha256"):
        if baseline[key] != variant[key]:
            raise ValueError(f"Benchmark arms differ in {key}")
    if any(entry["retrieval_setup"] != "prewarmed" or not entry.get("retrieval_preflight")
           for entry in (baseline, variant)):
        raise ValueError("Both benchmark arms require completed retrieval readiness probes")


def report(baseline_path: Path, variant_path: Path, output: Path) -> None:
    base_runs, baseline, base_rows = load_arm(baseline_path)
    variant_runs, variant, variant_rows = load_arm(variant_path)
    for before, after in zip(base_runs, variant_runs, strict=True):
        verify_comparable(before["manifest"], after["manifest"])
    lines = [
        "# Context Separation comparison", "",
        "Three repetitions per arm, with the same warmed retrieval setup. Each cell pools its numerator and denominator across repetitions.",
        "", "| Metric | Original agent, warmed | Context Separation |", "| --- | ---: | ---: |",
    ]
    for key, label in METRICS.items():
        lines.append(f"| {label} | {fraction(baseline['pooled_rates'][key])} | {fraction(variant['pooled_rates'][key])} |")
    for key in ("required", "allowed", "unnecessary", "incorrect"):
        lines.append(f"| {key.capitalize()} tool requests | {fraction(baseline['pooled_tool_calls'][key])} | "
                     f"{fraction(variant['pooled_tool_calls'][key])} |")
    lines.append(f"| Median / p95 turn latency | {measure_latency(base_rows)} | {measure_latency(variant_rows)} |")
    lines += ["", "## Scenario categories", "", "| Category | Baseline | Variant |", "| --- | ---: | ---: |"]
    for category, value in baseline["pooled_category_success"].items():
        lines.append(f"| {category} | {fraction(value)} | {fraction(variant['pooled_category_success'][category])} |")
    lines += [
        "", "## Per scenario", "",
        "Pairs show original agent → Context Separation. Latency is median / p95 across completed turns.",
        "", "| ID | Strict passes | Stale answers | Refresh attempts | Retrievals | Unnecessary calls | Latency, baseline | Latency, variant |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for case_id, base_pass in baseline["scenario_pass_frequency"].items():
        observed = [scenario_measures([row for row in rows if row["id"] == case_id])
                    for rows in (base_rows, variant_rows)]
        strict = " → ".join(fraction(value, percent=False) for value in
                            (base_pass, variant["scenario_pass_frequency"][case_id]))
        fields = [" → ".join(fraction(item[key], percent=False) for item in observed)
                  for key in ("stale", "attempts", "retrievals")]
        changes = " → ".join(str(item["unnecessary"]) for item in observed)
        lines.append(f"| {case_id} | {strict} | {' | '.join(fields)} | {changes} | "
                     f"{observed[0]['latency']} | {observed[1]['latency']} |")
    lines += ["", "## MT01 and MT08 follow-ups", "",
              "| Turn | Arm | Repeat | Refresh attempted | Retrieval | Stale | Strict pass |",
              "| --- | --- | ---: | ---: | ---: | --- | --- |"]
    for arm, summaries in (("Baseline", base_runs), ("Context Separation", variant_runs)):
        for summary in summaries:
            for row in summary["regression_turns"]:
                lines.append(f"| {row['id']}.{row['turn']} | {arm} | {summary['manifest']['repeat']} | "
                             f"{row['attempted_slots']} | {row['retrieved_slots']} | "
                             f"{row['grade']['stale']} | {row['strict_pass']} |")
    output.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("variant", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report(args.baseline, args.variant, args.output)


if __name__ == "__main__":
    main()
