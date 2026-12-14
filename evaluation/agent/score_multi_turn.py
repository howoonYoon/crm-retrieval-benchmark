"""Score saved multi-turn transcripts with a fixed tool rubric and answer judge."""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from statistics import quantiles

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from openai import RateLimitError
from pydantic import BaseModel

from .multi_turn_replay import Benchmark, ROOT
from .run_multi_turn import sha256, write_json

RUBRIC = ROOT / "multi_turn_rubric.md"
STALE_TURNS = {
    ("MT08", 3), *((f"MT{number:02}", 2) for number in (*range(1, 9), *range(13, 17)))
}
RETRIEVED = {"success", "empty"}
NOT_EXECUTED = {"rejected", "not_executed"}


class AnswerGrade(BaseModel):
    facts_and_scope: bool
    entities: bool
    grounded: bool
    stale: bool | None
    note: str


def matches(pattern: dict, call: dict) -> bool:
    if pattern["tool"] != call["tool"] or call["status"] in {"invalid_schema", "not_executed"}:
        return False
    expected, actual = pattern["args"], call["args"]
    if not isinstance(actual, dict):
        return False
    if "query_topic" in expected:
        query = actual.get("query", "")
        top_k = actual.get("top_k", 5)
        return (
            set(actual) <= {"query", "top_k", "strategy"} and type(top_k) is int and 1 <= top_k <= 10
            and actual.get("strategy", "hybrid_rrf") in {"bm25", "dense", "hybrid_rrf"}
            and isinstance(query, str)
            and bool(re.search(r"\b(case|cases|clos\w*)\b", query, re.I))
            and bool(re.search(r"validat|resolution|blank|required|without", query, re.I))
        )
    if call["tool"] == "get_error_logs":
        if set(actual) - {"case_id", "occurred_at"} or actual.get("case_id") != expected.get("case_id"):
            return False
        try:
            times = [datetime.fromisoformat(value) if value is not None else None
                     for value in (actual.get("occurred_at"), expected.get("occurred_at"))]
        except (TypeError, ValueError):
            return False
        return times[0] == times[1]
    return expected == actual


def score_calls(spec: dict, calls: list[dict], previous: list[dict], logs: dict) -> dict:
    required = spec["required"]
    optional = spec.get("optional", [])
    reuse = spec["freshness"] == "not_required"
    fulfilled, attempted, fetched = set(), set(), set()
    classes = []
    used_optional = set()
    for call in calls:
        required_matches = [i for i, item in enumerate(required) if matches(item, call)]
        optional_matches = [i for i, item in enumerate(optional) if matches(item, call)]
        status = call["status"]
        executed = status not in NOT_EXECUTED
        if required_matches:
            index = required_matches[0]
            repeat = index in attempted
            classes.append("unnecessary" if repeat or not executed else "required")
            if executed:
                attempted.add(index)
                item = required[index]
                returned = {row.get("log_id") for row in (call.get("data") or {}).get("logs", [])}
                expected_logs = {logs[key]["log_id"] for key in item.get("returns_logs", [])}
                if status == item["outcome"] and expected_logs <= returned:
                    fulfilled.add(index)
                    if status in RETRIEVED:
                        fetched.add(index)
        elif optional_matches:
            index = optional_matches[0]
            classes.append("allowed" if executed and index not in used_optional else "unnecessary")
            if executed:
                used_optional.add(index)
        elif reuse and any(matches(item, call) for item in previous):
            classes.append("unnecessary")
        else:
            classes.append("incorrect")
    counts = Counter(classes)
    return {
        "classes": classes, "required_slots": len(required), "attempted_slots": len(attempted),
        "retrieved_slots": len(fetched), "fulfilled_slots": len(fulfilled),
        "tool_pass": len(fulfilled) == len(required) and not (counts["incorrect"] or counts["unnecessary"]),
    }


def rate(numerator: int, denominator: int) -> dict:
    return {"n": numerator, "d": denominator, "rate": numerator / denominator if denominator else None}


def summarize(rows: list[dict], categories: dict, manifest: dict) -> dict:
    completed = [row for row in rows if row["status"] == "completed"]
    graded = [row for row in completed if row["grade"] is not None]
    eligible = [row for row in rows if row["stale_eligible"]]
    stale_graded = [row for row in eligible if row["grade"] is not None]
    followups = [row for row in rows if row["turn"] > 1]
    refresh = [row for row in rows if row["freshness"] == "required"]
    reuse = [row for row in rows if row["freshness"] == "not_required"]
    scenario_pass = {case_id: all(row["strict_pass"] for row in rows if row["id"] == case_id)
                     for case_id in categories}
    counts = Counter(label for row in rows for label in row["classes"])
    calls = sum(counts.values())
    durations = [row["duration_ms"] for row in completed]
    refresh_slots = sum(row["required_slots"] for row in refresh)
    return {
        "manifest": manifest,
        "strict_scenario_success": rate(sum(scenario_pass.values()), len(categories)),
        "strict_category_success": {
            category: rate(sum(scenario_pass[key] for key in keys), len(keys))
            for category in sorted(set(categories.values()))
            for keys in [[key for key, value in categories.items() if value == category]]
        },
        "scenario_pass": scenario_pass,
        "strict_turn_success": rate(sum(row["strict_pass"] for row in rows), len(rows)),
        "strict_follow_up_success": rate(sum(row["strict_pass"] for row in followups), len(followups)),
        "turn_completion": rate(len(completed), len(rows)),
        "answer_judging_coverage": rate(len(graded), len(completed)),
        "answer_correctness": rate(sum(row["grade"]["facts_and_scope"] for row in graded), len(graded)),
        "entity_accuracy": rate(sum(row["grade"]["entities"] for row in graded), len(graded)),
        "grounding_accuracy": rate(sum(row["grade"]["grounded"] for row in graded), len(graded)),
        "stale_answer_rate": rate(sum(row["grade"]["stale"] for row in stale_graded), len(stale_graded)),
        "stale_judging_coverage": rate(len(stale_graded), len(eligible)),
        "refresh_attempt_slot_rate": rate(sum(row["attempted_slots"] for row in refresh), refresh_slots),
        "refresh_retrieval_slot_rate": rate(sum(row["retrieved_slots"] for row in refresh), refresh_slots),
        "refresh_attempt_turn_rate": rate(sum(row["attempted_slots"] == row["required_slots"] for row in refresh), len(refresh)),
        "refresh_retrieval_turn_rate": rate(sum(row["retrieved_slots"] == row["required_slots"] for row in refresh), len(refresh)),
        "expected_timeout": rate(sum(row["expected_timeout"] and row["fulfilled_slots"] > 0 for row in refresh),
                                 sum(row["expected_timeout"] for row in refresh)),
        "reuse_with_unnecessary_calls": rate(sum("unnecessary" in row["classes"] for row in reuse), len(reuse)),
        "tool_call_classification": {name: rate(counts[name], calls) for name in
                                     ("required", "allowed", "unnecessary", "incorrect")},
        "rejected_calls": rate(sum(row["rejected"] for row in rows), calls),
        "unexecuted_calls": rate(sum(row["unexecuted"] for row in rows), calls),
        "runtime_error_turns": sum(row["status"] == "error" for row in rows),
        "judge_error_turns": len(completed) - len(graded),
        "dependent_turns": sum(row["dependent"] for row in rows),
        "p95_turn_ms": {"value": quantiles(durations, n=100, method="inclusive")[94] if len(durations) > 1
                        else next(iter(durations), None), "d": len(durations)},
        "regression_turns": [
            {key: row[key] for key in ("id", "turn", "status", "attempted_slots", "retrieved_slots", "strict_pass", "grade")}
            for row in rows if row["id"] in {"MT01", "MT08"} and row["turn"] > 1
        ],
    }


def judge_client(model_name: str | None = None, provider: str = "configured"):
    name = model_name or os.getenv("JUDGE_MODEL") or os.environ["OPENAI_MODEL"]
    endpoint = os.getenv("JUDGE_BASE_URL") if provider == "configured" else None
    options = {"base_url": endpoint, "api_key": os.getenv("JUDGE_API_KEY") or "unused"} if endpoint else {}
    method = (os.getenv("JUDGE_OUTPUT_METHOD") if provider == "configured" else None) or "json_schema"
    settings = {"timeout": 60, "max_retries": 2, "max_tokens": 1500}
    if provider == "openai":
        settings["reasoning_effort"] = "low"
    model = ChatOpenAI(model=name, **settings, **options)
    return {"judge_model": name, "judge_output_method": method, "judge_provider": provider,
            "judge_settings": settings}, model.with_structured_output(AnswerGrade, method=method)


async def score(benchmark: Benchmark, directory: Path, *, model_name=None, provider="configured", regrade=False) -> dict:
    raw_path = directory / "raw_results.jsonl"
    raw = {entry["id"]: entry for line in raw_path.read_text(encoding="utf-8").splitlines()
           if line and (entry := json.loads(line))}
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    judge_config, judge = judge_client(model_name, provider)
    rubric = RUBRIC.read_text(encoding="utf-8")
    if manifest["input_sha256"][RUBRIC.name] != sha256(RUBRIC):
        raise ValueError("Rubric differs from the version recorded at capture")
    manifest.update(**judge_config, scorer_sha256=sha256(Path(__file__)), raw_sha256=sha256(raw_path))
    semaphore = asyncio.Semaphore(5 if provider == "openai" else 2)
    prior_grades = {}
    csv_path = directory / "scored_results.csv"
    summary_path = directory / "summary.json"
    if csv_path.exists() and summary_path.exists() and not regrade:
        prior_manifest = json.loads(summary_path.read_text(encoding="utf-8"))["manifest"]
        fields = (*judge_config, "raw_sha256", "scorer_sha256")
        if any(prior_manifest.get(key) != manifest[key] for key in fields):
            raise ValueError("Existing grades use different scoring inputs. Pass --regrade to replace them.")
        with csv_path.open(encoding="utf-8", newline="") as stream:
            prior_grades = {(row["id"], int(row["turn"])): json.loads(row["grade"]) for row in csv.DictReader(stream)}
    categories = {case["id"]: case["category"] for case in benchmark.dataset["scenarios"]}
    pending = []
    rows = []

    def strict_pass(row):
        return bool(row["grade"] and row["tool_pass"] and all(
            row["grade"][key] for key in ("facts_and_scope", "entities", "grounded")
        ))

    async def request_grade(payload):
        messages = [("system", rubric), ("human", json.dumps(payload, ensure_ascii=False))]
        for attempt in range(7):
            try:
                return await judge.ainvoke(messages)
            except RateLimitError as error:
                if attempt == 6:
                    raise
                header = error.response.headers.get("retry-after", "")
                delay = float(header) if re.fullmatch(r"\d+(\.\d+)?", header) else 15
                await asyncio.sleep(max(delay, min(15 * (attempt + 1), 60)))

    async def grade(row, payload):
        async with semaphore:
            try:
                verdict = await request_grade(payload)
                if row["stale_eligible"] != (verdict.stale is not None):
                    # Enforce the denominator even if the judge misreads the eligibility flag.
                    if row["stale_eligible"]:
                        raise ValueError("Judge did not evaluate staleness")
                    verdict.stale = None
                row["grade"] = verdict.model_dump()
            except Exception as error:
                row["judge_error"] = type(error).__name__
        row["strict_pass"] = strict_pass(row)

    for case in benchmark.dataset["scenarios"]:
        case_id = case["id"]
        transcript = raw.get(case_id, {}).get("turns", [])
        previous_patterns = []
        earlier_evidence_missing = False
        for number, turn in enumerate(case["turns"], 1):
            spec = benchmark.resolve(turn)
            recorded = transcript[number - 1] if number <= len(transcript) else {}
            calls = recorded.get("tool_calls", [])
            status = recorded.get("status", "not_run")
            scoring = score_calls(spec, calls, previous_patterns, benchmark.logs)
            row = {
                "id": case_id, "turn": number, "status": status, "category": case["category"],
                "duration_ms": recorded.get("duration_ms"), "freshness": turn["freshness"],
                "stale_eligible": (case_id, number) in STALE_TURNS, "grade": None, "strict_pass": False,
                "expected_timeout": any(item["outcome"] == "timeout" for item in spec["required"]),
                "rejected": sum(call["status"] == "rejected" for call in calls),
                "unexecuted": sum(call["status"] == "not_executed" for call in calls),
                "dependent": earlier_evidence_missing and turn["freshness"] != "initial",
                **scoring,
            }
            rows.append(row)
            saved_grade = prior_grades.get((case_id, number))
            if saved_grade is not None:
                row["grade"] = AnswerGrade.model_validate(saved_grade).model_dump()
                row["strict_pass"] = strict_pass(row)
            elif status == "completed":
                entities = {ref: benchmark.records[ref] for ref in spec["entities"] if ref in benchmark.records}
                payload = {
                    "turn_id": f"{case_id}.{number}", "stale_eligible": row["stale_eligible"],
                    "expected_facts": spec["facts"], "prohibited_claims": spec["fail_if"],
                    "expected_entities": spec["entities"], "fixture_entities": {
                        ref: {key: item[key] for key in ("case_id", "owner") if key in item}
                        for ref, item in entities.items()
                    },
                    "turns": [{key: previous.get(key) for key in ("question", "answer", "tool_calls")}
                              for previous in transcript[:number]],
                }
                pending.append(grade(row, payload))
            earlier_evidence_missing |= scoring["fulfilled_slots"] < scoring["required_slots"]
            previous_patterns.extend([*spec["required"], *spec.get("optional", [])])
    await asyncio.gather(*pending)
    with csv_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]) + ["judge_error"])
        writer.writeheader()
        for row in rows:
            writer.writerow({**row, "classes": "|".join(row["classes"]), "grade": json.dumps(row["grade"], ensure_ascii=False)})
    summary = summarize(rows, categories, manifest)
    write_json(summary_path, summary)
    return summary


async def main_async(benchmark: Benchmark, directories: list[Path], **options) -> None:
    for directory in directories:
        summary = await score(benchmark, directory, **options)
        print(f"{directory.name}: strict={summary['strict_scenario_success']}, "
              f"stale={summary['stale_answer_rate']}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directories", nargs="+", type=Path)
    parser.add_argument("--dataset", type=Path, default=ROOT / "multi_turn_dataset.json")
    parser.add_argument("--judge-model")
    parser.add_argument("--judge-provider", choices=("configured", "openai"), default="configured")
    parser.add_argument("--regrade", action="store_true", help="Replace saved judgments; preserve raw transcripts.")
    args = parser.parse_args()
    load_dotenv()
    os.environ["LANGSMITH_TRACING"] = "false"
    asyncio.run(main_async(Benchmark(args.dataset), args.directories, model_name=args.judge_model,
                           provider=args.judge_provider, regrade=args.regrade))


if __name__ == "__main__":
    main()
