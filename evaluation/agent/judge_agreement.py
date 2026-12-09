"""Measure how often the LLM judge agrees with the manual answer verdicts.

    python -m evaluation.agent.judge_agreement

Every saved run that has both raw_results.jsonl and a manual answer_verdict in
scored_results.csv contributes pairs. A pair is kept only when the recorded
question matches the current dataset, so that the rubric applies to it, and an
identical answer is counted once. The final run is held out as the test split;
the rubric was revised only after reading dev disagreements.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import random
import re
from pathlib import Path

from evaluation.agent.judge import ROOT, create_judge, judge_input, load_dataset, load_fixtures, read_raw

RESULTS = ROOT / "results"
TEST_RUN = "log_lookup_optimization/final"
OUTPUT = RESULTS / "judge_agreement"


def collect_pairs(dataset: dict[str, dict], fixtures: dict) -> tuple[list[dict], dict]:
    """Return human-labelled answers that the current rubric can grade, and what was skipped."""
    runs = sorted(
        path.parent for path in RESULTS.rglob("scored_results.csv")
        if (path.parent / "raw_results.jsonl").exists() and OUTPUT not in path.parents
    )
    # Visit the held-out run first so a duplicate answer stays in the test split.
    runs.sort(key=lambda path: path.relative_to(RESULTS).as_posix() != TEST_RUN)
    pairs, seen = [], set()
    skipped = {"unlabelled": 0, "question_changed": 0, "duplicate_answer": 0, "missing_answer": 0}
    for run in runs:
        name = run.relative_to(RESULTS).as_posix() or "."
        raws = {raw["case_id"]: raw for raw in read_raw(run)}
        with (run / "scored_results.csv").open(encoding="utf-8", newline="") as stream:
            for row in csv.DictReader(stream):
                human = row.get("answer_verdict")
                raw = raws.get(row["case_id"])
                case = dataset.get(row["case_id"])
                if human not in ("pass", "fail"):
                    skipped["unlabelled"] += 1
                elif raw is None or not raw.get("answer"):
                    skipped["missing_answer"] += 1
                elif case is None or case["question"] != raw["question"]:
                    skipped["question_changed"] += 1
                elif (row["case_id"], raw["answer"]) in seen:
                    skipped["duplicate_answer"] += 1
                else:
                    seen.add((row["case_id"], raw["answer"]))
                    pairs.append({
                        "run": name,
                        "split": "test" if name == TEST_RUN else "dev",
                        "case_id": row["case_id"],
                        "category": case["category"],
                        "human_verdict": human,
                        "human_reason": row.get("answer_reason", ""),
                        "payload": judge_input(case, raw, fixtures),
                    })
    return pairs, skipped


def kappa(human: list[str], judge: list[str]) -> float | None:
    """Cohen's kappa for two raters and two labels."""
    n = len(human)
    if n == 0:
        return None
    observed = sum(h == j for h, j in zip(human, judge)) / n
    expected = sum((human.count(label) / n) * (judge.count(label) / n) for label in ("pass", "fail"))
    return None if expected == 1 else (observed - expected) / (1 - expected)


def agreement_metrics(human: list[str], judge: list[str], *, seed: int = 7, resamples: int = 2000) -> dict:
    n = len(human)
    confusion = {
        f"human_{h}_judge_{j}": sum(1 for a, b in zip(human, judge) if (a, b) == (h, j))
        for h in ("pass", "fail") for j in ("pass", "fail")
    }
    true_fail = confusion["human_fail_judge_fail"]
    judged_fail = true_fail + confusion["human_pass_judge_fail"]
    human_fail = true_fail + confusion["human_fail_judge_pass"]
    rng = random.Random(seed)
    samples = []
    for _ in range(resamples):
        idx = [rng.randrange(n) for _ in range(n)]
        value = kappa([human[i] for i in idx], [judge[i] for i in idx])
        if value is not None:
            samples.append(value)
    samples.sort()
    ci = [round(samples[int(0.025 * len(samples))], 3), round(samples[int(0.975 * len(samples)) - 1], 3)] if samples else None
    k = kappa(human, judge)
    return {
        "n": n,
        "human_fails": human_fail,
        "judge_fails": judged_fail,
        "accuracy": round(sum(h == j for h, j in zip(human, judge)) / n, 3) if n else None,
        "cohen_kappa": round(k, 3) if k is not None else None,
        "cohen_kappa_95ci_bootstrap": ci,
        "fail_recall": round(true_fail / human_fail, 3) if human_fail else None,
        "fail_precision": round(true_fail / judged_fail, 3) if judged_fail else None,
        "confusion": confusion,
    }


async def run(model_name: str | None, repeats: int, output: Path) -> dict:
    dataset = load_dataset()
    pairs, skipped = collect_pairs(dataset, load_fixtures())
    judge = create_judge(output / "judge_cache.jsonl", model_name=model_name, repeats=repeats)
    results = await asyncio.gather(*(judge.grade(pair["payload"]) for pair in pairs))
    for pair, result in zip(pairs, results):
        pair["judge"] = result

    summary = {
        "judge_model": judge.model_name,
        "repeats": repeats,
        "test_run": TEST_RUN,
        "skipped": skipped,
        "judge_self_consistency": round(sum(r["unanimous"] for r in results) / len(results), 3),
    }
    for split in ("dev", "test", "all"):
        subset = [p for p in pairs if split == "all" or p["split"] == split]
        summary[split] = agreement_metrics(
            [p["human_verdict"] for p in subset], [p["judge"]["verdict"] for p in subset]
        )
    by_category = {}
    for category in sorted({p["category"] for p in pairs}):
        subset = [p for p in pairs if p["category"] == category]
        by_category[category] = {
            "n": len(subset),
            "agree": sum(p["human_verdict"] == p["judge"]["verdict"] for p in subset),
        }
    summary["by_category"] = by_category

    output.mkdir(parents=True, exist_ok=True)
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    with (output / "judgments.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow([
            "split", "run", "case_id", "category", "human_verdict", "judge_verdict", "judge_votes",
            "agree", "judge_failed_criteria", "human_reason", "judge_reason",
        ])
        for p in pairs:
            writer.writerow([
                p["split"], p["run"], p["case_id"], p["category"], p["human_verdict"],
                p["judge"]["verdict"], "|".join(p["judge"]["votes"]),
                p["human_verdict"] == p["judge"]["verdict"], "|".join(p["judge"]["failed_criteria"]),
                p["human_reason"], p["judge"]["reason"],
            ])
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", help="Judge model. Defaults to JUDGE_MODEL, then OPENAI_MODEL.")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output", type=Path, help="Defaults to judge_agreement/, or judge_agreement/models/<model> for another judge.")
    parser.add_argument("--list-only", action="store_true", help="Count the pairs without calling the model.")
    args = parser.parse_args()
    if args.list_only:
        pairs, skipped = collect_pairs(load_dataset(), load_fixtures())
        for split in ("dev", "test"):
            subset = [p for p in pairs if p["split"] == split]
            fails = sum(p["human_verdict"] == "fail" for p in subset)
            print(f"{split}: {len(subset)} pairs, {fails} human fails")
        print(f"skipped: {skipped}")
        return
    from dotenv import load_dotenv

    load_dotenv()
    output = args.output
    if output is None:
        other = args.model or (os.getenv("JUDGE_MODEL") if os.getenv("JUDGE_BASE_URL") else None)
        output = OUTPUT / "models" / re.sub(r"[^A-Za-z0-9._-]+", "_", other) if other else OUTPUT
    summary = asyncio.run(run(args.model, args.repeats, output))
    for split in ("dev", "test", "all"):
        m = summary[split]
        print(f"{split}: n={m['n']} accuracy={m['accuracy']} kappa={m['cohen_kappa']} "
              f"{m['cohen_kappa_95ci_bootstrap']} fail_recall={m['fail_recall']} fail_precision={m['fail_precision']}")
    print(f"self-consistency: {summary['judge_self_consistency']}")


if __name__ == "__main__":
    main()
