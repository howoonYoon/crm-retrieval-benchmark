from __future__ import annotations

import json
import logging
import os
from hashlib import sha256
from pathlib import Path
from typing import Any

from redis import Redis
from redis.exceptions import RedisError

try:
    from .retrievers import BM25Retriever, DenseRetriever, HybridRRFRetriever
except ImportError:  # Support the repository's existing src-on-sys.path scripts.
    from retrievers import BM25Retriever, DenseRetriever, HybridRRFRetriever


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DOCUMENTS = ROOT / "data" / "processed" / "documents.jsonl"
DEFAULT_DENSE_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
DEFAULT_EMBEDDING_CACHE = ROOT / "data" / "processed" / "embedding_cache"
ALLOWED_STRATEGIES = {"bm25", "dense", "hybrid_rrf"}
SEARCH_CACHE_TTL_SECONDS = 900
LOGGER = logging.getLogger(__name__)


class DocumentSearchService:
    """Reusable document search service with MCP-safe JSON responses."""

    def __init__(
        self,
        documents_path: Path = DEFAULT_DOCUMENTS,
        dense_model: str = DEFAULT_DENSE_MODEL,
        embedding_cache_dir: Path | None = DEFAULT_EMBEDDING_CACHE,
        result_cache: Redis | None = None,
    ) -> None:
        self.documents_path = Path(documents_path)
        self.dense_model = dense_model
        self.embedding_cache_dir = (
            Path(embedding_cache_dir) if embedding_cache_dir is not None else None
        )
        self.documents = self._load_documents(self.documents_path)
        self.documents_by_id = {
            document["doc_id"]: document for document in self.documents
        }
        self._retrievers: dict[str, Any] = {}
        self.result_cache = result_cache
        if result_cache is not None:
            corpus = json.dumps(self.documents, sort_keys=True, ensure_ascii=False)
            self.corpus_digest = sha256(corpus.encode()).hexdigest()

    @staticmethod
    def _load_documents(path: Path) -> list[dict[str, Any]]:
        if not path.exists():
            raise FileNotFoundError(f"Document corpus not found: {path}")
        with path.open("r", encoding="utf-8") as file:
            documents = [json.loads(line) for line in file if line.strip()]
        if not documents:
            raise ValueError(f"Document corpus is empty: {path}")
        return documents

    def _get_retriever(self, strategy: str):
        if strategy in self._retrievers:
            return self._retrievers[strategy]

        if strategy == "bm25":
            retriever = BM25Retriever(self.documents)
        elif strategy == "dense":
            retriever = DenseRetriever(
                self.documents,
                model_name=self.dense_model,
                cache_dir=self.embedding_cache_dir,
            )
        else:
            bm25 = self._get_retriever("bm25")
            dense = self._get_retriever("dense")
            retriever = HybridRRFRetriever(bm25=bm25, dense=dense)

        self._retrievers[strategy] = retriever
        return retriever

    def search_documents(
        self,
        query: str,
        top_k: int = 5,
        strategy: str = "hybrid_rrf",
    ) -> dict[str, Any]:
        query = query.strip()
        if not query:
            raise ValueError("query must not be empty")
        if not 1 <= top_k <= 10:
            raise ValueError("top_k must be between 1 and 10")
        if strategy not in ALLOWED_STRATEGIES:
            allowed = ", ".join(sorted(ALLOWED_STRATEGIES))
            raise ValueError(f"Unsupported strategy '{strategy}'. Choose one of: {allowed}")

        cache_key = None
        if self.result_cache is not None:
            identity = json.dumps([self.corpus_digest, self.dense_model, strategy, top_k, query])
            cache_key = f"crm:search:v1:{sha256(identity.encode()).hexdigest()}"
            try:
                cached = self.result_cache.get(cache_key)
                if cached is not None:
                    response = json.loads(cached)
                    if isinstance(response, dict) and response.get("status") == "ok":
                        LOGGER.info("Redis document cache hit cache=hit strategy=%s", strategy)
                        return response
            except (RedisError, ValueError):
                LOGGER.warning("Redis document cache read failed")
            else:
                LOGGER.info("Redis document cache miss cache=miss strategy=%s", strategy)

        retriever = self._get_retriever(strategy)
        ranked_results = retriever.search(query, top_k=top_k)
        evidence: list[dict[str, Any]] = []

        for rank, result in enumerate(ranked_results, start=1):
            document = self.documents_by_id[result.doc_id]
            text = str(document.get("text", "")).strip()
            evidence.append(
                {
                    "evidence_id": f"docs:{result.doc_id}",
                    "source_type": "salesforce_docs",
                    "source_ref": str(document.get("url") or result.doc_id),
                    "doc_id": result.doc_id,
                    "rank": rank,
                    "score": float(result.score),
                    "title": str(document.get("title", "")),
                    "url": str(document.get("url", "")),
                    "section": str(document.get("section", "")),
                    "excerpt": text[:1200],
                    "document_type": str(document.get("document_type", "")),
                    "product_area": str(document.get("product_area", "")),
                    "page_start": document.get("page_start"),
                    "page_end": document.get("page_end"),
                }
            )

        response = {
            "schema_version": "1.0",
            "status": "ok",
            "query": query,
            "strategy": strategy,
            "top_k": top_k,
            "evidence": evidence,
            "error_code": None,
            "retryable": False,
        }
        if cache_key is not None:
            try:
                self.result_cache.set(cache_key, json.dumps(response), ex=SEARCH_CACHE_TTL_SECONDS)
            except RedisError:
                LOGGER.warning("Redis document cache write failed")
        return response


_default_service: DocumentSearchService | None = None


def search_documents(
    query: str,
    top_k: int = 5,
    strategy: str = "hybrid_rrf",
) -> dict[str, Any]:
    """Search Salesforce documents and return an MCP-serializable response."""

    global _default_service
    if _default_service is None:
        redis_url = os.getenv("REDIS_URL")
        cache = Redis.from_url(redis_url, socket_connect_timeout=1, socket_timeout=1) if redis_url else None
        _default_service = DocumentSearchService(result_cache=cache)
    return _default_service.search_documents(query, top_k=top_k, strategy=strategy)
