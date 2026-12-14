"""Exercise MT01 and MT08 through the API's real Redis checkpoint path."""

from __future__ import annotations

import argparse
import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import patch

import httpx

from .multi_turn_replay import Benchmark, ReplayMCPClient, ReplaySalesforce
from .run_multi_turn import capture_turn, write_json
from .run_evaluation import agent_runtime
from backend import api


async def check(output: Path) -> None:
    benchmark = Benchmark()
    replay = ReplayMCPClient()
    previous_ids = set()
    checked = []
    captured = []
    active_turn = 0

    @asynccontextmanager
    async def evaluation_runtime(checkpointer=None):
        async with agent_runtime(checkpointer, mcp_client=replay) as graph:
            yield graph

    real_run_turn = api.run_turn

    async def observe(graph, question, config):
        result = await real_run_turn(graph, question, config)
        captured.append(capture_turn(result, active_turn))
        return result

    with patch.object(api, "agent_runtime", evaluation_runtime), patch.object(api, "run_turn", observe):
        async with api.app.router.lifespan_context(api.app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://eval") as http:
                for case in benchmark.dataset["scenarios"]:
                    if case["id"] not in {"MT01", "MT08"}:
                        continue
                    replay.state = ReplaySalesforce(benchmark, case["initial_state"])
                    session_id = None
                    details = []
                    for active_turn, turn in enumerate(case["turns"], 1):
                        replay.state.apply(benchmark.resolve(turn.get("before", [])))
                        payload = {"question": benchmark.resolve(turn["query"]), "session_id": session_id}
                        response = await http.post("/chat", json=payload)
                        response.raise_for_status()
                        returned = response.json()["session_id"]
                        if session_id is not None and session_id != returned:
                            raise RuntimeError("API switched sessions during a scenario")
                        if session_id is None and returned in previous_ids:
                            raise RuntimeError("API reused a session from another scenario")
                        session_id = returned
                        details.append({
                            "turn": active_turn,
                            "tools": [{"tool": call["tool"], "status": call["status"]}
                                      for call in captured[-1]["tool_calls"]],
                        })
                    previous_ids.add(session_id)
                    checked.append({"id": case["id"], "turns": details})
    write_json(output, {"checkpoint": "redis", "distinct_sessions": len(previous_ids),
                        "verified_turn_counts": len(captured), "scenarios": checked})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not os.getenv("REDIS_URL"):
        parser.error("Set REDIS_URL to a dedicated disposable Redis instance")
    os.environ["LANGSMITH_TRACING"] = "false"
    asyncio.run(check(args.output))


if __name__ == "__main__":
    main()
