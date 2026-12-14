"""Compare original, rewritten, and rank-fused Hybrid RRF queries."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from statistics import mean
from time import perf_counter

import numpy as np
from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from langsmith import tracing_context

from src.retrieval.retrievers import BM25Retriever, DenseRetriever, HybridRRFRetriever, SearchResult

from .evaluate import DEFAULT_DOCUMENTS, DEFAULT_QUERIES, DEFAULT_RESULTS_DIR, ROOT, first_relevant_rank, load_jsonl, recall_at_k, validate_inputs, write_csv


REWRITE_PROMPT = (
    "Rewrite the user's Salesforce question as one focused search query for a documentation index. "
    "Preserve the original language, entities, the direction of record changes, negative constraints "
    "and all requested outcomes. Use likely Salesforce terminology when clearly implied. Do not answer "
    "the question or assume an implementation the user did not specify. Return only the search query."
)
CONFIGS = ("original", "rewritten", "original_plus_rewritten")
FUSION_DEPTH = 20


def fuse(*rankings: list[SearchResult]) -> list[SearchResult]:
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, result in enumerate(ranking, 1):
            scores[result.doc_id] = scores.get(result.doc_id, 0) + 1 / (60 + rank)
    ordered = sorted(scores, key=scores.__getitem__, reverse=True)
    return [SearchResult(doc_id, scores[doc_id]) for doc_id in ordered[:5]]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", help="Rewrite model. Defaults to OPENAI_MODEL from .env.")
    parser.add_argument("--results-dir", type=Path, default=DEFAULT_RESULTS_DIR / "query_rewriting")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    model_name = args.model or os.getenv("OPENAI_MODEL")
    if not model_name:
        parser.error("Set OPENAI_MODEL or pass --model.")

    docs = load_jsonl(DEFAULT_DOCUMENTS)
    queries = load_jsonl(DEFAULT_QUERIES)
    validate_inputs(docs, queries)
    retriever = HybridRRFRetriever(
        BM25Retriever(docs), DenseRetriever(docs, cache_dir=DEFAULT_DOCUMENTS.parent / "embedding_cache"),
    )
    model = ChatOpenAI(model=model_name, timeout=30, max_retries=1)

    def rewrite(question: str) -> str:
        with tracing_context(enabled=False):
            text = model.invoke([("system", REWRITE_PROMPT), ("human", question)]).text.strip()
        if not text:
            raise ValueError("Rewrite returned an empty query.")
        return text

    retriever.search(queries[0]["query"], top_k=FUSION_DEPTH)
    rewrite("How can a Salesforce administrator find Case field settings?")
    rows = []
    for query in queries:
        original = query["query"]
        start = perf_counter()
        original_rank = retriever.search(original, top_k=FUSION_DEPTH)
        original_ms = (perf_counter() - start) * 1000

        start = perf_counter()
        rewritten = rewrite(original)
        rewrite_ms = (perf_counter() - start) * 1000
        start = perf_counter()
        rewritten_rank = retriever.search(rewritten, top_k=FUSION_DEPTH)
        rewritten_ms = (perf_counter() - start) * 1000

        start = perf_counter()
        fused = fuse(original_rank, rewritten_rank)
        fusion_ms = (perf_counter() - start) * 1000
        runs = (
            ("original", original_rank[:5], 0.0, original_ms),
            ("rewritten", rewritten_rank[:5], rewrite_ms, rewritten_ms),
            ("original_plus_rewritten", fused, rewrite_ms, original_ms + rewritten_ms + fusion_ms),
        )
        gold = set(query["relevant_doc_ids"])
        for config, results, model_ms, retrieval_ms in runs:
            rank = first_relevant_rank(results, gold)
            rows.append({
                "config": config, "query_id": query["query_id"],
                "original_query": original, "rewritten_query": rewritten if model_ms else "",
                "recall_at_5": recall_at_k(results, gold),
                "reciprocal_rank": 1 / rank if rank else 0.0, "first_relevant_rank": rank,
                "rewrite_ms": model_ms, "retrieval_ms": retrieval_ms, "latency_ms": model_ms + retrieval_ms,
                "top5_doc_ids": "|".join(hit.doc_id for hit in results),
            })
        write_csv(args.results_dir / "per_query_results.csv", rows)
        print(f"{query['query_id']} complete", flush=True)

    metrics = []
    for config in CONFIGS:
        group = [row for row in rows if row["config"] == config]
        metrics.append({
            "config": config, "num_queries": len(group), "rewrite_model": model_name if config != "original" else "",
            "recall_at_5": mean(row["recall_at_5"] for row in group),
            "mrr_at_5": mean(row["reciprocal_rank"] for row in group),
            "zero_hit_queries": sum(not row["first_relevant_rank"] for row in group),
            "p95_latency_ms": float(np.percentile([row["latency_ms"] for row in group], 95)),
        })
    write_csv(args.results_dir / "metrics.csv", metrics)


if __name__ == "__main__":
    main()
