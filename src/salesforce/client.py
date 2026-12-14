"""Minimal asynchronous Salesforce REST and Tooling API client."""

from __future__ import annotations

import asyncio
import math
import os
import re
from contextlib import nullcontext
from xml.etree import ElementTree
from datetime import datetime
from hashlib import sha256

import httpx
from dotenv import load_dotenv
from redis.asyncio import Redis
from redis.exceptions import RedisError


load_dotenv()

API_VERSION = "v68.0"
LOG_SCAN_TIMEOUT = 50
LOG_BODY_TIMEOUT = 8
LOG_BODY_CONCURRENCY = 5
LOG_RESULT_LIMIT = 5
LOG_BODY_CACHE_TTL = 120
LOG_BODY_CACHE_MAX_BYTES = 1_000_000
ASSIGNMENT_RULE_LIMIT = 10
ASSIGNMENT_ENTRY_LIMIT = 50
METADATA_NS = "{http://soap.sforce.com/2006/04/metadata}"
CASE_ID_IN_LOG = re.compile(r"(?<![A-Za-z0-9])500[A-Za-z0-9]{12}(?:[A-Za-z0-9]{3})?(?![A-Za-z0-9])")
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

    lines = body.splitlines()
    preceding_events = []
    for index, line in enumerate(lines):
        if ("|CODE_UNIT_STARTED|" in line and " trigger event " in line) or "|DML_BEGIN|" in line:
            preceding_events.append(line[:300])
            preceding_events = preceding_events[-4:]
        event = VALIDATION_EVENT.search(line)
        event_name = event.group(1) if event else None
        excerpt = line[:500]
        if event_name == "VALIDATION_RULE":
            context = {"rule": excerpt}
        elif event_name == "VALIDATION_FORMULA":
            # Salesforce splits formulas and their evaluated field values across lines.
            for continuation in lines[index + 1:index + 11]:
                if len(excerpt) >= 500 or re.match(r"^(?:\d+:\d+[^|]*\||[A-Z_]+\||VALIDATION_(?:PASS|FAIL)$)", continuation):
                    break
                excerpt = (excerpt + "\n" + continuation)[:500]
            context["formula"] = excerpt

        if any(pattern in line for pattern in ERROR_PATTERNS):
            errors.append(excerpt)
            if event_name == "VALIDATION_FAIL":
                if preceding_events:
                    context["preceding_events"] = "\n".join(preceding_events)
                validation_failures.append({**context, "failure": excerpt})
            if len(errors) == 10:
                break

        if event_name in ("VALIDATION_PASS", "VALIDATION_FAIL"):
            context = {}

    return errors, validation_failures


class SalesforceAuthenticationError(Exception):
    """Salesforce rejected the configured credentials."""


def parse_assignment_rules(xml_text: str) -> dict:
    """Turn a readMetadata AssignmentRules response into rules, entries and criteria.

    Entries keep their Salesforce order, which decides which entry applies first.
    User assignees are reported by type only so that usernames never reach the model
    or its traces; queue and role names are kept.
    """
    root = ElementTree.fromstring(xml_text)
    if root.find(".//{http://schemas.xmlsoap.org/soap/envelope/}Fault") is not None:
        raise RuntimeError("Salesforce Metadata API returned a fault.")

    def text(node, tag):
        child = node.find(f"{METADATA_NS}{tag}")
        return child.text if child is not None and child.text is not None else None

    rules = []
    for rule in root.iter(f"{METADATA_NS}assignmentRule"):
        entries = []
        for position, entry in enumerate(rule.findall(f"{METADATA_NS}ruleEntry"), start=1):
            assignee_type = text(entry, "assignedToType")
            entries.append({
                "order": text(entry, "order") or position,
                "assigned_to": "[user]" if assignee_type == "User" else text(entry, "assignedTo"),
                "assigned_to_type": assignee_type,
                "criteria": [
                    {"field": text(item, "field"), "operation": text(item, "operation"), "value": text(item, "value")}
                    for item in entry.findall(f"{METADATA_NS}criteriaItems")
                ],
                **({"formula": text(entry, "formula")} if text(entry, "formula") else {}),
            })
        rules.append({
            "name": text(rule, "fullName"),
            "active": text(rule, "active") == "true",
            "entry_count": len(entries),
            "entries": entries[:ASSIGNMENT_ENTRY_LIMIT],
            "entries_truncated": len(entries) > ASSIGNMENT_ENTRY_LIMIT,
        })
    return {"object": "Case", "rules": rules[:ASSIGNMENT_RULE_LIMIT], "rules_truncated": len(rules) > ASSIGNMENT_RULE_LIMIT}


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

    async def _get_response(self, path, params=None, *, transport: httpx.AsyncClient | None = None):
        if not self.access_token:
            await self.authenticate()

        url = f"{self.instance_url}/services/data/{API_VERSION}{path}"

        async with httpx.AsyncClient(timeout=10) if transport is None else nullcontext(transport) as client:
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

        fields = "Id, CaseNumber, Subject, Description, Status, Priority, Origin, CreatedDate, OwnerId, Owner.Name"
        where = f"FROM Case WHERE Id = '{case_id}' LIMIT 1"
        try:
            result = await self.get("/query", params={"q": f"SELECT {fields}, Account.Allowed_Support__c {where}"})
        except httpx.HTTPStatusError as exc:
            # The support-eligibility field is custom and can be absent in other orgs.
            if exc.response.status_code != 400 or not all(
                token in exc.response.text for token in ("INVALID_FIELD", "Allowed_Support__c")
            ):
                raise
            result = await self.get("/query", params={"q": f"SELECT {fields} {where}"})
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

    async def get_assignment_rules(self) -> dict:
        """Read the Case assignment rules and their entries without changing anything.

        Rule entries are available only from the Metadata API, so this sends one
        SOAP readMetadata request. It is the only non-REST call the client makes.
        """
        if not self.access_token:
            await self.authenticate()
        for attempt in range(2):
            response = await self._read_assignment_rules_metadata()
            if "INVALID_SESSION_ID" in response.text and attempt == 0:
                await self.authenticate()
                continue
            break
        if response.status_code != 200:
            raise httpx.HTTPStatusError(
                "Salesforce Metadata API request failed.", request=response.request, response=response
            )
        return parse_assignment_rules(response.text)

    async def _read_assignment_rules_metadata(self) -> httpx.Response:
        version = API_VERSION.lstrip("v")
        envelope = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" '
            'xmlns:met="http://soap.sforce.com/2006/04/metadata">'
            f"<soapenv:Header><met:SessionHeader><met:sessionId>{self.access_token}</met:sessionId>"
            "</met:SessionHeader></soapenv:Header>"
            "<soapenv:Body><met:readMetadata><met:type>AssignmentRules</met:type>"
            "<met:fullNames>Case</met:fullNames></met:readMetadata></soapenv:Body></soapenv:Envelope>"
        )
        async with httpx.AsyncClient(timeout=30) as http:
            return await http.post(
                f"{self.instance_url}/services/Soap/m/{version}",
                content=envelope.encode("utf-8"),
                headers={"Content-Type": "text/xml; charset=UTF-8", "SOAPAction": '""'},
            )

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

    async def get_apex_log_body(self, log_id: str, *, transport: httpx.AsyncClient | None = None) -> str:
        """Return the plain-text body of one Apex debug log."""
        if not re.fullmatch(r"07L[A-Za-z0-9]{12}(?:[A-Za-z0-9]{3})?", log_id):
            raise ValueError("Invalid Salesforce ApexLog ID")
        path = f"/tooling/sobjects/ApexLog/{log_id}/Body"
        if transport is None:
            return await self.get_text(path)
        return (await self._get_response(path, transport=transport)).text

    async def get_error_logs(self, case_id: str | None = None, occurred_at: str | None = None) -> dict:
        """Find recent Apex logs containing supported error events."""
        redis_url = os.getenv("REDIS_URL")
        cache_enabled = os.getenv("SALESFORCE_LOG_CACHE", "").lower() == "true"
        cache = Redis.from_url(redis_url, socket_connect_timeout=0.25, socket_timeout=0.25) if (
            redis_url and cache_enabled
        ) else None
        async with (
            cache if cache is not None else nullcontext(),
            httpx.AsyncClient(timeout=10) as transport,
        ):
            return await self._scan_error_logs(case_id, occurred_at, cache, transport=transport)

    async def _scan_error_logs(
        self, case_id: str | None, occurred_at: str | None, cache: Redis | None,
        *, transport: httpx.AsyncClient | None = None,
    ) -> dict:
        if case_id and not CASE_ID_IN_LOG.fullmatch(case_id):
            raise ValueError("Invalid Salesforce Case record ID")

        def parse_time(value: str) -> datetime:
            timestamp = datetime.fromisoformat(value)
            if timestamp.utcoffset() is None:
                raise ValueError("Log search time must include a timezone offset")
            return timestamp

        target_time = parse_time(occurred_at) if occurred_at else None

        def time_distance(log: dict) -> float:
            try:
                return abs((parse_time(log["StartTime"]) - target_time).total_seconds())
            except (KeyError, TypeError, ValueError):
                return math.inf

        loop = asyncio.get_running_loop()
        deadline = loop.time() + LOG_SCAN_TIMEOUT
        logs = await asyncio.wait_for(self.list_apex_logs(limit=100), timeout=LOG_SCAN_TIMEOUT)
        if target_time is not None:
            logs = sorted(logs, key=time_distance)

        cache_scope = sha256(f"{self.domain}|{self.client_id}".encode()).hexdigest() if cache is not None else ""

        async def read_body(log_id: str) -> str:
            if cache is None:
                return await self.get_apex_log_body(log_id, transport=transport)
            key = f"salesforce:apex-log:v1:{cache_scope}:{log_id}"
            try:
                cached = await cache.get(key)
            except RedisError:
                return await self.get_apex_log_body(log_id, transport=transport)
            if cached is not None:
                return cached.decode("utf-8")
            body = await self.get_apex_log_body(log_id, transport=transport)
            encoded = body.encode("utf-8")
            if encoded and len(encoded) <= LOG_BODY_CACHE_MAX_BYTES:
                try:
                    await cache.set(key, encoded, ex=LOG_BODY_CACHE_TTL)
                except RedisError:
                    pass
            return body

        async def fetch_body(log_id: str, timeout: float) -> str | None:
            try:
                return await asyncio.wait_for(read_body(log_id), timeout=timeout)
            except (TimeoutError, httpx.TimeoutException, httpx.NetworkError):
                return None
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code not in {404, 410, 429, 500, 502, 503, 504}:
                    raise
                return None

        matches = []
        candidates = []
        scanned_logs = failed_logs = 0
        eligible_logs = [log for log in logs if isinstance(log.get("Id"), str)]
        for offset in range(0, len(eligible_logs), LOG_BODY_CONCURRENCY):
            remaining = deadline - loop.time()
            if remaining <= 0:
                break
            batch = eligible_logs[offset:offset + LOG_BODY_CONCURRENCY]
            bodies = await asyncio.gather(
                *(fetch_body(log["Id"], min(LOG_BODY_TIMEOUT, remaining)) for log in batch),
                return_exceptions=True,
            )
            for log, body in zip(batch, bodies, strict=True):
                if isinstance(body, BaseException):
                    raise body
                if body is None:
                    failed_logs += 1
                    continue
                scanned_logs += 1
                matched_by = "recent_error"
                if case_id:
                    ids = CASE_ID_IN_LOG.findall(body)
                    if any(record_id[:15] == case_id[:15] for record_id in ids):
                        matched_by = "case_id"
                    elif not ids and any(pattern.search(body) for pattern in CASE_OBJECT_PATTERNS):
                        matched_by = "case_object"
                    else:
                        continue
                errors, validation_failures = extract_log_errors(body)
                if not errors:
                    continue
                destination = candidates if matched_by == "case_object" else matches
                destination.append({
                    "log_id": log["Id"],
                    "start_time": log.get("StartTime"),
                    "status": log.get("Status"),
                    "operation": log.get("Operation"),
                    "request_id": log.get("RequestIdentifier"),
                    "matched_by": [matched_by],
                    "errors": errors,
                    "validation_failures": validation_failures,
                })
            if len(matches) >= LOG_RESULT_LIMIT:
                break

        uninspected_logs = len(logs) - scanned_logs - failed_logs
        partial = bool(failed_logs or (uninspected_logs and len(matches) < LOG_RESULT_LIMIT))
        note = (
            "Results cover only inspected debug logs. Exceptions may be handled without "
            "transaction failure. A case_object match is candidate evidence and may refer "
            "to a different Case record. No matches does not mean no errors occurred."
        )
        if partial:
            note = "Some log bodies could not be inspected. " + note
        return {
            "scope": "case" if case_id else "recent",
            "case_id": case_id,
            "matching_logs": (matches + candidates)[:LOG_RESULT_LIMIT],
            "scanned_logs": scanned_logs,
            "failed_logs": failed_logs,
            "uninspected_logs": uninspected_logs,
            "partial": partial,
            "note": note,
        }
