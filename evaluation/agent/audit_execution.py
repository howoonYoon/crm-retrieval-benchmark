"""Cross-check required reads against the captured MCP exchanges in each turn."""

import argparse
import json
from collections import Counter
from pathlib import Path


def audit(directory: Path) -> dict:
    totals = Counter()
    turns = []
    seen = set()
    with (directory / "raw_results.jsonl").open(encoding="utf-8") as stream:
        for line in stream:
            scenario = json.loads(line)
            for turn in scenario["turns"]:
                audit_data = turn["policy_audit"]
                plan = audit_data["plan"]
                if plan["turn_id"] in seen:
                    raise ValueError("Duplicate turn ID")
                seen.add(plan["turn_id"])
                observed = {}
                for call in turn["tool_calls"]:
                    args = dict(call["args"])
                    if call["tool"] == "search_documents":
                        args.setdefault("strategy", "hybrid_rrf")
                    key = (call["tool"], json.dumps(args, sort_keys=True))
                    observed.setdefault(key, call["status"])
                outcomes = []
                for read, execution in zip(plan["required"], audit_data["required_execution"], strict=True):
                    key = (read["tool"], json.dumps(read["args"], sort_keys=True))
                    status = observed.get(key, "missing")
                    if (execution["turn_id"] != plan["turn_id"] or execution["tool"] != read["tool"]
                            or execution["args"] != read["args"] or execution["status"] != status):
                        status = "mismatch" if status != "missing" else status
                    totals[status] += 1
                    outcomes.append({"tool": read["tool"], "status": status})
                turns.append({"id": scenario["id"], "turn": turn["number"], "intent": plan["intent"],
                              "needs_scope": plan["needs_scope"], "planned_reads": outcomes,
                              "actual_call_count": len(turn["tool_calls"])})
    return {"turn_count": len(turns), "planned_count": sum(totals.values()),
            "outcomes": dict(totals), "turns": turns}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    directory = parser.parse_args().directory
    result = audit(directory)
    (directory / "execution_audit.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(result["outcomes"])
    if {"missing", "mismatch", "not_executed"} & result["outcomes"].keys():
        raise SystemExit(1)
