"""Render citations from tool evidence selected by the model."""

import json
import re
from html import escape
from typing import Any


UNVERIFIED_ANSWER = "I couldn't validate the response. Please ask again."
ANSWER_LINK_OR_SOURCES = re.compile(
    r"https?://|www\.|\]\s*\(|\]\s*\[|<\s*[a-z!/][^>]*>"
    r"|(?m:^[ \t#*]*(?:sources|출처)[ \t*:]*(?:$|:))",
    re.IGNORECASE,
)
HTTP_URL = re.compile(r"https?://[^\s<>\\]+", re.IGNORECASE)
MARKDOWN_SPECIAL = re.compile(r"[\\`*_{}\[\]()#!|~]")


def source_id(evidence: dict[str, Any]) -> str | None:
    if evidence["evidence_type"] == "document":
        data = evidence["data"]
        reference = data.get("evidence_id") or data.get("doc_id")
    else:
        reference = evidence["source_ref"]
    if isinstance(reference, str) and reference.strip() and reference != "unknown":
        return reference
    return None


def render_answer(content: str, evidence: list[dict[str, Any]]) -> str:
    """Filter the model's source IDs and build links from evidence fields."""
    try:
        response = json.loads(content)
    except json.JSONDecodeError:
        return UNVERIFIED_ANSWER

    if not isinstance(response, dict):
        return UNVERIFIED_ANSWER
    answer = response.get("answer")
    selected_ids = response.get("source_ids")
    if (
        not isinstance(answer, str)
        or not answer.strip()
        or not isinstance(selected_ids, list)
        or ANSWER_LINK_OR_SOURCES.search(answer)
    ):
        return UNVERIFIED_ANSWER

    available = {item["source_id"]: item for item in evidence if item["source_id"]}
    sources = []
    seen = set()
    for selected_id in selected_ids:
        if not isinstance(selected_id, str) or selected_id in seen or selected_id not in available:
            continue
        seen.add(selected_id)
        item = available[selected_id]
        is_document = item["evidence_type"] == "document"
        label = (item["data"].get("title") if is_document else None) or selected_id
        if item.get("historical"):
            label = item["data"].get("title") if is_document else item["source_ref"]
            label = label or item["source_ref"]
            if item["observed_at"] and not is_document:
                label = f"{label} (observed {item['observed_at']})"
        label = MARKDOWN_SPECIAL.sub(r"\\\g<0>", escape(" ".join(str(label).split()), quote=False))
        url = item["data"].get("url") if is_document else None
        if isinstance(url, str) and HTTP_URL.fullmatch(url):
            sources.append(f"- [{label}](<{url}>)")
        else:
            sources.append(f"- {label}")

    if not sources:
        return answer.strip()
    return answer.strip() + "\n\n### Sources\n" + "\n".join(sources)
