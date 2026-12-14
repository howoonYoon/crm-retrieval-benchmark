"""Local stdio entry point for the CRM retrieval MCP server."""

import logging
import os
import sys
from functools import wraps
from typing import Annotated, Any, Literal

import httpx
from dotenv import load_dotenv
from mcp.server import MCPServer
from pydantic import Field

from retrieval.search import search_documents as run_document_search
from salesforce.client import SalesforceAuthenticationError, SalesforceClient
from salesforce.mock_data import (
    CaseNotFoundError,
    get_assignment_rules as load_assignment_rules,
    get_case_metadata as load_case_metadata,
    get_case_record as load_case_record,
    get_error_logs as load_error_logs,
)


TopK = Annotated[int, Field(ge=1, le=10)]
CaseId = Annotated[
    str,
    Field(pattern=r"^500[A-Za-z0-9]{12}(?:[A-Za-z0-9]{3})?$"),
]
ApexLogId = Annotated[
    str,
    Field(pattern=r"^07L[A-Za-z0-9]{12}(?:[A-Za-z0-9]{3})?$"),
]

load_dotenv()

_salesforce_client: SalesforceClient | None = None


def use_live_salesforce() -> bool:
    """Return whether MCP CRM tools should call the Salesforce API."""
    return os.getenv("CRM_DATA_SOURCE", "mock").casefold() == "salesforce"


def get_salesforce_client() -> SalesforceClient:
    """Create the live Salesforce client only when it is first needed."""
    global _salesforce_client
    if _salesforce_client is None:
        _salesforce_client = SalesforceClient()
    return _salesforce_client


mcp = MCPServer(
    name="salesforce-crm-troubleshooting",
    version="0.1.0",
    description="Provides tools for diagnosing Salesforce CRM Case issues using documentation retrieval, Case records, field metadata, and error logs. Supports read-only troubleshooting.",
)


@mcp.tool()
def search_documents(
    query: str,
    top_k: TopK = 5,
    strategy: Literal["bm25", "dense", "hybrid_rrf"] = "hybrid_rrf",
) -> dict[str, Any]:
    """Search the local Salesforce documentation corpus for troubleshooting evidence."""
    return run_document_search(query=query, top_k=top_k, strategy=strategy)


def report_crm_errors(tool):
    @wraps(tool)
    async def wrapped(*args, **kwargs):
        try:
            return await tool(*args, **kwargs)
        except CaseNotFoundError:
            code = "case_not_found"
        except SalesforceAuthenticationError:
            code = "salesforce_authentication_failed"
        except (TimeoutError, httpx.TimeoutException):
            code = "salesforce_timeout"
        return {"status": "error", "error_code": code}

    return wrapped


@mcp.tool()
@report_crm_errors
async def get_case_record(case_id: CaseId) -> dict[str, Any]:
    """Retrieve a read-only Salesforce Case record by its Case ID."""
    if not use_live_salesforce():
        return load_case_record(case_id)

    record = await get_salesforce_client().get_case_record(case_id)
    if record is None:
        raise CaseNotFoundError(f"Case record not found: {case_id}")

    return {
        "schema_version": "1.0",
        "status": "ok",
        "data_source": "salesforce",
        "is_mock": False,
        "found": True,
        "record": record,
    }


@mcp.tool()
@report_crm_errors
async def get_case_metadata() -> dict[str, Any]:
    """Retrieve read-only Salesforce field metadata for the Case object."""
    if not use_live_salesforce():
        return load_case_metadata()

    metadata = await get_salesforce_client().get_case_metadata()
    return {
        "schema_version": "1.0",
        "status": "ok",
        "data_source": "salesforce",
        "is_mock": False,
        "object": {
            "api_name": metadata.get("object", "Case"),
            "label": "Case",
            "fields": metadata.get("fields", []),
        },
    }


@mcp.tool()
@report_crm_errors
async def get_assignment_rules() -> dict[str, Any]:
    """Retrieve the read-only Case assignment rules, their active state, and each entry's criteria and assignee."""
    if not use_live_salesforce():
        return load_assignment_rules()

    rules = await get_salesforce_client().get_assignment_rules()
    return {
        "schema_version": "1.0",
        "status": "ok",
        "data_source": "salesforce",
        "is_mock": False,
        **rules,
    }


@mcp.tool()
@report_crm_errors
async def get_error_logs(case_id: CaseId | None = None, occurred_at: str | None = None) -> dict[str, Any]:
    """Retrieve errors and validation context. An ISO 8601 occurred_at with timezone prioritizes nearby logs."""
    if not use_live_salesforce():
        return load_error_logs(case_id)

    diagnostics = await get_salesforce_client().get_error_logs(case_id, occurred_at)
    logs = diagnostics.get("matching_logs", [])
    return {
        "schema_version": "1.0",
        "status": "ok",
        "data_source": "salesforce",
        "is_mock": False,
        "scope": diagnostics.get("scope"),
        "case_id": diagnostics.get("case_id"),
        "count": len(logs),
        "logs": logs,
        "scanned_logs": diagnostics.get("scanned_logs", 0),
        "failed_logs": diagnostics.get("failed_logs", 0),
        "uninspected_logs": diagnostics.get("uninspected_logs", 0),
        "partial": diagnostics.get("partial", False),
        "note": diagnostics.get("note"),
    }


@mcp.tool()
@report_crm_errors
async def get_apex_log_body(log_id: ApexLogId) -> dict[str, Any]:
    """Read a full live Apex debug log by ID when error excerpts are insufficient."""
    if not use_live_salesforce():
        raise ValueError("Full Apex debug logs are available only in live Salesforce mode.")

    body = await get_salesforce_client().get_apex_log_body(log_id)
    return {
        "schema_version": "1.0",
        "status": "ok",
        "data_source": "salesforce",
        "is_mock": False,
        "log_id": log_id,
        "body": body,
    }


def main() -> None:
    """Run the server over stdin/stdout until the client disconnects."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
        force=True,
    )
    logging.getLogger(__name__).info("Starting MCP server over stdio")
    mcp.run(transport="stdio") # stdio : 표준입출력 사용해서 메세지 주고받음


if __name__ == "__main__":
    main()
