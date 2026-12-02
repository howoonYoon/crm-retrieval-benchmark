# Salesforce CRM Operations Retrieval Benchmark

Comparison of retrieval configurations (BM25 vs Dense vs Hybrid vs Reranker) on public Salesforce Service Cloud, Sales Cloud, Marketing Cloud, and Developer documentation.

# Why I Picked This Assignment

This project was inspired by my previous experience developing and operating Salesforce-based CRM systems. In practice, quickly finding the right information from large Salesforce documentation was important for both feature development and troubleshooting.

Users do not always search with official terminology; they often describe symptoms or business problems in natural language. This project therefore explores how query rewriting, hybrid retrieval, and reranking can improve CRM documentation search.

# Decisions I Made

## 1. Targeting a CRM Admin Agent

Every query is evaluated from the perspective of a CRM administrator/developer assisting users. The original requester can be a sales, service or marketing user; this is preserved in `requester_role`.

Answers cover configuration, permissions, data models, automation, integration and technical execution conditions. Relevant Apex, Flow and SQL implementation paths are included without requiring Apex when the task explicitly excludes it or the product uses another mechanism. Missing API-level evidence is documented rather than filled with unverified code.

Each query labels only passages that directly explain the core solution, implementation step or stated symptom. Admin/developer context remains available as `supplementary_doc_ids` but receives no evaluation credit. See [the reviewed answers](docs/query_answers.md).

## 2. Varying Query Difficulty

Some queries directly include official Salesforce terminology such as Email-to-Case or Governor Limits.

For harder queries, I described business scenarios and symptoms instead of naming the target feature directly. Examples include situations where an automation fails only for certain users or where a process breaks when handling large volumes of records.

This approach allows the evaluation to measure not only keyword matching performance but also the ability to retrieve relevant documentation from natural language descriptions.

## 3. Using PDF and Official HTML Documentation

I initially considered collecting Salesforce documentation directly from the web.

However, Salesforce's online documentation is spread across many web pages and can be harder to collect consistently due to dynamic navigation, page structure changes, and rendering differences. I initially built the corpus from PDF documentation to make collection reproducible, then expanded it with official Salesforce HTML articles to cover additional implementation and troubleshooting details. The current benchmark searches the combined PDF and HTML corpus. The processed JSONL corpus and cleaned HTML snapshots are checked in so evaluation and HTML chunking can be reproduced without fetching the live pages again.


## Corpus

The current corpus contains **594 retrieval documents**: 354 chunks from 12 Salesforce PDFs and 240 HTML chunks from 24 official article URLs. The original PDF passages are preserved. The HTML manifest contains 25 URLs; the OTT API root was excluded because its referenced schema returned 404.

`src/build_html_corpus.py` downloads static HTML, resolves the public Salesforce Atlas article API, and renders Salesforce Help when necessary. It removes navigation/UI noise, extracts heading-based sections, preserves code and table context, and splits long sections into at most 220 alphanumeric tokens per chunk. New chunks include title, URL, section, document type, parent/section/chunk IDs, fetch time, hashes and source version where available. BM25 and dense use the same combined document list and section context.

Raw HTML caches stay local. Checked-in `html_pages.jsonl` and `html_documents.jsonl` reproduce HTML chunking offline. `src/build_corpus.py` merges the PDF and HTML snapshots. See [the pipeline](docs/html_ingestion.md), [source URLs](data/raw/html_sources.json) and [acquisition report](data/processed/html_ingestion_report.json). Source/API versions can differ across PDFs and current HTML.

# Retrieval Configurations

The benchmark evaluates four configurations on the same documents and queries:

- `bm25`: lexical BM25 retrieval.
- `dense`: dense retrieval with a SentenceTransformers embedding model.
- `hybrid_rrf`: reciprocal-rank-fusion blend of BM25 and dense retrieval.
- `hybrid_rerank`: hybrid RRF candidate generation followed by a CrossEncoder
  reranker over the top 20 candidates.

## Reusable document search

`search_documents` exposes BM25, dense, and hybrid RRF retrieval through one
MCP-ready JSON response. The default strategy is `hybrid_rrf`; model and index
objects are cached after their first use.

```python
from src.search_documents import search_documents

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

## Project layout

```text
frontend/app.py    Streamlit chat interface
backend/api.py     FastAPI chat endpoint and session handling
src/agent/         Shared agent and CLI
src/mcp_server.py   MCP server for document search and Salesforce tools
data/              Document corpus and benchmark queries
tests/             Agent, API, and retrieval tests
evaluation/        Retrieval benchmark and agent evaluation inputs
```

Run the commands below from the repository root.

## Run the full stack with Docker Compose

Start Docker Desktop and set `OPENAI_API_KEY` and `OPENAI_MODEL` in `.env`.
Compose passes `.env` to the backend at runtime. To use a configured Salesforce
organization, set `CRM_DATA_SOURCE=salesforce` in `.env` along with its credentials.

```cmd
docker compose up -d --build
docker compose ps
```

- Streamlit runs at `http://127.0.0.1:18501`.
- FastAPI docs run at `http://127.0.0.1:18000/docs`.
- Redis is available on `127.0.0.1:16379` for local development. The containers use the Compose service names to connect.

Set `FRONTEND_PORT`, `BACKEND_PORT`, or `REDIS_PORT` in `.env` to override the host ports.
Use `docker compose logs -f backend frontend` to see service logs. Use `docker compose stop`
to stop the stack and retain Redis data.

## Run the troubleshooting agent locally

Set `OPENAI_API_KEY` and `OPENAI_MODEL` in `.env`. From the repository root in PowerShell, run:

```powershell
$env:PYTHONPATH = "src"
$env:CRM_DATA_SOURCE = "mock"
python -m agent.runner
```

Ask about Case `500000000000001AAA`, then ask a follow-up about the same Case without repeating its ID. The CLI keeps one in-memory conversation per run. Type `/exit` to end the session.

## Run the chat API locally

Use the same `.env` settings as the CLI. From the repository root in Windows Command Prompt:

```cmd
set "PYTHONPATH=src"
set "CRM_DATA_SOURCE=mock"
python -m uvicorn backend.api:app
```

Open `http://127.0.0.1:8000/docs` and try `POST /chat` with a JSON body such as
`{"question":"Check the error logs for Case 500000000000001AAA."}`. The response contains
`answer` and `session_id`. Send that `session_id` with your next question to continue
the conversation. Omit it to start a new conversation. Use `salesforce` in place of
`mock` to use the configured Salesforce organization.

### Run with Redis

Start Redis 8 with Docker Compose, then start the API using the same `.env` settings.

```cmd
python -m pip install -r requirements.txt
docker compose up -d redis
set "PYTHONPATH=src"
set "CRM_DATA_SOURCE=mock"
set "REDIS_URL=redis://127.0.0.1:16379/0"
python -m uvicorn backend.api:app
```

The MCP server caches document search results for 15 minutes by corpus, model,
query, search strategy, and result count. Repeating a search logs `Redis document
cache hit`. Salesforce record and log lookups bypass this cache.

FastAPI stores LangGraph checkpoints in Redis. Restart FastAPI and send a follow-up
using the same `session_id` to verify that the conversation resumes. The Compose
volume also keeps Redis data across container restarts. Without `REDIS_URL`, FastAPI
uses process memory and document searches run without a Redis cache.

## Run the Streamlit chat UI

With the chat API running, open a second terminal in the repository root and run:

```cmd
python -m streamlit run frontend/app.py --server.address 127.0.0.1
```

Open `http://127.0.0.1:8501`. The UI sends follow-ups with the current chat's
session ID. Select **New chat** to start a new chat. If the API runs on another local
port, set `CHAT_API_URL` to its base URL before starting Streamlit.

## Trace agent runs with LangSmith

Add these values to the project `.env` file to enable tracing:

```dotenv
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=your_langsmith_api_key
LANGSMITH_PROJECT=salesforce-admin-assistant
```

Restart the FastAPI server for Streamlit or restart the CLI. Send a question, then
open **Tracing Projects** in LangSmith and select the configured project. Each
trace shows graph steps, model calls, and the MCP step with tool and outcome tags.
Tracing is off by default. The tracer hides question text, answers, tool payloads
and metadata, and replaces exception details with a generic failure message.
For a regional LangSmith workspace, set `LANGSMITH_ENDPOINT` to its API endpoint.

## Local MCP stdio smoke test

The repository includes a minimal local MCP server entry point and a real SDK
client smoke test. Install the dependencies, then run:

```powershell
python scripts/mcp_smoke_test.py
```

The client starts `src/mcp_server.py` as a subprocess, connects over stdin and
stdout, negotiates the MCP protocol, verifies the server identity, and exits.
A successful run prints one JSON object similar to:

```json
{"status": "ok", "server_name": "salesforce-crm-troubleshooting", "server_version": "0.1.0", "protocol_version": "..."}
```

The server exposes four read-only tools:

- `search_documents`: searches the checked-in Salesforce document corpus.
- `get_case_record`: returns a Case record from mock data or a configured live Salesforce org.
- `get_case_metadata`: returns mock or live Salesforce describe metadata for Case.
- `get_error_logs`: returns Case-related or recent errors. Live validation failures include their rule and formula when available.
- `get_apex_log_body`: retrieves a full debug log by ID in live Salesforce mode when the error excerpts are insufficient.

CRM tools use mock data by default. To enable live Case records, metadata, and
recent Apex debug-log inspection,
set `CRM_DATA_SOURCE=salesforce` together with `SALESFORCE_DOMAIN`,
`SALESFORCE_CLIENT_ID`, and `SALESFORCE_CLIENT_SECRET`. Mock responses return `"data_source":
"mock"` and `"is_mock": true`; their deterministic fixture uses Case ID
`500000000000001AAA`.

The smoke test uses the real SDK stdio client to verify initialization,
`tools/list`, generated input schemas, and `tools/call` in mock mode. It
also verifies the strategy allowlist and Case ID format, the `top_k` range of
1 through 10, invalid arguments, Mock markers, and a 20-second per-call client
timeout. The MCP server reserves stdout for protocol messages and writes its
startup log to stderr.

# Metrics

- Core document recall@5: retrieved core-labelled passages / all core-labelled passages per query.
- Core MRR@5: reciprocal rank of the first core-labelled passage in the returned top 5.
- p95 latency: query-time latency; in the label-only rescore below it is reused from the archived retrieval run.

The current [query set](docs/query_set.md) has 20 questions and 58 core labels across 594 searchable PDF and HTML chunks. Ten questions were revised on 2026-12-01, and the affected labels were reviewed against the corpus. See the [answer guide](docs/query_answers.md) and [label review](results/core_label_review.json).

Core steps and direct alternatives can produce multiple labels. In the revised set, q19 and q20 each have six, giving a mean theoretical recall@5 ceiling of 0.983333. Label selection is independent of retrieval rank.

# Results and Evaluation

## Revised Questions — 2026-12-01

See the [aggregate metrics](evaluation/retrieval/results/metrics.csv), [per-query results](evaluation/retrieval/results/per_query_results.csv), and [metrics plot](evaluation/retrieval/results/metrics_plot.png). The revised questions and labels change the evaluation input, so differences from the archived run cannot establish a retrieval improvement.

## Archived Core-only Labels — 2026-10-23

Rescored archived top-5 retrieval results. Corpus and query strings are identical; original measured latency is reused, not measured again.

The saved rankings were identical in all 80 config-query rows under the original wording. [Archived review and comparison](results/core_evaluation_summary.md).

![Retrieval metrics plot](results/metrics_plot.png)

| config | core recall@5 | core MRR@5 | p95 ms |
| --- | ---: | ---: | ---: |
| bm25 | 0.377 | 0.418 | 3.9 |
| dense | 0.507 | 0.546 | 16.0 |
| hybrid_rrf | 0.522 | 0.539 | 17.1 |
| hybrid_rerank | 0.518 | 0.471 | 164.3 |

With MRR prioritized, `dense` is the preferred configuration under this policy. This is a descriptive result on 20 questions, not a statistical significance claim or generated-answer evaluation.

## Category Analysis

Mean core document recall@5:

| category | bm25 | dense | hybrid_rrf | hybrid_rerank |
| --- | ---: | ---: | ---: | ---: |
| `natural_language_task_description` | 0.612 | 0.619 | 0.655 | 0.643 |
| `exact_product_feature_lookup` | 0.408 | 0.633 | 0.558 | 0.592 |
| `paraphrased_feature_discovery` | 0.125 | 0.458 | 0.458 | 0.458 |
| `symptom_based_troubleshooting` | 0.103 | 0.056 | 0.225 | 0.159 |

## Hard Queries

| config | hard core recall@5 | hard core MRR@5 | complete misses |
| --- | ---: | ---: | --- |
| bm25 | 0.102 | 0.290 | q16, q17 |
| dense | 0.200 | 0.500 | q12, q19 |
| hybrid_rrf | 0.262 | 0.307 | q12 |
| hybrid_rerank | 0.162 | 0.317 | q12, q17 |

Some questions need multiple core passages and retain scope limitations. In particular, related-record update concepts do not constitute a complete tested Case-to-Account implementation. Technical supporting pages remain available for an admin agent, but retrieving them alone is not counted as a core answer.



# Reproduce

Install dependencies:

```bash
pip install -r requirements.txt
```

Run the revised benchmark from the checked-in processed corpus:

```bash
make run
```

If `make` is not available on Windows, use the equivalent PowerShell command:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/run.ps1
```

Both commands write `metrics.csv`, `per_query_results.csv`, and `metrics_plot.png`
under `evaluation/retrieval/results/`. See the [evaluation layout](evaluation/README.md)
for the agent evaluation inputs and result files.

To rebuild the processed corpus from the raw source list before evaluation, the
local PDF references in `data/raw/source_urls.txt` must also be available on the
machine, or replaced with equivalent public PDF URLs. Then run:

```bash
make build-corpus
make inspect
make run
```
