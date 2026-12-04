# Running the assistant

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

Start Docker Desktop. Create a local `.env` in the repository root and fill in
your OpenAI API key and an available model name. Mock mode uses sample Salesforce
records and still sends model requests to OpenAI.

```dotenv
OPENAI_API_KEY=your_openai_api_key
OPENAI_MODEL=your_openai_model
CRM_DATA_SOURCE=mock
```

```cmd
docker compose up -d --build
docker compose ps
```

- Streamlit runs at `http://127.0.0.1:18501`.
- FastAPI docs run at `http://127.0.0.1:18000/docs`.
- Redis is available on `127.0.0.1:16379` for local development. The containers use the Compose service names to connect.

Try asking **“What is the current status and priority of Case 500000000000001AAA?”**
To query a Salesforce Playground instead, set `CRM_DATA_SOURCE=salesforce` and
set `SALESFORCE_DOMAIN`, `SALESFORCE_CLIENT_ID`, and
`SALESFORCE_CLIENT_SECRET` in `.env`. Keep API keys and client secrets in
local environment variables. The evaluation fixtures may contain Playground
record IDs and sample values.

Set `FRONTEND_PORT`, `BACKEND_PORT`, or `REDIS_PORT` in `.env` to override the host ports.
Use `docker compose logs -f backend frontend` to see service logs. Use `docker compose stop`
to stop the stack and retain Redis data.

## Run the troubleshooting agent locally

Install the dependencies and set `OPENAI_API_KEY` and `OPENAI_MODEL` in `.env`.
From the repository root in PowerShell, run:

```powershell
python -m pip install -r requirements.txt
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
cache hit`. Salesforce debug-log scans fetch the newest 100 log headers
and read up to five bodies concurrently. They return available matches and
scan coverage before the agent's tool timeout. Supplying a timestamp with a
timezone prioritizes the nearest log headers.

Set `SALESFORCE_LOG_CACHE=true` with `REDIS_URL` to cache debug-log
bodies up to 1 MB for two minutes. Each search still fetches the live log
list. When Redis is unavailable, the scan reads the bodies from Salesforce.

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

The server exposes five read-only tools:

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
