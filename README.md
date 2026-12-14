# Salesforce Admin Assistant

A read-only assistant for Salesforce administrators investigating Case failures, routing decisions and field restrictions. It checks Salesforce records, configuration and Apex debug logs, then cites the evidence behind its answer.

## How it works

[![Streamlit and FastAPI connect to a LangGraph agent, Redis, Salesforce and document search](docs/service_architecture.svg)](docs/service_architecture.md)

- **The LLM plans the investigation.** It interprets the question in context and selects the records, logs, rules or documentation to inspect.
- **Python checks execution.** LangGraph compares each planned read with this turn’s tool calls and requests any missing lookup through MCP.
- **The model explains the evidence.** It can open a full debug log to trace a failed update across objects. Earlier observations carry timestamps so the assistant can distinguish them from current results.

[Agent workflow](docs/service_architecture.md#agent-workflow) · [Six read-only tools](docs/service_architecture.md#read-only-tools)

## Demo

The assistant searches Salesforce documentation for routing guidance, then checks the active assignment rule in the connected org.

[![A two-turn conversation about routing high-priority Cases](docs/assistant-demo.gif)](docs/assistant-demo.mp4)

[Watch the routing demo (32 s)](docs/assistant-demo.mp4) · [Follow a failed Case update from Salesforce to the debug log (2 min 47 s)](docs/salesforce-demo.mp4)

## Results

| Measure | Result |
| --- | ---: |
| [Multi-turn scenarios passed](evaluation/agent/results/llm_planner_review/summary.json) | **19/20** |
| [Correct answers in the main suite](evaluation/agent/results/llm_planner_review/scored_results.csv) | **41/42** |
| [Additional scenarios passed](evaluation/agent/results/llm_planner_holdout_review/summary.json) | **4/5** |
| [Planned reads with matching execution outcomes](docs/service_architecture.md#verification-results) | **47/47** |
| [Stale answers on freshness-sensitive turns](evaluation/agent/results/llm_planner_review/summary.json) | **1/13** |

### Evaluation method

Each multi-turn suite ran once with live model calls and simulated Salesforce responses. We used **LLM-as-a-Judge** with GPT-5.4 to grade answers against a [fixed rubric](evaluation/agent/multi_turn_rubric.md). Python independently checked tool selection, arguments and execution outcomes.

All 47 planned reads had recorded outcomes, including two injected timeouts. A plan can still miss a necessary lookup. On one repeated question, the assistant reused an earlier empty log search and missed a new error.

### Separate benchmarks

- [Retrieval](evaluation/retrieval/README.md) — Hybrid RRF reached **0.657 Recall@5** at **31.8 ms P95** on the 594-chunk snapshot. The current corpus has 600 chunks.
- [Judge validation](evaluation/agent/judge_validation.md) — Claude and a human reviewer reached **κ = 0.83** on 53 single-turn answers after label review. This study used a different judge and rubric from the multi-turn evaluation.
- [Performance](evaluation/performance/README.md) — A live Salesforce log lookup that previously timed out completed in **8.0 s**. A separate 30-second test with mock Salesforce recorded **0 failures in 333 requests** at 50 concurrent users.

[All evaluation results and limitations](evaluation/README.md)

## Quick start

Start Docker Desktop and create `.env` in the repository root. Choose an OpenAI model that supports structured outputs and tool calls.

```dotenv
OPENAI_API_KEY=your_openai_api_key
OPENAI_MODEL=your_openai_model
CRM_DATA_SOURCE=mock
```

```sh
docker compose up -d --build
```

Open [Streamlit](http://127.0.0.1:18501) and ask **What is the current status and priority of Case 500000000000001AAA?**

Mock mode uses sample Salesforce records and live OpenAI calls. The first startup can take a few minutes to download the retrieval model and build the index. Docker volumes retain the caches.

[FastAPI docs](http://127.0.0.1:18000/docs) · [Connect a Salesforce test org](docs/running.md)

## Repository guide

| Path | Responsibility |
| --- | --- |
| [Frontend](frontend/) and [backend](backend/) | Streamlit chat, FastAPI and Redis sessions |
| [Agent](src/agent/) | [LLM planning](src/agent/planner.py), [LangGraph execution](src/agent/graph.py) and citations |
| [MCP server](src/mcp_server.py) and [Salesforce client](src/salesforce/) | Read-only tools and mock data |
| [Retrieval](src/retrieval/) and [corpus](src/corpus/) | Document indexing, search and ranking |
| [Evaluation](evaluation/) | Datasets, replay runners, execution audits and results |

[Architecture](docs/service_architecture.md) · [Setup](docs/running.md) · [Project summary in Korean](PROGRESS.md)
