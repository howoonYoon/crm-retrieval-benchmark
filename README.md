# Salesforce Admin Assistant and Retrieval Benchmark

A read-only assistant that helps Salesforce admins diagnose Case failures using
debug logs, records, metadata, and official documentation. It supports
follow-up questions and cites the evidence it used.

## Quick start

Start Docker Desktop. Create a local `.env` in the repository root.

```dotenv
OPENAI_API_KEY=your_openai_api_key
OPENAI_MODEL=your_openai_model
CRM_DATA_SOURCE=mock
```

```sh
docker compose up -d --build
```

Open [Streamlit](http://127.0.0.1:18501) or [FastAPI docs](http://127.0.0.1:18000/docs).
Try asking **?What is the current status and priority of Case 500000000000001AAA??**
Mock mode uses sample Salesforce records and calls OpenAI for model responses.
Keep credentials in your local `.env`.

[Salesforce Playground setup, local CLI, Redis, and LangSmith](docs/running.md)

## Architecture

```mermaid
flowchart LR
    UI["Streamlit chat"] -->|"POST /chat and session_id"| API["FastAPI"]
    API --> Agent["LangGraph read-only agent"]
    CLI["Local CLI"] --> Agent
    API -->|"Conversation checkpoints"| Redis["Redis 8"]
    Agent --> LLM["OpenAI"]
    Agent --> MCP["MCP server over stdio"]
    MCP --> Docs["Salesforce documentation retrieval"]
    MCP --> CRM["Mock fixtures or Salesforce REST and Tooling APIs"]
    Docs -->|"Search result cache"| Redis
    MCP -.->|"Optional Apex log body cache"| Redis
    Agent -.->|"Optional redacted traces"| Smith["LangSmith"]
```

## Results

| Evaluation | Observed result |
| --- | --- |
| [Document retrieval](evaluation/retrieval/results/metrics.csv) | Hybrid RRF led the 20-question benchmark with 0.657 Recall@5, 0.679 MRR@5, and 31.8 ms P95. |
| [Agent evaluation](evaluation/agent/results/log_lookup_optimization/final/summary.json) | The 20-scenario baseline had 15/20 task successes and 19/20 correct tool selections under the stricter criteria set on 2026-12-09 (18/20 before). The targeted reruns of [Q02](evaluation/agent/results/subset/q02_validation_rule/scored_results.csv) and [Q16](evaluation/agent/results/subset/q16_record_investigation/scored_results.csv) both passed tool selection and answer review. After adding manual-handling guidance to refusals and a read-only `get_assignment_rules` tool, a full rerun had 20/20 correct tool selections and 20/20 judge-graded passes. |
| [LLM-as-a-Judge](evaluation/README.md#llm-as-a-judge-answer-grading) | On 53 manually graded answers, GPT agreed with the reviewer in 89% of cases (kappa 0.76) and Claude Sonnet in 93% (kappa 0.83). Counting a failure only when both judges fail gave 94% agreement (kappa 0.87). |
| [Apex log lookup](evaluation/agent/results/log_lookup_optimization/final/comparison.json) | Timeouts fell from 4 to 0 on the same 20 scenarios. In Q15, lookup went from a 60-second timeout to 8.0 seconds. |
| [Redis session isolation](evaluation/performance/results/redis_session_isolation.json) | Two conversations kept their own Case context after a backend restart. |
| [Locust at 50 concurrent users](evaluation/performance/results/extended/comparison.json) | 333 requests over a 30-second stage, 10.42 requests/s, 5.4 s P95, and 0 failures using Mock Salesforce and live OpenAI. |

![Two line charts showing throughput rising to 10.42 requests per second and P95 latency reaching 5.4 seconds at 50 concurrent users](evaluation/performance/results/load_test_plot.png)

See the [evaluation guide](evaluation/README.md) for methodology, guardrail
tests, cache measurements, and reproduction commands.
