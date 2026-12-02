from __future__ import annotations

import argparse
from pathlib import Path


from .evaluate import DEFAULT_DOCUMENTS, DEFAULT_QUERIES, DEFAULT_RESULTS_DIR, run_evaluation
from .plot_results import plot_metrics


def main() -> None:
    parser = argparse.ArgumentParser(description="Run all retrieval benchmark configs.")
    parser.add_argument(
        "--documents",
        type=Path,
        default=DEFAULT_DOCUMENTS,
    )
    parser.add_argument(
        "--queries",
        type=Path,
        default=DEFAULT_QUERIES,
    )
    parser.add_argument("--results-dir", type=Path, default=DEFAULT_RESULTS_DIR)
    parser.add_argument(
        "--dense-model",
        default="sentence-transformers/all-MiniLM-L6-v2",
    )
    parser.add_argument(
        "--reranker-model",
        default="cross-encoder/ms-marco-TinyBERT-L-2-v2",
    )
    parser.add_argument("--rerank-candidate-k", type=int, default=20)
    args = parser.parse_args()

    metrics_rows, _ = run_evaluation(
        documents_path=args.documents,
        queries_path=args.queries,
        results_dir=args.results_dir,
        dense_model=args.dense_model,
        reranker_model=args.reranker_model,
        rerank_candidate_k=args.rerank_candidate_k,
    )
    plot_metrics(args.results_dir / "metrics.csv", args.results_dir / "metrics_plot.png")

    for row in metrics_rows:
        print(
            f"{row['config']}: "
            f"recall@5={row['recall_at_5']:.3f}, "
            f"mrr={row['mrr']:.3f}, "
            f"p95={row['p95_latency_ms']:.1f}ms"
        )


if __name__ == "__main__":
    main()
