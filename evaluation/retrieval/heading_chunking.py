"""Reindex the existing benchmark passages using PDF section headings."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from src.retrieval.retrievers import BM25Retriever, DenseRetriever, HybridRRFRetriever, SearchResult

from .evaluate import DEFAULT_DOCUMENTS, DEFAULT_QUERIES, DEFAULT_RESULTS_DIR, ROOT, evaluate_retriever, load_jsonl, validate_inputs, write_csv


WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
CONNECTORS = {"a", "an", "and", "as", "at", "by", "for", "from", "in", "of", "on", "or", "the", "to", "with"}
MIN_SECTION_WORDS = 25


def page_headings(text: str) -> dict[tuple[str, ...], str]:
    """Collect short, title-cased lines from the unflattened PDF extraction."""
    headings = {}
    for line in text.splitlines():
        line = line.strip()
        words = WORD.findall(line)
        if not 2 <= len(words) <= 12 or len(line) > 95:
            continue
        if not line[0].isupper() or line.isupper() or line.endswith((".", ":", ",", ";")):
            continue
        if any(not word[0].isupper() and word.lower() not in CONNECTORS for word in words):
            continue
        headings[tuple(word.lower() for word in words)] = line
    return headings


def split_passage(document: dict, headings: dict[tuple[str, ...], str], min_section_words: int = MIN_SECTION_WORDS) -> list[dict]:
    text = document["text"]
    matches = list(WORD.finditer(text))
    words = [match.group().lower() for match in matches]
    lengths = sorted({len(key) for key in headings}, reverse=True)
    boundaries = [(0, document.get("section", ""))]
    for index in range(len(words)):
        for length in lengths:
            heading = headings.get(tuple(words[index:index + length]))
            if heading is None:
                continue
            if index == 0:
                boundaries[0] = (0, heading)
            elif index - boundaries[-1][0] >= min_section_words and len(words) - index >= min_section_words:
                boundaries.append((index, heading))
            break

    if len(boundaries) == 1 and not boundaries[0][1]:
        return [document]
    offsets = [(matches[index].start() if index else 0, heading) for index, heading in boundaries]
    offsets.append((len(text), ""))
    children = []
    for number, ((start, heading), (end, _)) in enumerate(zip(offsets, offsets[1:]), 1):
        child = {**document, "text": text[start:end]}
        if heading:
            child["section"] = heading
            child["title"] = heading
        if len(boundaries) > 1:
            child["parent_doc_id"] = document["doc_id"]
            child["doc_id"] = f"{document['doc_id']}__section_{number:03d}"
        children.append(child)
    return children


def build_heading_documents(documents: list[dict], page_cache: Path, min_section_words: int = MIN_SECTION_WORDS) -> list[dict]:
    by_source = {}
    rebuilt = []
    for document in documents:
        source = document.get("source_file", "")
        if not source.lower().endswith(".pdf"):
            rebuilt.append(document)
            continue
        if source not in by_source:
            pages = load_jsonl(page_cache / f"{Path(source).stem}.jsonl")
            by_source[source] = {page["page"]: page_headings(page["text"]) for page in pages}
        headings = {}
        for page in range(document["page_start"], document["page_end"] + 1):
            headings.update(by_source[source].get(page, {}))
        rebuilt.extend(split_passage(document, headings, min_section_words))
    return rebuilt


class ParentRetriever:
    """Retrieve via section chunks and return unique original passages for scoring."""

    def __init__(self, retriever: HybridRRFRetriever, children: list[dict]) -> None:
        self.retriever = retriever
        self.parents = {d["doc_id"]: d.get("parent_doc_id", d["doc_id"]) for d in children}

    def search(self, query: str, top_k: int = 5) -> list[SearchResult]:
        parents = {}
        for hit in self.retriever.search(query, top_k=max(50, top_k)):
            parent = self.parents[hit.doc_id]
            parents.setdefault(parent, SearchResult(parent, hit.score))
            if len(parents) == top_k:
                break
        return list(parents.values())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--page-cache", type=Path, default=ROOT / "data/raw/pdf_text")
    parser.add_argument("--min-section-words", type=int, default=MIN_SECTION_WORDS)
    parser.add_argument("--results-dir", type=Path, default=DEFAULT_RESULTS_DIR / "heading_chunking")
    args = parser.parse_args()
    if args.min_section_words < 1:
        parser.error("--min-section-words must be positive")
    documents = load_jsonl(DEFAULT_DOCUMENTS)
    queries = load_jsonl(DEFAULT_QUERIES)
    validate_inputs(documents, queries)
    children = build_heading_documents(documents, args.page_cache, args.min_section_words)
    args.results_dir.mkdir(parents=True, exist_ok=True)
    (args.results_dir / "documents.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in children), encoding="utf-8",
    )

    metrics, per_query = [], []
    for name, corpus in (("baseline", documents), ("heading_chunks", children)):
        hybrid = HybridRRFRetriever(BM25Retriever(corpus), DenseRetriever(corpus, cache_dir=DEFAULT_DOCUMENTS.parent / "embedding_cache"))
        retriever = ParentRetriever(hybrid, corpus) if name == "heading_chunks" else hybrid
        retriever.search(queries[0]["query"], top_k=5)
        row, scores = evaluate_retriever(name, retriever, queries, top_k=5)
        metrics.append(dict(num_indexed_chunks=len(corpus), **row))
        per_query.extend(scores)
        print(metrics[-1], flush=True)
    write_csv(args.results_dir / "metrics.csv", metrics)
    write_csv(args.results_dir / "per_query_results.csv", per_query)


if __name__ == "__main__":
    main()
