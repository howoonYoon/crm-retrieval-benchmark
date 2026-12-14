# Performance evaluation

[Evaluation overview](../README.md) · [Service setup](../../docs/running.md)

## Salesforce log lookup

These measurements come from a live test org. The [same-question comparison](../agent/results/log_lookup_optimization/final/comparison.json) disabled caching and tested 20 questions. Bounded parallel requests and HTTP connection reuse reduced log lookup timeouts from four to zero. The log population could change between runs.

Q15 had previously hit the 60-second **tool** timeout. After optimisation the lookup took 7.96 seconds and the full turn took 17.04 seconds.

## Redis cache

A [separate Q15 experiment](../agent/results/log_lookup_optimization/final/cache_comparison.json) scanned 65 logs in each trial and fetched the log list every time. The warm cache avoided fetching individual log bodies again.

| Cache | Lookup | Salesforce log-body requests |
| --- | ---: | ---: |
| Disabled | 7.99 s | 65 |
| Cold | 7.42 s | 65 |
| Warm | 2.46 s | 0 |

## Session isolation

A [Redis 8 integration test](results/redis_session_isolation.json) used a dedicated database and live read-only Salesforce access. Two chat sessions retained their own Case references after the backend restarted. This test checks conversation checkpoints separately from the log cache.

## Locust results

Locust sent new-session Case lookups to `POST /chat` with mock Salesforce, live
OpenAI, and Redis checkpointing. Each concurrency level ran for 30 seconds.
These are short-run measurements.

| Concurrent users | Requests/s | P50 | P95 | Failed requests |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 0.25 | 3.0 s | 3.7 s | 0 |
| 5 | 1.29 | 2.8 s | 3.4 s | 0 |
| 10 | 2.55 | 2.9 s | 3.5 s | 0 |
| 20 | 4.44 | 2.9 s | 4.1 s | 0 |
| 30 | 6.57 | 2.9 s | 5.3 s | 0 |
| 50 | 10.42 | 3.3 s | 5.4 s | 0 |

The 50-user stage completed 333 requests. No stage recorded an HTTP 429.
At 20 users, LangSmith showed a median of **2.72 seconds** in model calls and
**9 milliseconds** in MCP execution for the baseline trace sample. Removing
redundant Redis work for new sessions produced mixed P95 results across the
tested loads. [Baseline and retest](results/comparison.json) ·
[30- and 50-user results](results/extended/comparison.json) ·
[Reproduction instructions](#chat-load-test)

This workload measured short bursts of new sessions on an earlier deployment. It does not establish sustained throughput for the current planner or the Salesforce API.

## Chat load test

From the repository root, build the backend and start an isolated mock
instance alongside the existing Compose Redis service.

```cmd
docker compose build backend
docker compose up -d redis
docker compose run --rm --detach --no-deps --name crm-perf --publish 127.0.0.1:28000:8000 -e CRM_DATA_SOURCE=mock -e REDIS_URL=redis://redis:6379/5 -e LANGSMITH_TRACING=true -e LANGSMITH_PROJECT=crm-chat-perf backend
python -m pip install locust==2.48.0
python -m evaluation.performance.run_load_test --host http://127.0.0.1:28000 --users 1 5 10 20 30 50 --output evaluation/performance/results/run --containers crm-perf crm-retrieval-benchmark-redis-1
docker stop crm-perf
```

The workload sends Case status and priority questions in new sessions.
The mock replaces Salesforce responses, while model calls still use OpenAI.
The runner saves Locust statistics, HTTP 429 counts and Docker samples for
30-second stages with 1, 5, 10, 20, 30 and 50 users.

The example enables LangSmith tracing as in the recorded workload. Set `LANGSMITH_TRACING=false` for a local run without tracing. Use a fresh output directory and a dedicated Redis database.
