# Retrieval evaluation

[Evaluation overview](../README.md) · [Query set](../../docs/query_set.md) · [Relevance labels](../../docs/query_answers.md)

Hybrid RRF combines keyword and semantic rankings. It achieved the best Recall@5 and MRR@5 of the four configurations in the main benchmark. The latency figures cover retrieval only.

| Configuration | Core Recall@5 | Core MRR@5 | P95 |
| --- | ---: | ---: | ---: |
| BM25 | 0.487 | 0.539 | 12.3 ms |
| Dense | 0.594 | 0.604 | 138.9 ms |
| Hybrid RRF | **0.657** | **0.679** | 31.8 ms |
| Hybrid with reranking | 0.565 | 0.600 | 258.8 ms |

**Corpus version.** The table uses 594 chunks. The checked-in corpus now has 600. A fresh run uses the current snapshot unless you supply a different corpus.

See the [aggregate metrics](results/metrics.csv), [per-query results](results/per_query_results.csv), and [metrics plot](results/metrics_plot.png). The revised questions and labels change the evaluation input, so differences from the archived run cannot establish a retrieval improvement.

![Recall, reciprocal rank, and P95 latency for the four retrieval configurations](results/metrics_plot.png)

## Additional experiments

| Experiment | Observation |
| --- | --- |
| [Candidate pool](results/candidate_pool_tuning/metrics.csv) | Increasing the pool from 10 to 100 raised P95 from 138 to 673 ms. The 10-candidate run had the best recall in this sweep. |
| [Heading-based chunking](results/heading_chunking/metrics.csv) | Splitting by section increased the index from 594 to 1,865 chunks and lowered Recall@5 to 0.588. |
| [Query rewriting](results/query_rewriting/metrics.csv) | Combining original and rewritten searches reached 0.679 Recall@5 and 0.685 MRR@5 at 2.31 s P95. |
| [Query decomposition](results/query_decomposition/metrics.csv) | Decomposition reached 0.644 Recall@5 at 2.30 s P95. |

The [main benchmark](results/metrics.csv) measured Hybrid RRF at 31.8 ms P95. The separate [query decomposition experiment](results/query_decomposition/metrics.csv) timed the original query again in its own run at 115.1 ms P95. Within that experiment, decomposition took 2,298.8 ms P95 including planning, and Recall@5 went from 0.657 to 0.644.

The extra model calls made rewriting and decomposition expensive for interactive use. The default search uses Hybrid RRF without either step.

## Metrics

- Core document recall@5: retrieved core-labelled passages / all core-labelled passages per query.
- Core MRR@5: reciprocal rank of the first core-labelled passage in the returned top 5.
- p95 latency: query-time latency; in the [archived label-only rescore](../archive/earlier_experiments.md) it is reused from the archived retrieval run.

The [retrieval query set](../../docs/query_set.md) has 20 questions and 58 core labels. The recorded retrieval scores use the 594-chunk corpus from before the Case validation rule article was added. Ten questions were revised on 2026-12-01, and the affected labels were reviewed against that corpus. See the [answer guide](../../docs/query_answers.md) and [label review](../../results/core_label_review.json).

Core steps and direct alternatives can produce multiple labels. In the revised set, q19 and q20 each have six, giving a mean theoretical recall@5 ceiling of 0.983333. Label selection is independent of retrieval rank.

## Corpus

The current corpus contains **600 retrieval documents**, including 354 chunks from 12 Salesforce PDFs and 246 HTML chunks from 25 Salesforce article URLs. The HTML manifest lists 26 URLs. The OTT API root was excluded because its referenced schema returned 404. The Case validation rule article supports Q02 in the agent evaluation.

`src/corpus/build_html_corpus.py` downloads static HTML, resolves the public Salesforce Atlas article API, and renders Salesforce Help when necessary. It removes navigation/UI noise, extracts heading-based sections, preserves code and table context, and splits long sections into at most 220 alphanumeric tokens per chunk. New chunks include title, URL, section, document type, parent/section/chunk IDs, fetch time, hashes and source version where available. BM25 and dense use the same combined document list and section context.

Raw HTML caches stay local. Checked-in `html_pages.jsonl` and `html_documents.jsonl` reproduce HTML chunking offline. `src/corpus/build_corpus.py` merges the PDF and HTML snapshots. See [the pipeline](../../docs/html_ingestion.md), [source URLs](../../data/raw/html_sources.json) and [acquisition report](../../data/processed/html_ingestion_report.json). Source/API versions can differ across PDFs and current HTML.

## Retrieval Configurations

The benchmark evaluates four configurations on the same documents and queries:

- `bm25`: lexical BM25 retrieval.
- `dense`: dense retrieval with a SentenceTransformers embedding model.
- `hybrid_rrf`: reciprocal-rank-fusion blend of BM25 and dense retrieval.
- `hybrid_rerank`: hybrid RRF candidate generation followed by a CrossEncoder
  reranker over the top 20 candidates.

## Run the benchmark

Install the [project dependencies](../../requirements.txt) and run from the repository root. Use a new output directory to preserve the recorded metrics.

```sh
python -m pip install -r requirements.txt
python -m evaluation.retrieval.run_evaluation --results-dir evaluation/retrieval/results/local
```

The runner writes `metrics.csv`, `per_query_results.csv` and `metrics_plot.png`. Running without `--results-dir` writes to the default results directory. [Alternative entry points and corpus rebuild instructions](../../INSTRUCTIONS.md)

### Run the additional experiments

Run the reranker candidate-count experiment with
`python -m evaluation.retrieval.tune_candidate_pool`. It compares 10, 20, 50,
and 100 candidates on the same 20 questions. BM25 and Dense each contribute
their top 100 to RRF for every setting, so the reranker receives different
prefixes of the same fused ranking. Each setting is warmed up before three
measured rounds. P95 includes candidate retrieval and reranking and excludes
model loading and warm-up. The results are saved under
`evaluation/retrieval/results/candidate_pool_tuning/`.

Run `python -m evaluation.retrieval.heading_chunking` to compare the original
index with a PDF section index. This experiment reads the unflattened page
text caches in `data/raw/pdf_text/`, produced by `make build-corpus`. It splits
existing PDF passages at detected headings and puts the heading in each new
chunk's search text. The HTML passages retain their existing sections. For
scoring, each result resolves to its original passage and repeated parent IDs
count once. This keeps the reviewed relevance labels comparable across the two
runs. The variant corpus and measurements are written to
`evaluation/retrieval/results/heading_chunking/`.
The default minimum section length is 25 words. The stricter run uses
`--min-section-words 100 --results-dir evaluation/retrieval/results/heading_chunking/strict`.

Run `python -m evaluation.retrieval.query_rewriting` to compare original
questions, model rewrites, and the fusion of both searches on the same index.
The rewrite model receives the question text only. Fusion combines the top 20
from each Hybrid RRF search and returns five unique passages. The experiment
shares one measured rewrite per question across the two rewrite configurations.
Reported latency includes that model call and the retrieval work, with the two
searches counted serially for fusion. Results and the actual rewrites are saved
under `evaluation/retrieval/results/query_rewriting/`.

Run `python -m evaluation.retrieval.query_decomposition` to compare the original
question, up to three independently searched subqueries, and a fusion that also
includes the original question. A single-query plan reuses the original query.
Each search uses the same Hybrid RRF index. Fusion uses up to 20 results per
search and returns five unique passages. P95 includes planning and all serial
searches. Results and the actual plans are saved under
`evaluation/retrieval/results/query_decomposition/`.

## Reusable document search

`search_documents` exposes BM25, dense, and hybrid RRF retrieval through one
MCP-ready JSON response. The default strategy is `hybrid_rrf`. The model and index
objects are cached after their first use.

```python
from src.retrieval.search import search_documents

response = search_documents(
    "Why is a Case stuck in New status?",
    top_k=5,
    strategy="hybrid_rrf",
)
```

The response contains a schema version, status, selected strategy, and an
`evidence` list. Each evidence item includes its document ID, rank, score,
title, excerpt, section, source URL, and source type so an MCP server can return
the object without additional conversion.
