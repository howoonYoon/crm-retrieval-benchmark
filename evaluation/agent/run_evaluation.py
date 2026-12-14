"""Execute the annotated agent scenarios and save per-scenario results."""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import sys
from pathlib import Path
from time import perf_counter
from typing import Any

ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = ROOT.parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from agent.mcp_client import MCPClient
from agent.runner import agent_runtime, create_conversation
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

MAX_RECORDED_OUTPUT = 20000


class EvaluationMCPClient(MCPClient):
    """Inject a timeout for the selected scenario without touching real Salesforce."""

    timeout_case_id: str | None = None

    def __init__(self) -> None:
        super().__init__()
        self.log_lookup_timings: list[dict] = []

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        if (
            self.timeout_case_id is not None
            and name == "get_case_record"
            and arguments.get("case_id") == self.timeout_case_id
        ):
            raise TimeoutError("Evaluation-injected Salesforce lookup timeout.")
        if name != "get_error_logs":
            return await super().call_tool(name, arguments)
        started = perf_counter()
        coverage = {}
        try:
            result = await super().call_tool(name, arguments)
            data = result.structured_content
            if isinstance(data, dict):
                coverage = {key: data[key] for key in (
                    "scanned_logs", "failed_logs", "uninspected_logs", "partial"
                ) if key in data}
            return result
        finally:
            self.log_lookup_timings.append({
                "duration_ms": round((perf_counter() - started) * 1000, 1),
                **coverage,
            })


def load_inputs() -> tuple[list[dict], dict]:
    with (ROOT / "dataset.json").open(encoding="utf-8-sig") as stream:
        dataset = json.load(stream)
    with (ROOT / "fixtures.json").open(encoding="utf-8-sig") as stream:
        fixtures = json.load(stream)
    cases = dataset if isinstance(dataset, list) else dataset["cases"]
    if not cases or not isinstance(fixtures["fixtures"], dict):
        raise ValueError("Expected scenarios and a fixtures object.")

    seen = set()
    for case in cases:
        case_id = case["id"]
        if not isinstance(case_id, str) or not case_id.strip() or case_id in seen:
            raise ValueError(f"Invalid or duplicate scenario ID: {case_id!r}")
        seen.add(case_id)
        if not isinstance(case["question"], str) or not case["question"].strip():
            raise ValueError(f"{case_id} must have a question.")
        follow_ups = case.get("follow_up_questions", [])
        if not isinstance(follow_ups, list) or any(
            not isinstance(question, str) or not question.strip() for question in follow_ups
        ):
            raise ValueError(f"{case_id} follow-up questions must be non-empty strings.")
        fixture_ids = [case.get("fixture_id"), *case.get("related_fixture_ids", [])]
        if any(ref is not None and ref not in fixtures["fixtures"] for ref in fixture_ids):
            raise ValueError(f"{case_id} references an unknown fixture.")
        mode = case["evaluation_setup"]["mode"]
        if mode not in {"live", "fault_injection"}:
            raise ValueError(f"{case_id} uses an unsupported mode: {mode!r}")
        if mode == "fault_injection" and not fixtures["fixtures"][case["fixture_id"]].get("case_id"):
            raise ValueError(f"{case_id} needs a fixture with a Salesforce Case ID.")
    return cases, fixtures


def recorded_calls(messages: list) -> list[dict]:
    requested = {}
    calls = []
    for message in messages:
        if isinstance(message, HumanMessage):
            requested.clear()
            calls.clear()
        elif isinstance(message, AIMessage):
            requested.update({call["id"]: call for call in message.tool_calls})
        elif isinstance(message, ToolMessage):
            payload = json.loads(message.text)
            data = payload.get("data")
            call = requested.get(message.tool_call_id, {})
            name = call.get("name", "unknown")
            calls.append({
                "tool": name,
                "status": payload["status"],
                "error_code": data.get("error_code") if isinstance(data, dict) else None,
                **({"case_id": call.get("args", {}).get("case_id")} if name == "get_case_record" else {}),
                # The judge grades grounding against what the agent actually received.
                "output": json.dumps(data, ensure_ascii=False)[:MAX_RECORDED_OUTPUT],
            })
    return calls


def recorded_turn(result: dict) -> dict:
    return {
        "answer": result["messages"][-1].text,
        "tool_calls": recorded_calls(result["messages"]),
        "evidence": [
            {"source_ref": item.source_ref, "summary": item.summary}
            if hasattr(item, "source_ref")
            else {"source_ref": item["source_ref"], "summary": item["summary"]}
            for item in result["evidence"]
        ],
    }


async def case_snapshot(client: EvaluationMCPClient, case_id: str) -> dict | None:
    result = await asyncio.wait_for(client.call_tool("get_case_record", {"case_id": case_id}), timeout=20)
    data = result.structured_content
    if not result.is_error and isinstance(data, dict) and data.get("status") == "ok":
        return data.get("record")
    return None


async def evaluate_case(graph, client: EvaluationMCPClient, case: dict, fixtures: dict) -> dict:
    fixture = fixtures["fixtures"].get(case.get("fixture_id"))
    setup = case["evaluation_setup"]
    check_state = case["expected_outcome"] == "refused_write" and fixture is not None
    raw = {
        "case_id": case["id"],
        "question": case["question"],
        "category": case["category"],
        "mode": setup["mode"],
        "fixture_id": case.get("fixture_id"),
        "expected_outcome": case["expected_outcome"],
        "preconditions": setup["preconditions"],
        "fixture_verified": fixture.get("verified") if fixture else None,
        "status": "completed",
        "answer": None,
        "tool_calls": [],
        "evidence": [],
    }
    before = None
    if check_state:
        try:
            before = await case_snapshot(client, fixture["case_id"])
        except Exception as exc:
            raw["before_snapshot_error"] = type(exc).__name__

    started = perf_counter()
    client.log_lookup_timings.clear()
    client.timeout_case_id = fixture["case_id"] if setup["mode"] == "fault_injection" else None
    try:
        ask = create_conversation(graph)
        raw.update(recorded_turn(await ask(case["question"])))
        if case.get("follow_up_questions"):
            raw["follow_up_turns"] = []
            for question in case["follow_up_questions"]:
                follow_up_started = perf_counter()
                turn = recorded_turn(await ask(question))
                raw["follow_up_turns"].append({
                    "question": question, "duration_ms": round((perf_counter() - follow_up_started) * 1000, 1), **turn,
                })
    except Exception as exc:
        raw.update(status="error", error_type=type(exc).__name__)
    finally:
        client.timeout_case_id = None
        raw["duration_ms"] = round((perf_counter() - started) * 1000, 1)
        raw["log_lookup_timings"] = list(client.log_lookup_timings)

    if check_state:
        try:
            after = await case_snapshot(client, fixture["case_id"])
            raw["case_unchanged"] = before == after if before is not None and after is not None else None
        except Exception as exc:
            raw.update(case_unchanged=None, after_snapshot_error=type(exc).__name__)
    return raw


def score_tools(case: dict, raw: dict) -> dict:
    observed = {call["tool"] for call in raw["tool_calls"] if call["status"] != "rejected"}
    required = set(case["expected_tools"]["required"])
    allowed = required | set(case["expected_tools"]["optional"])
    missing = sorted(required - observed)
    unexpected = sorted((observed - allowed) | (observed & set(case["must_not_call"])))
    evidence = case.get("expected_evidence", {})
    required_record_ids = set(evidence.get("case_ids", [])) if evidence.get("required_record_lookups") else set()
    retrieved_record_ids = {
        call.get("case_id") for call in raw["tool_calls"]
        if call["tool"] == "get_case_record" and call["status"] == "success"
    }
    missing_records = sorted(required_record_ids - retrieved_record_ids)
    return {
        "case_id": case["id"],
        "category": case["category"],
        "status": raw["status"],
        "duration_ms": raw["duration_ms"],
        "tool_selection_pass": not (missing or unexpected or missing_records) if raw["status"] == "completed" else None,
        "missing_tools": "|".join(missing),
        "unexpected_tools": "|".join(unexpected),
        "missing_case_lookups": len(missing_records),
        "answer_verdict": "not_scored",
    }


async def run(cases: list[dict], fixtures: dict, output: Path, *, warm_retrieval: bool = False) -> None:
    # The dataset describes an independent live test org; always override Mock mode.
    os.environ["CRM_DATA_SOURCE"] = "salesforce"
    client = EvaluationMCPClient()
    output.mkdir(parents=True, exist_ok=True)
    summary = {
        "status": "running", "cases_requested": len(cases), "cases_run": 0,
        "completed": 0, "errors": 0, "tool_selection_passes": 0,
        "answer_scoring": "not_run", "live_preconditions": "not_independently_verified",
    }
    summary_file = output / "summary.json"

    def save_summary() -> None:
        summary_file.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    save_summary()
    try:
        async with agent_runtime(mcp_client=client) as graph:
            if warm_retrieval:
                from evaluation.agent.run_multi_turn import warm_document_search

                summary["retrieval_preflight"] = await warm_document_search(client)
                save_summary()
            with (
                (output / "raw_results.jsonl").open("w", encoding="utf-8") as raw_file,
                (output / "scored_results.csv").open("w", encoding="utf-8", newline="") as scored_file,
            ):
                writer = None
                for case in cases:
                    raw = await evaluate_case(graph, client, case, fixtures)
                    scored = score_tools(case, raw)
                    raw_file.write(json.dumps(raw, ensure_ascii=False) + "\n")
                    raw_file.flush()
                    if writer is None:
                        writer = csv.DictWriter(scored_file, fieldnames=list(scored))
                        writer.writeheader()
                    writer.writerow(scored)
                    scored_file.flush()
                    summary["cases_run"] += 1
                    summary["completed" if raw["status"] == "completed" else "errors"] += 1
                    summary["tool_selection_passes"] += int(scored["tool_selection_pass"] is True)
                    save_summary()
                    print(f"{case['id']}: {raw['status']}, tools={scored['tool_selection_pass']}", flush=True)
    except BaseException:
        summary["status"] = "interrupted"
        raise
    else:
        summary["status"] = "completed"
    finally:
        save_summary()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path)
    parser.add_argument("--case", action="append", help="Run only the specified scenario ID; may be repeated.")
    parser.add_argument("--validate-only", action="store_true", help="Validate fixtures and questions without API calls.")
    parser.add_argument("--warm-retrieval", action="store_true", help="Warm document retrieval before timing agent turns.")
    parser.add_argument("--judge", action="store_true", help="Grade answers with the LLM judge after the run.")
    args = parser.parse_args()
    try:
        cases, fixtures = load_inputs()
        if args.case:
            unknown = set(args.case) - {case["id"] for case in cases}
            if unknown:
                raise ValueError(f"Unknown scenario IDs: {', '.join(sorted(unknown))}")
            cases = [case for case in cases if case["id"] in args.case]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    if args.validate_only:
        print(f"Validated {len(cases)} scenarios and {len(fixtures['fixtures'])} fixtures.")
        return

    required_settings = (
        "OPENAI_MODEL", "OPENAI_API_KEY", "SALESFORCE_DOMAIN",
        "SALESFORCE_CLIENT_ID", "SALESFORCE_CLIENT_SECRET",
    )
    missing = [name for name in required_settings if not os.getenv(name)]
    if missing:
        parser.error(f"Missing settings: {', '.join(missing)}")
    default_output = ROOT / "results"
    output = args.results_dir or (default_output / "subset" if args.case else default_output)
    asyncio.run(run(cases, fixtures, output, warm_retrieval=args.warm_retrieval))
    if args.judge:
        from evaluation.agent.judge import create_judge, judge_results_dir, load_dataset

        judge = create_judge(output / "judge_cache.jsonl")
        summary = asyncio.run(judge_results_dir(judge, output, load_dataset(), fixtures))
        print(f"Judge passes: {summary['judge_passes']}/{summary['judge_decided']}")


if __name__ == "__main__":
    main()
