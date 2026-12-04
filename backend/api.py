"""Expose the CRM troubleshooting agent over HTTP."""

import json
import logging
import os
from contextlib import asynccontextmanager
from typing import Annotated
from time import perf_counter
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from langchain_core.messages import HumanMessage, ToolMessage
from langgraph.checkpoint.redis.aio import AsyncRedisSaver
from openai import APIError, RateLimitError
from pydantic import BaseModel, StringConstraints
from redis.asyncio import Redis
from redis.exceptions import RedisError

from agent.runner import RUN_TIMEOUT_SECONDS, agent_runtime, create_conversation, run_turn

LOGGER = logging.getLogger("uvicorn.error")
TOOL_NOTICES = {
    "case_not_found": "Case not found. Check the Case ID and try again.",
    "salesforce_authentication_failed": "Salesforce authentication failed. Check the connection settings.",
    "salesforce_timeout": "The Salesforce request timed out. Try again in a moment.",
}


class ChatRequest(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    session_id: UUID | None = None


class ChatResponse(BaseModel):
    session_id: UUID
    answer: str


@asynccontextmanager
async def lifespan(app: FastAPI):
    redis_url = os.getenv("REDIS_URL")
    app.state.conversations = {}
    app.state.redis = None
    if redis_url:
        async with Redis.from_url(redis_url, decode_responses=True, socket_timeout=5, socket_connect_timeout=5) as redis:
            async with AsyncRedisSaver.from_conn_string(
                redis_client=redis,
                checkpoint_prefix="crm_checkpoint",
                checkpoint_write_prefix="crm_checkpoint_write",
            ) as saver:
                await saver.asetup()
                async with agent_runtime(saver) as graph:
                    app.state.redis = redis
                    app.state.graph = graph
                    yield
        return

    async with agent_runtime() as graph:
        app.state.graph = graph
        yield


app = FastAPI(title="Salesforce CRM Troubleshooting", lifespan=lifespan)


@app.middleware("http")
async def log_chat_duration(request: Request, call_next):
    if request.url.path != "/chat" or request.method != "POST":
        return await call_next(request)
    started_at = perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        LOGGER.info("chat request status=%d duration_ms=%.1f", status, (perf_counter() - started_at) * 1000)


@app.exception_handler(APIError)
async def handle_openai_error(_request: Request, exc: APIError):
    if isinstance(exc, RateLimitError):
        return JSONResponse(status_code=429, content={"detail": "OpenAI request limit reached."})
    return JSONResponse(status_code=502, content={"detail": "The OpenAI request failed."})


def chat_answer(result) -> str:
    messages = result["messages"]
    notices = {}
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            break
        if isinstance(message, ToolMessage):
            payload = json.loads(message.content)
            data = payload.get("data")
            if payload.get("status") == "tool_error" and isinstance(data, dict):
                notice = TOOL_NOTICES.get(data.get("error_code"))
                if notice:
                    notices[notice] = None
    return "\n\n".join([*notices, messages[-1].text])


async def save_redis_turn(
    app: FastAPI, session_id: UUID, question: str, session_key: str, checkpoint_id: str | None,
) -> str:
    graph = app.state.graph
    thread = {"thread_id": session_id.hex}
    config = {"configurable": thread, "recursion_limit": 15}
    if checkpoint_id is not None:
        config["configurable"] = {**thread, "checkpoint_id": checkpoint_id}

    result = await run_turn(graph, question, config)
    # Publish only completed turns so a failed request cannot replace the conversation.
    snapshot = await graph.aget_state({"configurable": thread})
    await app.state.redis.set(session_key, snapshot.config["configurable"]["checkpoint_id"])
    return chat_answer(result)


async def ask_with_redis(app: FastAPI, session_id: UUID, payload: ChatRequest) -> str:
    redis = app.state.redis
    mode = "salesforce" if os.getenv("CRM_DATA_SOURCE", "mock").casefold() == "salesforce" else "mock"
    session_key = f"crm:chat:{mode}:{session_id.hex}"
    if payload.session_id is None:
        # The server-generated UUID is private until the first successful response.
        return await save_redis_turn(app, session_id, payload.question, session_key, None)

    lock = redis.lock(f"{session_key}:lock", timeout=RUN_TIMEOUT_SECONDS + 30, blocking_timeout=5)
    if not await lock.acquire():
        raise HTTPException(status_code=409, detail="Another request is processing for this session.")

    try:
        checkpoint_id = await redis.get(session_key)
        if checkpoint_id is None:
            raise HTTPException(status_code=404, detail="Chat session not found.")
        return await save_redis_turn(app, session_id, payload.question, session_key, checkpoint_id)
    finally:
        await lock.release()


@app.post("/chat", response_model=ChatResponse)
async def chat(payload: ChatRequest, request: Request) -> ChatResponse:
    if request.app.state.redis is not None:
        session_id = payload.session_id or uuid4()
        try:
            answer = await ask_with_redis(request.app, session_id, payload)
        except TimeoutError as exc:
            raise HTTPException(status_code=504, detail="The request timed out.") from exc
        except RedisError as exc:
            raise HTTPException(status_code=503, detail="The conversation store is unavailable.") from exc
        return ChatResponse(session_id=session_id, answer=answer)

    conversations = request.app.state.conversations
    session_id = payload.session_id
    if session_id is None:
        session_id = uuid4()
        ask = create_conversation(request.app.state.graph)
    else:
        ask = conversations.get(session_id)
        if ask is None:
            raise HTTPException(status_code=404, detail="Chat session not found.")

    try:
        result = await ask(payload.question)
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail="The request timed out.") from exc

    conversations[session_id] = ask
    return ChatResponse(session_id=session_id, answer=chat_answer(result))
