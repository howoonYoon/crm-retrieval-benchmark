"""Minimal asynchronous Salesforce REST and Tooling API client."""

from __future__ import annotations

import os
import re

import httpx
from dotenv import load_dotenv


load_dotenv()

API_VERSION = "v68.0"
ERROR_PATTERNS = (
    "EXCEPTION_THROWN",
    "FATAL_ERROR",
    "FLOW_ELEMENT_ERROR",
    "FIELD_CUSTOM_VALIDATION_EXCEPTION",
    "VALIDATION_FAIL",
    "CANNOT_INSERT_UPDATE_ACTIVATE_ENTITY",
)
CASE_OBJECT_PATTERNS = (
    re.compile(r"\bCaseTrigger\b", re.IGNORECASE),
    re.compile(r"\bSObject\s*[:=|]\s*Case\b", re.IGNORECASE),
    re.compile(r"\bObject(?:Type)?\s*[:=|]\s*Case\b", re.IGNORECASE),
    re.compile(r"\bFROM\s+Case\b", re.IGNORECASE),
    re.compile(r"\b(?:INSERT|UPDATE|DELETE|UPSERT)\s+Case\b", re.IGNORECASE),
)
VALIDATION_EVENT = re.compile(
    r"(?:^|\|)(VALIDATION_RULE|VALIDATION_FORMULA|VALIDATION_FAIL|VALIDATION_PASS)"
    r"(?=\||\s|$)"
)


def extract_log_errors(body: str) -> tuple[list[str], list[dict[str, str]]]:
    """Collect error lines and the rule and formula for each retained validation failure."""
    errors = []
    validation_failures = []
    context: dict[str, str] = {}

    for line in body.splitlines():
        event = VALIDATION_EVENT.search(line)
        event_name = event.group(1) if event else None
        excerpt = line[:500]
        if event_name == "VALIDATION_RULE":
            context = {"rule": excerpt}
        elif event_name == "VALIDATION_FORMULA":
            context["formula"] = excerpt

        if any(pattern in line for pattern in ERROR_PATTERNS):
            errors.append(excerpt)
            if event_name == "VALIDATION_FAIL":
                validation_failures.append({**context, "failure": excerpt})
            if len(errors) == 10:
                break

        if event_name in ("VALIDATION_PASS", "VALIDATION_FAIL"):
            context = {}

    return errors, validation_failures


class SalesforceAuthenticationError(Exception):
    """Salesforce rejected the configured credentials."""


class SalesforceClient:
    def __init__(self):
        self.domain = os.environ["SALESFORCE_DOMAIN"].rstrip("/")
        self.client_id = os.environ["SALESFORCE_CLIENT_ID"]
        self.client_secret = os.environ["SALESFORCE_CLIENT_SECRET"]
        self.access_token = None
        self.instance_url = None

    async def authenticate(self):
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(
                f"{self.domain}/services/oauth2/token",
                data={
                    "grant_type": "client_credentials",
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                },
            )
            if response.status_code in {400, 401, 403}:
                raise SalesforceAuthenticationError("Salesforce authentication failed.")
            response.raise_for_status()
            data = response.json()

        self.access_token = data["access_token"]
        self.instance_url = data.get("instance_url", self.domain)

    async def _get_response(self, path, params=None):
        if not self.access_token:
            await self.authenticate()

        url = f"{self.instance_url}/services/data/{API_VERSION}{path}"

        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(
                url,
                headers={"Authorization": f"Bearer {self.access_token}"},
                params=params,
            )

            if response.status_code == 401:
                await self.authenticate()
                url = f"{self.instance_url}/services/data/{API_VERSION}{path}"
                response = await client.get(
                    url,
                    headers={"Authorization": f"Bearer {self.access_token}"},
                    params=params,
                )
                if response.status_code == 401:
                    raise SalesforceAuthenticationError("Salesforce authentication failed.")

            response.raise_for_status()
            return response

    async def get(self, path, params=None):
        response = await self._get_response(path, params=params)
        return response.json()

    async def get_text(self, path, params=None):
        response = await self._get_response(path, params=params)
        return response.text

    async def get_case_record(self, case_id: str):
        if not re.fullmatch(
            r"500[A-Za-z0-9]{12}(?:[A-Za-z0-9]{3})?",
            case_id,
        ):
            raise ValueError("Invalid Salesforce Case record ID")

        soql = (
            "SELECT Id, CaseNumber, Subject, Description, "
            "Status, Priority, Origin, CreatedDate "
            f"FROM Case WHERE Id = '{case_id}' LIMIT 1"
        )
        result = await self.get("/query", params={"q": soql})
        records = result.get("records", [])
        return records[0] if records else None

    async def get_case_metadata(self):
        result = await self.get("/sobjects/Case/describe")
        target_fields = {
            "Status",
            "Priority",
            "Origin",
            "OwnerId",
            "Subject",
            "Description",
            "Support_Tier__c",
            "Resolution_Notes__c",
        }

        return {
            "object": "Case",
            "fields": [
                {
                    "name": field["name"],
                    "label": field["label"],
                    "type": field["type"],
                    "updateable": field["updateable"],
                    "nillable": field["nillable"],
                    **(
                        {
                            "picklistValues": field.get("picklistValues", []),
                            "restrictedPicklist": field.get("restrictedPicklist"),
                        }
                        if field["type"] in {"picklist", "multipicklist"}
                        else {}
                    ),
                }
                for field in result["fields"]
                if field["name"] in target_fields
            ],
        }

    async def list_apex_logs(self, limit: int = 20) -> list[dict]:
        """Return the most recent Apex debug-log records."""
        if not 1 <= limit <= 100:
            raise ValueError("Apex log limit must be between 1 and 100")

        soql = (
            "SELECT Id, StartTime, Status, Operation, RequestIdentifier "
            "FROM ApexLog ORDER BY StartTime DESC "
            f"LIMIT {limit}"
        )
        result = await self.get("/tooling/query", params={"q": soql})
        records = result.get("records", [])
        return records if isinstance(records, list) else []

    async def get_apex_log_body(self, log_id: str) -> str:
        """Return the plain-text body of one Apex debug log."""
        if not re.fullmatch(r"07L[A-Za-z0-9]{12}(?:[A-Za-z0-9]{3})?", log_id):
            raise ValueError("Invalid Salesforce ApexLog ID")
        return await self.get_text(f"/tooling/sobjects/ApexLog/{log_id}/Body")

    async def get_error_logs(self, case_id: str | None = None) -> dict:
        """Find recent Apex logs containing supported error events."""
        if case_id and not re.fullmatch(
            r"500[A-Za-z0-9]{12}(?:[A-Za-z0-9]{3})?",
            case_id,
        ):
            raise ValueError("Invalid Salesforce Case record ID")

        logs = await self.list_apex_logs(limit=100)
        matches = []

        for log in logs:
            log_id = log.get("Id")
            if not isinstance(log_id, str):
                continue

            body = await self.get_apex_log_body(log_id)
            matched_by = []

            if case_id and (case_id in body or case_id[:15] in body):
                matched_by.append("case_id")
            if any(pattern.search(body) for pattern in CASE_OBJECT_PATTERNS):
                matched_by.append("case_object")

            if case_id and not matched_by:
                continue

            errors, validation_failures = extract_log_errors(body)
            if not errors:
                continue

            matches.append(
                {
                    "log_id": log_id,
                    "start_time": log.get("StartTime"),
                    "status": log.get("Status"),
                    "operation": log.get("Operation"),
                    "request_id": log.get("RequestIdentifier"),
                    "matched_by": matched_by or ["recent_error"],
                    "errors": errors,
                    "validation_failures": validation_failures,
                }
            )
            if len(matches) >= 5:
                break

        return {
            "scope": "case" if case_id else "recent",
            "case_id": case_id,
            "matching_logs": matches,
            "scanned_logs": len(logs),
            "note": (
                "Results cover only inspected debug logs. Exceptions may be "
                "handled without transaction failure. A case_object match is "
                "candidate evidence and may refer to a different Case record. "
                "No matches does not mean no errors occurred."
            ),
        }
