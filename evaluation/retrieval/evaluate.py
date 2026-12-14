from __future__ import annotations

import csv
import hashlib
import json
import time
from pathlib import Path
from statistics import mean

import numpy as np

from src.retrieval.retrievers import (
    BM25Retriever,
    DenseRetriever,
    HybridRerankRetriever,
    HybridRRFRetriever,
    SearchResult,
)


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DOCUMENTS = ROOT / "data" / "processed" / "documents.jsonl"
DEFAULT_QUERIES = ROOT / "data" / "processed" / "queries.jsonl"
DEFAULT_RESULTS_DIR = Path(__file__).resolve().parent / "results"


def load_jsonl(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8") as file:
        return [json.loads(line) for line in file if line.strip()]


def recall_at_k(results: list[SearchResult], relevant_doc_ids: set[str]) -> float:
    if not relevant_doc_ids:
        return 0.0
    retrieved = {result.doc_id for result in results}
    return len(retrieved & relevant_doc_ids) / len(relevant_doc_ids)


def first_relevant_rank(results: list[SearchResult], relevant_doc_ids: set[str]) -> int | None:
    for rank, result in enumerate(results, start=1):
        if result.doc_id in relevant_doc_ids:
            return rank
    return None


def build_retrievers(
    documents: list[dict],
    dense_model: str,
    reranker_model: str,
    rerank_candidate_k: int,
) -> dict[str, BM25Retriever | DenseRetriever | HybridRRFRetriever | HybridRerankRetriever]:
    bm25 = BM25Retriever(documents)
    dense = DenseRetriever(documents, model_name=dense_model)
    hybrid = HybridRRFRetriever(bm25=bm25, dense=dense)
    hybrid_rerank = HybridRerankRetriever(
        documents=documents,
        candidate_retriever=hybrid,
        model_name=reranker_model,
        candidate_k=rerank_candidate_k,
    )
    return {
        "bm25": bm25,
        "dense": dense,
        "hybrid_rrf": hybrid,
        "hybrid_rerank": hybrid_rerank,
    }


def validate_inputs(documents: list[dict], queries: list[dict]) -> None:
    if not documents:
        raise ValueError("No documents found. Provide a processed PDF/HTML JSONL corpus or build one with make build-corpus.")
    if not queries:
        raise ValueError("No queries found. Provide a JSONL file containing labelled queries.")

    doc_ids = {document["doc_id"] for document in documents}
    documents_by_id = {document["doc_id"]: document for document in documents}
    if len(doc_ids) != len(documents):
        raise ValueError("Duplicate document IDs")
    if len({q["query_id"] for q in queries}) != len(queries):
        raise ValueError("Duplicate query IDs")
    missing: list[tuple[str, str]] = []
    for query in queries:
        labels = query.get("relevant_doc_ids", [])
        if not labels or len(labels) != len(set(labels)):
            raise ValueError(f"Empty or duplicate labels: {query['query_id']}")
        locked = query.get("core_label_text_sha256")
        if locked is not None:
            if set(locked) != set(labels):
                raise ValueError(f"Core content hashes do not cover labels: {query['query_id']}")
            for doc_id, expected in locked.items():
                if doc_id in documents_by_id and hashlib.sha256(documents_by_id[doc_id]['text'].encode()).hexdigest() != expected:
                    raise ValueError(f"Core source changed; review relevance again: {query['query_id']}:{doc_id}")
        supplementary = query.get("supplementary_doc_ids", [])
        excluded = query.get("excluded_doc_ids", [])
        if any(len(values) != len(set(values)) or not set(values) <= doc_ids for values in [supplementary, excluded]):
            raise ValueError(f"Invalid non-gold references: {query['query_id']}")
        if set(labels) & (set(supplementary) | set(excluded)) or set(supplementary) & set(excluded):
            raise ValueError(f"Gold and non-gold references overlap: {query['query_id']}")
        for doc_id in query.get("relevant_doc_ids", []):
            if doc_id not in doc_ids:
                missing.append((query.get("query_id", "<missing query_id>"), doc_id))

    if missing:
        examples = ", ".join(f"{query_id}:{doc_id}" for query_id, doc_id in missing[:10])
        raise ValueError(f"Query labels reference missing documents: {examples}")


def evaluate_retriever(
    config_name: str,
    retriever: BM25Retriever | DenseRetriever | HybridRRFRetriever | HybridRerankRetriever,
    queries: list[dict],
    top_k: int,
) -> tuple[dict[str, float | int | str], list[dict[str, str | int | float | bool | None]]]:
    per_query_rows: list[dict[str, str | int | float | bool | None]] = []
    recalls: list[float] = []
    reciprocal_ranks: list[float] = []
    latencies_ms: list[float] = []

    for query in queries:
        relevant_doc_ids = set(query.get("relevant_doc_ids", []))

        start = time.perf_counter()
        results = retriever.search(query["query"], top_k=top_k)
        latency_ms = (time.perf_counter() - start) * 1000

        query_recall = recall_at_k(results, relevant_doc_ids)
        rank = first_relevant_rank(results, relevant_doc_ids)
        query_rr = 1.0 / rank if rank is not None else 0.0

        recalls.append(query_recall)
        reciprocal_ranks.append(query_rr)
        latencies_ms.append(latency_ms)

        per_query_rows.append(
            {
                "config": config_name,
                "query_id": query["query_id"],
                "query": query["query"],
                "hard": query.get("difficulty", "").lower() == "hard",
                "category": query.get("category", ""),
                "recall_at_5": query_recall,
                "reciprocal_rank": query_rr,
                "first_relevant_rank": rank,
                "latency_ms": latency_ms,
                "top5_doc_ids": "|".join(result.doc_id for result in results),
            }
        )

    metrics = {
        "config": config_name,
        "num_queries": len(queries),
        "recall_at_5": mean(recalls),
        "mrr": mean(reciprocal_ranks),
        "p95_latency_ms": float(np.percentile(latencies_ms, 95)),
    }
    return metrics, per_query_rows


def write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def run_evaluation(
    documents_path: Path = DEFAULT_DOCUMENTS,
    queries_path: Path = DEFAULT_QUERIES,
    results_dir: Path = DEFAULT_RESULTS_DIR,
    dense_model: str = "sentence-transformers/all-MiniLM-L6-v2",
    reranker_model: str = "cross-encoder/ms-marco-TinyBERT-L-2-v2",
    rerank_candidate_k: int = 20,
    top_k: int = 5,
) -> tuple[list[dict], list[dict]]:
    documents = load_jsonl(documents_path)
    queries = load_jsonl(queries_path)
    validate_inputs(documents, queries)

    retrievers = build_retrievers(
        documents,
        dense_model=dense_model,
        reranker_model=reranker_model,
        rerank_candidate_k=rerank_candidate_k,
    )
    metrics_rows: list[dict] = []
    per_query_rows: list[dict] = []

    for config_name, retriever in retrievers.items():
        metrics, rows = evaluate_retriever(config_name, retriever, queries, top_k=top_k)
        metrics_rows.append(metrics)
        per_query_rows.extend(rows)

    write_csv(results_dir / "metrics.csv", metrics_rows)
    write_csv(results_dir / "per_query_results.csv", per_query_rows)
    return metrics_rows, per_query_rows
