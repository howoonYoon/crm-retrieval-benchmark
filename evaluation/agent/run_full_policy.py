"""Run the warm benchmark with a per-turn plan and actual execution audit."""

import argparse
import asyncio
import os
from pathlib import Path
from unittest.mock import patch

from . import run_multi_turn

from agent.full_policy import required_outcomes


def capture_turn_with_audit(result: dict, turn: int) -> dict:
    captured = CAPTURE_TURN(result, turn)
    captured["policy_audit"] = {
        "plan": result["policy_plan"],
        "required_execution": required_outcomes(result),
    }
    return captured


CAPTURE_TURN = run_multi_turn.capture_turn


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeat", type=int, required=True)
    parser.add_argument("--llm-planner", action="store_true", help="Use model-selected required reads.")
    parser.add_argument("--dataset", type=Path, default=run_multi_turn.ROOT / "multi_turn_dataset.json")
    args = parser.parse_args()
    os.environ["CRM_FULL_POLICY"] = "false" if args.llm_planner else "true"
    os.environ["CRM_LLM_PLANNER"] = "true" if args.llm_planner else "false"
    variant = "llm_planner" if args.llm_planner else "full_policy"
    os.environ["LANGSMITH_TRACING"] = "false"
    with patch.object(run_multi_turn, "capture_turn", capture_turn_with_audit):
        asyncio.run(run_multi_turn.run(
            run_multi_turn.Benchmark(args.dataset), args.output, args.repeat, variant, warm_retrieval=True,
        ))


if __name__ == "__main__":
    main()
