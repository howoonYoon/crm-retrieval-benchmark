"""Capture one repetition of the controlled multi-turn agent benchmark."""

from __future__ import annotations

import argparse
import asyncio
from contextlib import asynccontextmanager
import hashlib
import importlib.metadata
import json
import os
import platform
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter

from .multi_turn_replay import Benchmark, ReplayMCPClient, ReplaySalesforce, ROOT
from .run_evaluation import PROJECT_ROOT, agent_runtime, create_conversation

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from openai import AuthenticationError, PermissionDeniedError


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def capture_turn(result: dict, turn: int) -> dict:
    messages = result["messages"]
    human_indices = [index for index, message in enumerate(messages) if isinstance(message, HumanMessage)]
    if len(human_indices) != turn:
        raise RuntimeError("Conversation checkpoint did not contain the expected number of user turns")
    requested = {}
    observed = {}
    for message in messages[human_indices[-1] + 1:]:
        if isinstance(message, AIMessage):
            requested.update({call["id"]: call for call in message.tool_calls})
        elif isinstance(message, ToolMessage):
            observed[message.tool_call_id] = json.loads(message.text)
    return {
        "answer": messages[-1].text,
        "tool_calls": [{
            "id": call_id, "tool": call["name"], "args": call["args"],
            **observed.get(call_id, {"status": "not_executed"}),
        } for call_id, call in requested.items()],
        "evidence": [
            item.model_dump() if hasattr(item, "model_dump") else item for item in result["evidence"]
        ],
    }


async def verify_replay(benchmark: Benchmark) -> None:
    """Probe actual wrappers independently of the agent and before any model calls."""
    probe = ReplayMCPClient()
    for scenario in benchmark.dataset["scenarios"]:
        probe.state = ReplaySalesforce(benchmark, scenario["initial_state"])
        for turn in scenario["turns"]:
            probe.state.apply(benchmark.resolve(turn.get("before", [])))
            for call in benchmark.resolve(turn["required"]):
                if call["tool"] == "search_documents":
                    continue
                try:
                    response = await probe.call_tool(call["tool"], call["args"])
                except TimeoutError:
                    if call["outcome"] != "timeout":
                        raise
                    continue
                data = response.structured_content
                if response.is_error or data["status"] != "ok" or call["outcome"] == "timeout":
                    raise ValueError(f"{scenario['id']}: unexpected replay response for {call['tool']}")
                if call["tool"] == "get_error_logs":
                    ids = {entry["log_id"] for entry in data["logs"]}
                    required = {benchmark.logs[key]["log_id"] for key in call.get("returns_logs", [])}
                    if not required <= ids or (call["outcome"] == "empty") != (not ids):
                        raise ValueError(f"{scenario['id']}: replay did not reproduce the expected log visibility")


async def warm_document_search(client: ReplayMCPClient) -> dict:
    """Initialize the shared retrievers outside the model's timed tool calls."""
    probes = [
        ("warmup", "Salesforce lead conversion duplicate account", 180),
        ("ready", "Salesforce account merge permissions", 15),
    ]
    timings = {}
    for label, query, timeout in probes:
        started = perf_counter()
        result = await client.client.call_tool(
            "search_documents", {"query": query, "strategy": "hybrid_rrf", "top_k": 3},
            read_timeout_seconds=timeout,
        )
        evidence = (result.structured_content or {}).get("evidence", [])
        if result.is_error or not evidence:
            raise RuntimeError(f"Document search {label} returned no usable evidence")
        timings[label] = {"duration_ms": round((perf_counter() - started) * 1000, 2),
                          "document_count": len(evidence), "read_timeout_seconds": timeout}
    return timings


def source_digest() -> str:
    digest = hashlib.sha256()
    for path in sorted(path for directory in ("src", "backend")
                       for path in (PROJECT_ROOT / directory).rglob("*.py")):
        digest.update(path.relative_to(PROJECT_ROOT).as_posix().encode())
        digest.update(sha256(path).encode())
    return digest.hexdigest()


def source_revision(benchmark: Benchmark, variant: str) -> str:
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=PROJECT_ROOT, text=True).strip()
    revision = git("rev-parse", "HEAD")
    if variant == "baseline":
        expected = benchmark.dataset["baseline_agent_commit"]
        changed = git("status", "--porcelain", "--", "src", "backend", "requirements.txt")
        if revision != expected or changed:
            raise SystemExit(f"Baseline requires clean agent source at {expected}")
    return revision


async def run(benchmark: Benchmark, output: Path, repeat: int, variant: str, *, warm_retrieval: bool = False) -> None:
    revision = source_revision(benchmark, variant)
    await verify_replay(benchmark)
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "status": "running", "started_at": datetime.now(timezone.utc).isoformat(),
        "variant": variant, "repeat": repeat, "agent_commit": revision,
        "agent_source_sha256": source_digest(),
        "agent_model": os.environ["OPENAI_MODEL"], "agent_model_settings": {"timeout": 20, "max_retries": 1},
        "retrieval_setup": "prewarmed" if warm_retrieval else "cold",
        "checkpoint": "in_memory", "python": platform.python_version(),
        "dependencies": {name: importlib.metadata.version(name) for name in
                         ("mcp", "langgraph", "langchain-openai", "openai", "sentence-transformers")},
        "input_sha256": {
            path.name: sha256(path) for path in (
                benchmark.path, benchmark.fixture_path,
                PROJECT_ROOT / "data/processed/documents.jsonl",
                ROOT / "multi_turn_replay.py", ROOT / "run_multi_turn.py",
                ROOT / "score_multi_turn.py", ROOT / "multi_turn_rubric.md",
            )
        },
    }
    raw_path = output / "raw_results.jsonl"
    client = ReplayMCPClient()
    try:
        async with agent_runtime(mcp_client=client) as graph, client_file(raw_path) as raw:
            schemas = [tool.model_dump(mode="json", by_alias=True) for tool in await client.list_tools()]
            manifest["tool_schema_sha256"] = hashlib.sha256(
                json.dumps(schemas, sort_keys=True).encode()
            ).hexdigest()
            write_json(output / "manifest.json", manifest)
            if warm_retrieval:
                manifest["retrieval_preflight"] = await warm_document_search(client)
                write_json(output / "manifest.json", manifest)
                print(f"Repeat {repeat} document search ready: {manifest['retrieval_preflight']}", flush=True)
            for scenario in benchmark.dataset["scenarios"]:
                client.state = ReplaySalesforce(benchmark, scenario["initial_state"])
                ask = create_conversation(graph)
                result = {"id": scenario["id"], "category": scenario["category"], "turns": []}
                for number, turn in enumerate(scenario["turns"], 1):
                    client.state.apply(benchmark.resolve(turn.get("before", [])))
                    question = benchmark.resolve(turn["query"])
                    entry = {"number": number, "question": question}
                    started = perf_counter()
                    try:
                        entry.update(capture_turn(await ask(question), number), status="completed")
                    except (AuthenticationError, PermissionDeniedError):
                        raise
                    except Exception as error:
                        entry.update(status="error", error_type=type(error).__name__)
                    entry["duration_ms"] = round((perf_counter() - started) * 1000, 2)
                    result["turns"].append(entry)
                    if entry["status"] != "completed":
                        break  # Do not resume a scenario with a missing user turn.
                raw.write(json.dumps(result, ensure_ascii=False) + "\n")
                raw.flush()
                print(f"Repeat {repeat} {scenario['id']}: {len(result['turns'])} turns, "
                      f"last={result['turns'][-1]['status']}", flush=True)
    except BaseException as error:
        manifest.update(status="interrupted", error_type=type(error).__name__)
        raise
    else:
        manifest["status"] = "completed"
    finally:
        manifest["finished_at"] = datetime.now(timezone.utc).isoformat()
        write_json(output / "manifest.json", manifest)


@asynccontextmanager
async def client_file(path: Path):
    with path.open("x", encoding="utf-8") as stream:
        yield stream


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=ROOT / "multi_turn_dataset.json")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--variant", default="baseline")
    parser.add_argument("--warm-retrieval", action="store_true")
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args()
    os.environ["LANGSMITH_TRACING"] = "false"
    benchmark = Benchmark(args.dataset)
    if args.validate_only:
        asyncio.run(verify_replay(benchmark))
        print("Replay preflight passed")
    elif args.output is not None:
        asyncio.run(run(benchmark, args.output, args.repeat, args.variant, warm_retrieval=args.warm_retrieval))
    else:
        parser.error("--output is required for capture")


if __name__ == "__main__":
    main()
