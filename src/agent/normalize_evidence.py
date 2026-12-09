
"""Convert MCP tool results into Evidence objects."""

from typing import Any

from agent.state import Evidence


def _assignment_rule_summary(rule: dict[str, Any]) -> str:
    """Describe a rule and its ordered entries in one line the answer can be checked against."""
    state = "active" if rule.get("active") else "inactive"
    entries = []
    for entry in rule.get("entries", []):
        criteria = " AND ".join(
            f"{item.get('field')} {item.get('operation')} {item.get('value')}"
            for item in entry.get("criteria", [])
        ) or str(entry.get("formula") or "no criteria")
        entries.append(
            f"entry {entry.get('order')}: {criteria} -> "
            f"{entry.get('assigned_to_type')} {entry.get('assigned_to')}"
        )
    return f"Case assignment rule {rule.get('name')} ({state}): " + ("; ".join(entries) or "no entries")


def normalize_evidence(
    tool_name: str,
    data: dict[str, Any],
) -> list[Evidence]:
    """Normalize a successful MCP response."""

    if data.get("status") != "ok":
        raise ValueError("MCP result status is not 'ok'.")

    if tool_name == "search_documents":
        documents = data.get("evidence")

        if not isinstance(documents, list):
            raise ValueError("Missing document evidence.")

        return [
            Evidence(
                evidence_type="document",
                summary=str(doc.get("excerpt", "")),
                source_ref=str(
                    doc.get("source_ref")
                    or doc.get("url")
                    or doc.get("doc_id")
                    or "unknown"
                ),
                data=doc,
            )
            for doc in documents
            if isinstance(doc, dict)
        ]

    if tool_name == "get_case_record":
        record = data.get("record")

        if not isinstance(record, dict):
            raise ValueError("Missing Case record.")

        return [
            Evidence(
                evidence_type="case",
                summary=(
                    f"Case {record.get('CaseNumber', '')}: "
                    f"status={record.get('Status', 'unknown')}, "
                    f"priority={record.get('Priority', 'unknown')}"
                ),
                source_ref=str(record.get("Id", "unknown")),
                data=record,
            )
        ]

    if tool_name == "get_case_metadata":
        metadata = data.get("object")

        if not isinstance(metadata, dict):
            raise ValueError("Missing Case metadata.")

        return [
            Evidence(
                evidence_type="metadata",
                summary="Salesforce Case object metadata.",
                source_ref="salesforce:Case:describe",
                data=metadata,
            )
        ]

    if tool_name == "get_assignment_rules":
        rules = data.get("rules")

        if not isinstance(rules, list):
            raise ValueError("Missing assignment rules.")

        return [
            Evidence(
                evidence_type="metadata",
                summary=_assignment_rule_summary(rule),
                source_ref=f"salesforce:Case:assignment_rule:{rule.get('name', 'unknown')}",
                data=rule,
            )
            for rule in rules
            if isinstance(rule, dict)
        ]

    if tool_name == "get_error_logs":
        logs = data.get("logs")

        if not isinstance(logs, list):
            raise ValueError("Missing error logs.")

        return [
            Evidence(
                evidence_type="log",
                summary=str(
                    log.get("message")
                    or "\n".join(log.get("errors", []))
                    or f"{log.get('operation', 'Salesforce operation')} error"
                ),
                source_ref=str(log.get("log_id", "unknown")),
                data=log,
            )
            for log in logs
            if isinstance(log, dict)
        ]

    if tool_name == "get_apex_log_body":
        log_id = data.get("log_id")
        body = data.get("body")
        if not isinstance(log_id, str) or not isinstance(body, str):
            raise ValueError("Missing Apex debug log ID or body.")
        if not body.strip():
            return []
        return [
            Evidence(
                evidence_type="log",
                summary="Full Apex debug log in the tool result.",
                source_ref=log_id,
                data={"log_id": log_id},
            )
        ]

    raise ValueError(f"Unsupported MCP tool: {tool_name}")
