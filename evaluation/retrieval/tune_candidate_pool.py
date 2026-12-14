"""Compare reranker candidate counts with a fixed upstream RRF pool."""

from __future__ import annotations

import argparse
from pathlib import Path
from statistics import mean

import numpy as np

from src.retrieval.retrievers import BM25Retriever, DenseRetriever, HybridRerankRetriever, HybridRRFRetriever

from .evaluate import DEFAULT_DOCUMENTS, DEFAULT_QUERIES, DEFAULT_RESULTS_DIR, evaluate_retriever, load_jsonl, validate_inputs, write_csv


CANDIDATE_COUNTS = (10, 20, 50, 100)
RRF_DEPTH = max(CANDIDATE_COUNTS)


class FixedDepthRRF(HybridRRFRetriever):
    """Use the same fused ranking for each candidate count."""

    def search(self, query: str, top_k: int = 5):
        return super().search(query, top_k=RRF_DEPTH)[:top_k]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--results-dir", type=Path, default=DEFAULT_RESULTS_DIR / "candidate_pool_tuning")
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("--rounds must be positive")

    documents = load_jsonl(DEFAULT_DOCUMENTS)
    queries = load_jsonl(DEFAULT_QUERIES)
    validate_inputs(documents, queries)
    dense = DenseRetriever(documents, cache_dir=DEFAULT_DOCUMENTS.parent / "embedding_cache")
    hybrid = FixedDepthRRF(BM25Retriever(documents), dense)
    reranker = HybridRerankRetriever(documents, candidate_retriever=hybrid)

    for count in CANDIDATE_COUNTS:
        reranker.candidate_k = count
        reranker.search(queries[0]["query"], top_k=5)

    per_query = []
    for round_index in range(args.rounds):
        offset = round_index % len(CANDIDATE_COUNTS)
        ordered_counts = CANDIDATE_COUNTS[offset:] + CANDIDATE_COUNTS[:offset]
        for count in ordered_counts:
            reranker.candidate_k = count
            _, rows = evaluate_retriever("hybrid_rerank", reranker, queries, top_k=5)
            per_query.extend(dict(candidate_k=count, round=round_index + 1, **row) for row in rows)
            write_csv(args.results_dir / "per_query_results.csv", per_query)
            print(f"Round {round_index + 1}/{args.rounds}, candidates={count}: {len(rows)} queries complete.", flush=True)

    metrics = []
    for count in CANDIDATE_COUNTS:
        rows = [row for row in per_query if row["candidate_k"] == count]
        metric = {
            "candidate_k": count,
            "rrf_depth_per_retriever": RRF_DEPTH,
            "num_queries": len(queries),
            "rounds": args.rounds,
            "recall_at_5": mean(row["recall_at_5"] for row in rows),
            "mrr_at_5": mean(row["reciprocal_rank"] for row in rows),
            "p95_latency_ms": float(np.percentile([row["latency_ms"] for row in rows], 95)),
        }
        metrics.append(metric)
        print(f"{count}: {metric['recall_at_5']:.3f} recall@5, {metric['mrr_at_5']:.3f} MRR@5, "
              f"{metric['p95_latency_ms']:.1f} ms p95")
    write_csv(args.results_dir / "metrics.csv", metrics)


if __name__ == "__main__":
    main()
