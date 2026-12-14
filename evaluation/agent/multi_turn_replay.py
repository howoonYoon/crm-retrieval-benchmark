"""Replay Salesforce transport data through the production client and MCP tools."""

from __future__ import annotations

import json
import re
from copy import deepcopy
from pathlib import Path
from typing import Any
from unittest.mock import patch
from xml.sax.saxutils import escape

import httpx

from .run_evaluation import MCPClient

import mcp_server
from salesforce.client import SalesforceClient

ROOT = Path(__file__).resolve().parent
TOKEN = re.compile(r"\{\{([^}]+)\}\}")
RECORD_FIELDS = {"subject": "Subject", "status": "Status", "priority": "Priority",
                 "origin": "Origin", "owner_id": "OwnerId"}


class Benchmark:
    def __init__(self, dataset_path: Path = ROOT / "multi_turn_dataset.json"):
        self.path = dataset_path
        self.dataset = json.loads(dataset_path.read_text(encoding="utf-8-sig"))
        self.fixture_path = dataset_path.parent / self.dataset["fixture_file"]
        self.fixtures = json.loads(self.fixture_path.read_text(encoding="utf-8-sig"))
        self.records = self.fixtures["fixtures"]
        self.logs = self.dataset["log_fixtures"]

    def resolve(self, value: Any) -> Any:
        if isinstance(value, str):
            def replace(match):
                ref = match[1]
                if ref.startswith("log:"):
                    return self.logs[ref.removeprefix("log:")]["log_id"]
                return self.records[ref]["case_id"]
            return TOKEN.sub(replace, value)
        if isinstance(value, list):
            return [self.resolve(entry) for entry in value]
        if isinstance(value, dict):
            return {key: self.resolve(entry) for key, entry in value.items()}
        return value


def record_payload(fixture: dict) -> dict:
    return {
        "Id": fixture["case_id"],
        **{api: fixture[key] for key, api in RECORD_FIELDS.items() if key in fixture},
        "Owner": {"Name": fixture["owner"]},
    }


class ReplaySalesforce(SalesforceClient):
    """Supply REST/SOAP responses; leave Case parsing and log discovery to SalesforceClient."""

    def __init__(self, benchmark: Benchmark, initial: dict):
        self.access_token = "replay"
        self.records = {key: record_payload(benchmark.records[key]) for key in initial["records"]}
        self.log_catalog = benchmark.logs
        self.visible_logs = list(initial["logs"])
        self.fixture_records = benchmark.records
        self.metadata = dict(benchmark.fixtures["case_metadata"])
        self.metadata["Support_Tier__c"] = initial.get("support_tier_active", self.metadata["Support_Tier__c"])
        self.inactive_tiers = []
        self.rule = deepcopy(benchmark.records.get(initial.get("assignment_rule_from"), {}).get("assignment_rule"))
        self.faults = {}

    def apply(self, changes: list[dict]) -> None:
        for change in changes:
            for action, value in change.items():
                match action:
                    case "append_logs":
                        for key in value:
                            if key not in self.log_catalog or key in self.visible_logs:
                                raise ValueError(f"Invalid log transition: {key}")
                            self.visible_logs.append(key)
                    case "update_record":
                        record = self.records[value["fixture"]]
                        record.update({k: v for k, v in value["fields"].items() if k in RECORD_FIELDS.values()})
                    case "copy_owner":
                        source, target = self.records[value["from"]], self.records[value["to"]]
                        target.update(OwnerId=source["OwnerId"], Owner=deepcopy(source["Owner"]))
                    case "set_support_tier_active":
                        self.metadata["Support_Tier__c"] = value
                    case "support_tier_inactive":
                        self.inactive_tiers = value
                    case "set_assignment_priority":
                        self.rule["value"] = value
                    case "set_fault":
                        if value["outcome"] != "timeout":
                            raise ValueError("Unsupported fault")
                        self.faults[self.call_key(value["tool"], value["args"])] = value["outcome"]
                    case "clear_fault":
                        del self.faults[self.call_key(value["tool"], value["args"])]
                    case _:
                        raise ValueError(f"Unsupported transition: {action}")

    @staticmethod
    def call_key(name: str, args: dict) -> str:
        return json.dumps([name, args], sort_keys=True)

    async def get(self, path: str, *, params: dict | None = None) -> dict:
        if path == "/query":
            case_id = re.search(r"WHERE Id = '([^']+)'", params["q"])[1]
            return {"records": [item for item in self.records.values() if item["Id"][:15] == case_id[:15]]}
        if path == "/sobjects/Case/describe":
            fields = []
            for name, values in self.metadata.items():
                inactive = self.inactive_tiers if name == "Support_Tier__c" else []
                fields.append({
                    "name": name, "label": name, "type": "picklist", "updateable": True, "nillable": True,
                    "restrictedPicklist": True,
                    "picklistValues": [{"value": value, "label": value, "active": value not in inactive,
                                        "defaultValue": False} for value in [*values, *inactive]],
                })
            return {"fields": fields}
        if path == "/tooling/query":
            limit = int(params["q"].rsplit("LIMIT ", 1)[1])
            visible = sorted((self.log_catalog[key] for key in self.visible_logs),
                             key=lambda log: log["start_time"], reverse=True)
            return {"records": [
                {"Id": log["log_id"], "StartTime": log["start_time"], "Status": "Success",
                 "Operation": "/aura", "RequestIdentifier": log["log_id"]}
                for log in visible[:limit]
            ]}
        raise ValueError(f"Unrecognized replay REST path: {path}")

    async def get_text(self, path: str) -> str:
        return (await self._get_response(path)).text

    async def _get_response(self, path: str, *, transport=None) -> httpx.Response:
        match = re.fullmatch(r"/tooling/sobjects/ApexLog/(07L[A-Za-z0-9]+?)/Body", path)
        if not match:
            raise ValueError(f"Unrecognized replay log path: {path}")
        for key in self.visible_logs:
            log = self.log_catalog[key]
            if log["log_id"][:15] != match[1][:15]:
                continue
            case_id = self.fixture_records[log["fixture"]]["case_id"]
            # Keep Case identity in a separate debug line. Recent error excerpts do not
            # automatically reveal the Case ID, as in the production scanner.
            lines = [f"09:00:00.0|USER_DEBUG|[4]|DEBUG|UPDATE Case {case_id}"]
            for index, error in enumerate(log["errors"]):
                event = "FLOW_ELEMENT_ERROR" if error.startswith("FLOW_ELEMENT_ERROR") else "FATAL_ERROR"
                lines.append(f"09:00:00.0 ({index + 1})|{event}|{error}")
            return httpx.Response(200, text="\n".join(lines))
        response = httpx.Response(404, request=httpx.Request("GET", "https://replay.invalid" + path))
        response.raise_for_status()

    async def _read_assignment_rules_metadata(self) -> httpx.Response:
        entry = ""
        if self.rule:
            rule = {key: escape(str(value)) for key, value in self.rule.items()}
            entry = f"""<assignmentRule><fullName>Eval_Case_Assignment</fullName><active>true</active>
            <ruleEntry><assignedTo>{rule['assign_to']}</assignedTo><assignedToType>Queue</assignedToType>
            <criteriaItems><field>Case.{rule['field']}</field><operation>{rule['operator']}</operation>
            <value>{rule['value']}</value></criteriaItems></ruleEntry></assignmentRule>"""
        return httpx.Response(200, text=f"""<records xmlns="http://soap.sforce.com/2006/04/metadata">
            <fullName>Case</fullName>{entry}</records>""")


class ReplayMCPClient(MCPClient):
    """List and forward to real MCP; substitute only Salesforce transport data."""

    state: ReplaySalesforce | None = None

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        if name == "search_documents":
            return await super().call_tool(name, arguments)
        if self.state is None:
            raise RuntimeError("Replay state has not been initialized")
        if self.state.call_key(name, arguments) in self.state.faults:
            raise TimeoutError("Evaluation-injected Salesforce lookup timeout.")
        with (
            patch.object(mcp_server, "_salesforce_client", self.state),
            patch.object(mcp_server, "use_live_salesforce", return_value=True),
            patch.dict("os.environ", {"SALESFORCE_LOG_CACHE": "false"}),
        ):
            return await mcp_server.mcp.call_tool(name, arguments)
