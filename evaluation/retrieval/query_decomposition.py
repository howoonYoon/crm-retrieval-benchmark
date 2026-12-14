"""Evaluate decomposition of compound questions on the existing Hybrid RRF index."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from statistics import mean
from time import perf_counter

import numpy as np
from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from langsmith import tracing_context
from pydantic import BaseModel, Field

from src.retrieval.retrievers import BM25Retriever, DenseRetriever, HybridRRFRetriever

from .evaluate import DEFAULT_DOCUMENTS, DEFAULT_QUERIES, DEFAULT_RESULTS_DIR, ROOT, first_relevant_rank, load_jsonl, recall_at_k, validate_inputs, write_csv
from .query_rewriting import FUSION_DEPTH, fuse


DECOMPOSITION_PROMPT = """Turn a Salesforce question into searches for official documentation.
Return the exact original question as the only query if one search can answer it.
For a compound question, return two or three independent searches, each targeting
a distinct requested step or evidence need. Keep the original language and carry
forward any entities, relationship direction, limits, and exclusions relevant
to each search. Do not answer the question or invent org facts or requirements.
"""
CONFIGS = ("original", "decomposed", "original_plus_decomposed")


class SearchPlan(BaseModel):
    queries: list[str] = Field(min_length=1, max_length=3)


def distinct_queries(plan: SearchPlan, original: str) -> list[str]:
    distinct = {}
    for query in plan.queries:
        normalized = " ".join(query.split())
        if normalized:
            distinct.setdefault(normalized.casefold(), normalized)
    # Treat single-query output as no decomposition, even if the model rewrote it.
    return list(distinct.values()) if len(distinct) > 1 else [original]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", help="Decomposition model. Defaults to OPENAI_MODEL in .env.")
    parser.add_argument("--results-dir", type=Path, default=DEFAULT_RESULTS_DIR / "query_decomposition")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    model_name = args.model or os.getenv("OPENAI_MODEL")
    if not model_name:
        parser.error("Set OPENAI_MODEL or pass --model.")

    docs, questions = load_jsonl(DEFAULT_DOCUMENTS), load_jsonl(DEFAULT_QUERIES)
    validate_inputs(docs, questions)
    retriever = HybridRRFRetriever(
        BM25Retriever(docs), DenseRetriever(docs, cache_dir=DEFAULT_DOCUMENTS.parent / "embedding_cache"),
    )
    model = ChatOpenAI(model=model_name, timeout=30, max_retries=1).with_structured_output(SearchPlan, method="json_schema", strict=True)

    def decompose(question: str) -> list[str]:
        with tracing_context(enabled=False):
            plan = model.invoke([("system", DECOMPOSITION_PROMPT), ("human", question)])
        return distinct_queries(plan, question)

    retriever.search(questions[0]["query"], top_k=FUSION_DEPTH)
    decompose("How do I retrieve a Salesforce Case and inspect its error logs?")
    rows = []
    for question in questions:
        original = question["query"]
        start = perf_counter()
        original_rank = retriever.search(original, top_k=FUSION_DEPTH)
        original_ms = (perf_counter() - start) * 1000

        start = perf_counter()
        subqueries = decompose(original)
        plan_ms = (perf_counter() - start) * 1000
        if len(subqueries) == 1:
            split_results = combined_results = original_rank[:5]
            split_ms = combined_ms = original_ms
        else:
            ranks = []
            extra_search_ms = 0.0
            original_already_used = False
            for query in subqueries:
                if query.casefold() == " ".join(original.split()).casefold():
                    ranks.append(original_rank)
                    original_already_used = True
                    continue
                start = perf_counter()
                ranks.append(retriever.search(query, top_k=FUSION_DEPTH))
                extra_search_ms += (perf_counter() - start) * 1000
            start = perf_counter()
            split_results = fuse(*ranks)
            split_ms = extra_search_ms + original_ms * original_already_used + (perf_counter() - start) * 1000
            start = perf_counter()
            combined_results = fuse(*ranks) if original_already_used else fuse(original_rank, *ranks)
            combined_ms = extra_search_ms + original_ms + (perf_counter() - start) * 1000

        gold = set(question["relevant_doc_ids"])
        for config, results, model_ms, retrieval_ms in (
            ("original", original_rank[:5], 0.0, original_ms),
            ("decomposed", split_results, plan_ms, split_ms),
            ("original_plus_decomposed", combined_results, plan_ms, combined_ms),
        ):
            rank = first_relevant_rank(results, gold)
            rows.append({
                "config": config, "query_id": question["query_id"], "original_query": original,
                "subqueries": json.dumps(subqueries, ensure_ascii=False) if config != "original" else "",
                "recall_at_5": recall_at_k(results, gold), "reciprocal_rank": 1 / rank if rank else 0.0,
                "first_relevant_rank": rank, "planning_ms": model_ms, "retrieval_ms": retrieval_ms,
                "latency_ms": model_ms + retrieval_ms, "top5_doc_ids": "|".join(hit.doc_id for hit in results),
            })
        write_csv(args.results_dir / "per_query_results.csv", rows)
        print(f"{question['query_id']} complete ({len(subqueries)} searches in the decomposition plan)", flush=True)

    metrics = []
    for config in CONFIGS:
        group = [row for row in rows if row["config"] == config]
        metrics.append({
            "config": config, "num_queries": len(group), "decomposition_model": model_name if config != "original" else "",
            "recall_at_5": mean(row["recall_at_5"] for row in group), "mrr_at_5": mean(row["reciprocal_rank"] for row in group),
            "zero_hit_queries": sum(not row["first_relevant_rank"] for row in group),
            "p95_latency_ms": float(np.percentile([row["latency_ms"] for row in group], 95)),
        })
    write_csv(args.results_dir / "metrics.csv", metrics)


if __name__ == "__main__":
    main()
