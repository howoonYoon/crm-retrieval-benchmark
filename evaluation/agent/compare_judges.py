"""Compare saved judge_agreement runs from different judge models.

    python -m evaluation.agent.compare_judges

Reads judgments.csv from judge_agreement/ (the default judge) and each
judge_agreement/models/<model>/, reports agreement between each pair of judges,
two-judge combinations against the manual verdicts, and the answers on which
both judges disagree with the reviewer, which are candidates for relabelling.
"""

from __future__ import annotations

import csv
import json
from itertools import combinations
from pathlib import Path

from evaluation.agent.judge_agreement import OUTPUT, agreement_metrics


def load_runs() -> dict[str, list[dict]]:
    runs = {}
    files = [OUTPUT / "judgments.csv", *sorted((OUTPUT / "models").glob("*/judgments.csv"))]
    for path in files:
        if path.exists():
            summary = json.loads((path.parent / "summary.json").read_text(encoding="utf-8"))
            with path.open(encoding="utf-8", newline="") as stream:
                runs[summary["judge_model"]] = list(csv.DictReader(stream))
    keys = {name: [(row["run"], row["case_id"]) for row in rows] for name, rows in runs.items()}
    if len({tuple(k) for k in keys.values()}) > 1:
        raise SystemExit("Judge runs cover different answers; rerun judge_agreement for each model.")
    return runs


def main() -> None:
    runs = load_runs()
    if len(runs) < 2:
        raise SystemExit("Need at least two judge runs.")
    human = [row["human_verdict"] for row in next(iter(runs.values()))]
    report = {"judges": {}, "pairs": {}, "combined": {}, "both_judges_disagree_with_human": []}
    for name, rows in runs.items():
        report["judges"][name] = agreement_metrics(human, [row["judge_verdict"] for row in rows])
    for (a, rows_a), (b, rows_b) in combinations(runs.items(), 2):
        va, vb = [r["judge_verdict"] for r in rows_a], [r["judge_verdict"] for r in rows_b]
        pair = agreement_metrics(va, vb)
        report["pairs"][f"{a} vs {b}"] = {k: pair[k] for k in ("n", "accuracy", "cohen_kappa", "cohen_kappa_95ci_bootstrap")}
        report["combined"][f"fail if either fails ({a}, {b})"] = agreement_metrics(
            human, ["fail" if "fail" in (x, y) else "pass" for x, y in zip(va, vb)])
        report["combined"][f"fail if both fail ({a}, {b})"] = agreement_metrics(
            human, ["fail" if x == y == "fail" else "pass" for x, y in zip(va, vb)])
        for i, (ra, rb) in enumerate(zip(rows_a, rows_b)):
            if ra["judge_verdict"] == rb["judge_verdict"] != human[i]:
                report["both_judges_disagree_with_human"].append({
                    "split": ra["split"], "run": ra["run"], "case_id": ra["case_id"],
                    "human": human[i], "judges": ra["judge_verdict"],
                    "human_reason": ra["human_reason"], a: ra["judge_reason"], b: rb["judge_reason"],
                })
    out = OUTPUT / "judge_comparison.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for section in ("judges", "combined"):
        for name, m in report[section].items():
            print(f"{name}: accuracy={m['accuracy']} kappa={m['cohen_kappa']} "
                  f"fail_recall={m['fail_recall']} fail_precision={m['fail_precision']}")
    for name, m in report["pairs"].items():
        print(f"{name}: accuracy={m['accuracy']} kappa={m['cohen_kappa']} {m['cohen_kappa_95ci_bootstrap']}")
    for row in report["both_judges_disagree_with_human"]:
        print(f"relabel? {row['split']} {row['run']} {row['case_id']}: human={row['human']} judges={row['judges']}")
    print(f"Saved {out}")


if __name__ == "__main__":
    main()
