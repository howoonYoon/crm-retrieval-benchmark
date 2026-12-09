"""Opt-in LangSmith diagnostics for agent turns."""

import asyncio
import logging
import os
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from functools import lru_cache
from typing import Any

from langsmith import Client, tracing_context


def redact_run_details(runs: Sequence[dict[str, Any]]) -> Sequence[dict[str, Any]]:
    """Keep the failure signal without exporting exception text or run events."""
    for run in runs:
        if run.get("error"):
            run["error"] = "Run failed."
        run.pop("events", None)
    return runs


@lru_cache(maxsize=1)
def tracing_client() -> Client:
    return Client(
        hide_inputs=True,
        hide_outputs=True,
        hide_metadata=True,
        omit_traced_runtime_info=True,
        process_buffered_run_ops=redact_run_details,
        run_ops_buffer_size=100,
        run_ops_buffer_timeout_ms=500,
        tracing_mode="langsmith",
    )


@contextmanager
def trace_agent_turn() -> Iterator[None]:
    enabled = os.getenv("LANGSMITH_TRACING", "").strip().lower() == "true"
    if not enabled:
        with tracing_context(enabled=False):
            yield
        return

    project = os.getenv("LANGSMITH_PROJECT") or "salesforce-admin-assistant"
    with tracing_context(enabled=True, client=tracing_client(), project_name=project):
        yield


async def flush_agent_traces() -> None:
    if tracing_client.cache_info().currsize:
        try:
            await asyncio.wait_for(asyncio.to_thread(tracing_client().flush, timeout=3), timeout=3.5)
        except Exception as exc:
            logging.getLogger(__name__).warning("LangSmith flush did not complete (%s).", type(exc).__name__)
