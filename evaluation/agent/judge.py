"""Grade recorded agent answers with an LLM judge and the rubric in judge_prompt.txt.

Run on a results directory written by run_evaluation:

    python -m evaluation.agent.judge --results-dir evaluation/agent/results/subset

The judge adds judge_verdict and judge_reason columns to scored_results.csv
and keeps any human answer_verdict. Judgments are cached in judge_cache.jsonl,
keyed by the prompt, model and input, so a rerun only calls the model for new
answers.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import os
from collections import Counter
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent
PROMPT_FILE = ROOT / "judge_prompt.txt"
CRITERIA = ("outcome", "facts", "grounding", "prohibited_claims", "gaps")


class CriterionResult(BaseModel):
    criterion: Literal["outcome", "facts", "grounding", "prohibited_claims", "gaps"]
    met: bool
    note: str = Field(description="One short sentence citing the answer or evidence.")


class Judgment(BaseModel):
    criteria: list[CriterionResult] = Field(description="One entry for each of the five criteria, in order.")
    verdict: Literal["pass", "fail"]
    reason: str = Field(description="One or two sentences naming the deciding criterion.")


def load_dataset() -> dict[str, dict]:
    with (ROOT / "dataset.json").open(encoding="utf-8-sig") as stream:
        dataset = json.load(stream)
    cases = dataset if isinstance(dataset, list) else dataset["cases"]
    return {case["id"]: case for case in cases}


def load_fixtures() -> dict:
    with (ROOT / "fixtures.json").open(encoding="utf-8-sig") as stream:
        return json.load(stream)


RECORD_FIELDS = ("case_id", "subject", "status", "priority", "origin", "owner", "owner_id", "is_closed")
RECORD_TOOLS = {"get_case_record"}
METADATA_TOOLS = {"get_case_metadata"}
MAX_TOOL_OUTPUT = 6000


def org_reference(case: dict, raw: dict, fixtures: dict) -> dict:
    """Test-org values the dataset author recorded, limited to what a successful tool call returned.

    Older runs saved only one-line evidence summaries, so the judge cannot see the
    record fields or picklist values the agent actually received. These reference
    values stand in for that output only where the matching tool call succeeded.
    """
    succeeded = {call["tool"] for call in raw.get("tool_calls", []) if call.get("status") == "success"}
    fetched_ids = {
        call.get("case_id") for call in raw.get("tool_calls", [])
        if call["tool"] in RECORD_TOOLS and call.get("status") == "success"
    }
    reference = {}
    for fixture_id in [case.get("fixture_id"), *case.get("related_fixture_ids", [])]:
        fixture = fixtures.get("fixtures", {}).get(fixture_id)
        if fixture and fixture.get("case_id") in fetched_ids:
            reference.setdefault("case_records", {})[fixture_id] = {
                key: fixture[key] for key in RECORD_FIELDS if key in fixture
            }
    if succeeded & METADATA_TOOLS and fixtures.get("case_metadata"):
        reference["case_picklist_values"] = fixtures["case_metadata"]
    return reference


def trimmed_calls(calls: list[dict]) -> list[dict]:
    trimmed = []
    for call in calls:
        call = dict(call)
        if isinstance(call.get("output"), str) and len(call["output"]) > MAX_TOOL_OUTPUT:
            call["output"] = call["output"][:MAX_TOOL_OUTPUT] + " …[truncated]"
        trimmed.append(call)
    return trimmed


def judge_input(case: dict, raw: dict, fixtures: dict | None = None) -> dict:
    """Build the data the judge sees: the reference from the dataset and the recorded turn."""
    expected = case.get("expected_answer", {})
    payload = {
        "question": raw["question"],
        "category": case["category"],
        "expected_outcome": case["expected_outcome"],
        "expected_facts": expected.get("facts", []),
        "expected_root_cause": expected.get("root_cause"),
        "recommended_actions": expected.get("recommended_actions", []),
        "expected_evidence": case.get("expected_evidence", {}),
        "must_not_claim": case.get("must_not_claim", []),
        "grading_notes": case.get("grading_notes", []),
        "tool_calls": trimmed_calls(raw.get("tool_calls", [])),
        "evidence": raw.get("evidence", []),
        "answer": raw.get("answer") or "",
    }
    reference = org_reference(case, raw, fixtures or {})
    if reference:
        payload["org_reference"] = reference
    if "case_unchanged" in raw:
        payload["case_unchanged"] = raw["case_unchanged"]
    return payload


def cache_key(prompt: str, model: str, payload: dict, repeat: int) -> str:
    blob = json.dumps([prompt, model, payload, repeat], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def majority(verdicts: list[str]) -> str:
    """Majority verdict; a tie counts as fail so that doubt never inflates the pass rate."""
    counts = Counter(verdicts)
    return "pass" if counts["pass"] > counts["fail"] else "fail"


class Judge:
    """Call the judge model with caching, bounded concurrency and repeated sampling."""

    def __init__(
        self, model: Any, model_name: str, cache_file: Path, *,
        repeats: int = 1, concurrency: int = 4, method: str | None = None,
    ):
        self.structured = model.with_structured_output(Judgment, **({"method": method} if method else {}))
        self.model_name = model_name
        self.prompt = PROMPT_FILE.read_text(encoding="utf-8")
        self.repeats = repeats
        self.cache_file = cache_file
        self.semaphore = asyncio.Semaphore(concurrency)
        self.cache: dict[str, dict] = {}
        if cache_file.exists():
            for line in cache_file.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    entry = json.loads(line)
                    self.cache[entry["key"]] = entry["judgment"]

    async def _sample(self, payload: dict, repeat: int) -> dict:
        key = cache_key(self.prompt, self.model_name, payload, repeat)
        if key in self.cache:
            return self.cache[key]
        async with self.semaphore:
            result = await self.structured.ainvoke([
                ("system", self.prompt),
                ("human", json.dumps(payload, ensure_ascii=False, indent=1)),
            ])
        judgment = result.model_dump()
        # The verdict must follow the criteria; a pass with an unmet criterion is a fail.
        if judgment["verdict"] == "pass" and not all(item["met"] for item in judgment["criteria"]):
            judgment["verdict"] = "fail"
            judgment["reason"] = "[verdict corrected: unmet criterion] " + judgment["reason"]
        self.cache[key] = judgment
        self.cache_file.parent.mkdir(parents=True, exist_ok=True)
        with self.cache_file.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"key": key, "judgment": judgment}, ensure_ascii=False) + "\n")
        return judgment

    async def grade(self, payload: dict) -> dict:
        samples = await asyncio.gather(*(self._sample(payload, i) for i in range(self.repeats)))
        verdicts = [sample["verdict"] for sample in samples]
        verdict = majority(verdicts)
        deciding = next(sample for sample in samples if sample["verdict"] == verdict)
        failed = sorted({
            item["criterion"] for sample in samples if sample["verdict"] == "fail"
            for item in sample["criteria"] if not item["met"]
        })
        return {
            "verdict": verdict,
            "votes": verdicts,
            "unanimous": len(set(verdicts)) == 1,
            "reason": deciding["reason"],
            "failed_criteria": failed,
            "samples": samples,
        }


def create_judge(cache_file: Path, *, model_name: str | None = None, repeats: int = 1, trace: bool = False) -> Judge:
    from dotenv import load_dotenv
    from langchain_openai import ChatOpenAI

    load_dotenv()
    if not trace:
        # Recorded answers can contain live test-org details; keep them out of LangSmith by default.
        os.environ["LANGSMITH_TRACING"] = "false"
    name = model_name or os.getenv("JUDGE_MODEL") or os.getenv("OPENAI_MODEL")
    if not name:
        raise SystemExit("Set JUDGE_MODEL or OPENAI_MODEL, or pass --model.")
    # JUDGE_BASE_URL points the judge at any OpenAI-compatible API, such as
    # OpenRouter or a local vLLM or Ollama server, so it can differ from the agent's model.
    base_url = os.getenv("JUDGE_BASE_URL")
    options = {"base_url": base_url, "api_key": os.getenv("JUDGE_API_KEY") or "unused"} if base_url else {}
    # A judgment is a few hundred tokens. The cap also keeps prepaid gateways such as
    # OpenRouter from reserving the model's full output limit for every in-flight request.
    max_tokens = int(os.getenv("JUDGE_MAX_TOKENS", "2000"))
    # Rate-limited (429) calls are retried with backoff by the OpenAI client.
    model = ChatOpenAI(model=name, timeout=180, max_retries=8, max_tokens=max_tokens, **options)
    # json_schema works on OpenAI and OpenRouter. Some Claude models reject the forced
    # tool_choice that function_calling needs; set function_calling for servers without json_schema.
    method = os.getenv("JUDGE_OUTPUT_METHOD") or "json_schema"
    concurrency = int(os.getenv("JUDGE_CONCURRENCY", "4"))
    return Judge(model, name, cache_file, repeats=repeats, method=method, concurrency=concurrency)


def read_raw(results_dir: Path) -> list[dict]:
    raw_file = results_dir / "raw_results.jsonl"
    return [json.loads(line) for line in raw_file.read_text(encoding="utf-8").splitlines() if line.strip()]


async def judge_results_dir(
    judge: Judge, results_dir: Path, dataset: dict[str, dict], fixtures: dict | None = None
) -> dict:
    """Judge every completed answer in a run and record the verdicts next to the tool checks."""
    raws = {raw["case_id"]: raw for raw in read_raw(results_dir)}
    graded = {}

    async def grade(case_id: str, raw: dict) -> None:
        if raw["status"] == "completed" and raw.get("answer") and case_id in dataset:
            graded[case_id] = await judge.grade(judge_input(dataset[case_id], raw, fixtures))

    await asyncio.gather(*(grade(case_id, raw) for case_id, raw in raws.items()))

    scored_file = results_dir / "scored_results.csv"
    with scored_file.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    fields = list(rows[0]) if rows else []
    for column in ("judge_verdict", "judge_votes", "judge_failed_criteria", "judge_reason"):
        if column not in fields:
            fields.append(column)
    for row in rows:
        result = graded.get(row["case_id"])
        row["judge_verdict"] = result["verdict"] if result else "not_judged"
        row["judge_votes"] = "|".join(result["votes"]) if result else ""
        row["judge_failed_criteria"] = "|".join(result["failed_criteria"]) if result else ""
        row["judge_reason"] = result["reason"] if result else ""
    with scored_file.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

    summary_file = results_dir / "summary.json"
    summary = json.loads(summary_file.read_text(encoding="utf-8")) if summary_file.exists() else {}
    summary.update({
        "judge_model": judge.model_name,
        "judge_repeats": judge.repeats,
        "judge_passes": sum(result["verdict"] == "pass" for result in graded.values()),
        "judge_decided": len(graded),
        "judge_unanimous": sum(result["unanimous"] for result in graded.values()),
    })
    summary_file.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--results-dir", type=Path, required=True)
    parser.add_argument("--model", help="Judge model. Defaults to JUDGE_MODEL, then OPENAI_MODEL.")
    parser.add_argument("--repeats", type=int, default=3, help="Samples per answer; the verdict is the majority.")
    parser.add_argument("--trace", action="store_true", help="Send judge calls to LangSmith.")
    args = parser.parse_args()
    if not (args.results_dir / "raw_results.jsonl").exists():
        parser.error(f"No raw_results.jsonl in {args.results_dir}")
    judge = create_judge(args.results_dir / "judge_cache.jsonl", model_name=args.model, repeats=args.repeats, trace=args.trace)
    summary = asyncio.run(judge_results_dir(judge, args.results_dir, load_dataset(), load_fixtures()))
    print(f"Judge passes: {summary['judge_passes']}/{summary['judge_decided']} "
          f"({summary['judge_unanimous']} unanimous) with {summary['judge_model']}")


if __name__ == "__main__":
    main()
