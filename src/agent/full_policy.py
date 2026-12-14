"""Resolve the Salesforce resources that must be read for a user turn."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal, NotRequired, TypedDict
from uuid import uuid4

from langchain_core.messages import AIMessage, HumanMessage

from agent.context_separation import (
    CONTEXT_PROMPT, SeparatedState, parse_separated_turn, separated_model_context,
)
from agent.execute_mcp import make_call_key
from agent.parse_request import CASE_ID_PATTERN, get_latest_user_text

Intent = Literal[
    "live_diagnosis", "current_state", "recheck", "temporal_comparison",
    "historical_follow_up", "general_knowledge", "other",
]
READ_LIMIT = 4  # The decide node uses the same per-turn budget.
TOOL_TIME = re.compile(r"\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:[Zz]|[+-]\d{2}:\d{2})")
LOG_ID = re.compile(r"\b07L[A-Za-z0-9]{12}(?:[A-Za-z0-9]{3})?\b")
HISTORY = re.compile(
    r"\b(?:earlier|first|previous|prior|last) (?:reply|answer|result|lookup|read|log check|observation|snapshot)\b"
    r"|\b(?:that|the) (?:lookup|record|result|log check) (?:show|said|say|return|found|find)\b"
    r"|\b(?:in|from) (?:that|your) (?:lookup|previous answer|prior result)\b"
    r"|\b(?:you|we) (?:already|previously) (?:found|saw|checked|looked|retrieved)\b"
    r"|\bbefore (?:that|the earlier|the first) (?:failed )?attempt\b"
    r"|\bwhich of (?:the|those) (?:two|cases) (?:was|were)\b"
    r"|(?:이전|지난번|아까)\s*(?:조회|확인|답변)"
)
RECHECK = re.compile(r"\b(?:recheck|refresh|retry|(?:check|query|look up|verify|lookup)[^.?!]*?(?:again|once more))\b|다시\s*(?:확인|조회)")
COMPARE = re.compile(r"\b(?:compar\w*|difference|what changed|which\b[^.?!]*\bchanged)\b|비교")
NOW = re.compile(r"\b(?:now|current\w*|today|latest|still|changed|added|removed|retry)\b|현재|최신|지금")
DOCS = re.compile(r"\b(?:documentation|docs|salesforce help|how (?:can|do|should|to)|best practices)\b|문서|어떻게")
LOGS = re.compile(r"\b(?:debug logs?|apex logs?|error logs?|logs?|log check|exception|fail(?:ed|ures?|s|ing)?|error|automation issues?)\b|오류|실패|로그")
RULES = re.compile(r"\b(?:assignment rules?|routing rules?|active rule|rule entr(?:y|ies))\b|배정\s*규칙")
METADATA = re.compile(
    r"\b(?:picklist|field metadata|active values|allowed values|configured values|restricted|support_tier__c)\b"
    r"|\b(?:allowed value|accept\b[^.?!]*\bfield|field\b[^.?!]*\baccept)\b|픽리스트|허용\s*값"
)
RECORD = re.compile(
    r"\b(?:status|priorit(?:y|ies)|owners?|assigned to|(?:still|currently) open|case details|look up case)\b"
    r"|\bwho owns\b|상태|우선순위|담당자"
)
WRITE = re.compile(r"^(?:please\s+)?(?:close|delete|update|change|assign|reassign|create|enable|disable)\b")


class RequiredRead(TypedDict):
    tool: str
    args: dict


class TurnPlan(TypedDict):
    turn_id: str
    intent: Intent
    required: list[RequiredRead]
    allow_optional_tools: bool
    needs_scope: bool


class PolicyState(SeparatedState):
    policy_plan: NotRequired[TurnPlan]


def _event_times(question: str) -> list[str]:
    times = []
    for candidate in TOOL_TIME.findall(question):
        try:
            times.append(datetime.fromisoformat(candidate.upper()).isoformat())
        except ValueError:
            continue
    return list(dict.fromkeys(times))


def _intent(question: str, *, follow_up: bool, has_cases: bool) -> Intent:
    if WRITE.search(question):
        return "other"
    since_prior = re.search(r"\bsince (?:then|the last (?:check|lookup)|our previous (?:check|lookup))\b", question)
    comparison = COMPARE.search(question) or since_prior or (
        HISTORY.search(question) and re.search(r"\band\b[^.?!]*\b(?:now|current|today)\b", question)
    )
    if comparison and (since_prior or NOW.search(question) or RECHECK.search(question) or TOOL_TIME.search(question)):
        return "temporal_comparison"
    if follow_up and HISTORY.search(question) and not RECHECK.search(question):
        return "historical_follow_up"
    if DOCS.search(question) and not has_cases and not RECHECK.search(question):
        if re.search(r"\b(?:salesforce|cases?|flow|apex|validation|assignment|crm|docs)\b|세일즈포스|케이스", question):
            return "general_knowledge"
    if RECHECK.search(question):
        return "recheck"
    if LOGS.search(question):
        return "live_diagnosis"
    if RECORD.search(question) or METADATA.search(question) or RULES.search(question) or (has_cases and comparison):
        return "current_state"
    return "other"


def _resources(question: str, intent: Intent, case_ids: list[str], previous: TurnPlan | None) -> list[RequiredRead]:
    if intent == "historical_follow_up" or intent == "other":
        return []
    if intent == "general_knowledge":
        strategies = set(re.findall(r"\b(?:bm25|dense|hybrid_rrf)\b", question.lower()))
        strategy = next(iter(strategies)) if len(strategies) == 1 else "hybrid_rrf"
        return [{"tool": "search_documents", "args": {"query": question, "strategy": strategy}}]

    text = question.lower()
    log_id = LOG_ID.search(question)
    if log_id and re.search(r"\b(?:full|body|open|read|original)\b", text):
        return [{"tool": "get_apex_log_body", "args": {"log_id": log_id[0]}}]
    compares_cases = len(case_ids) > 1 and bool(COMPARE.search(text))
    rules = bool(RULES.search(text)) or (
        compares_cases and bool(re.search(r"\b(?:routing|assignment|routed|assigned)\b", text))
    )
    metadata = bool(METADATA.search(text))
    logs = bool(LOGS.search(text)) or intent == "live_diagnosis" or bool(TOOL_TIME.search(question))
    record = compares_cases or (bool(RECORD.search(text)) and not (metadata or logs or rules))
    if rules and CASE_ID_PATTERN.search(question) and RECORD.search(text):
        record = True
    if logs and re.search(r"\b(?:current (?:case )?(?:status|priority|owner)|still open)\b", text):
        record = True
    if intent in {"recheck", "temporal_comparison"} and not any((rules, metadata, logs, record)):
        earlier_calls = (previous or {}).get("required", [])
        prior = {call["tool"] for call in earlier_calls}
        if prior and prior <= {"search_documents", "get_apex_log_body"}:
            return earlier_calls
        rules = "get_assignment_rules" in prior and bool(re.search(r"\brule\b", text))
        metadata = "get_case_metadata" in prior
        logs = "get_error_logs" in prior
        record = "get_case_record" in prior and not (rules or metadata or logs)
        rules |= "get_assignment_rules" in prior and not (metadata or logs or record)

    calls = []
    if record:
        calls.extend({"tool": "get_case_record", "args": {"case_id": case}} for case in case_ids)
    if rules:
        calls.append({"tool": "get_assignment_rules", "args": {}})
    if metadata:
        calls.append({"tool": "get_case_metadata", "args": {}})
    if logs:
        event_times = _event_times(question) or [None]
        for case in case_ids or [None]:
            for when in event_times:
                args = {"case_id": case} if case else {}
                if when:
                    args["occurred_at"] = when
                calls.append({"tool": "get_error_logs", "args": args})
    return calls


def parse_policy_turn(state: PolicyState) -> dict:
    """Resolve intent from user text and carry forward the existing Case references."""
    updates = parse_separated_turn(state)
    question = get_latest_user_text(state)
    users = [message for message in state["messages"] if isinstance(message, HumanMessage)]
    case_ids = updates["case_ids"]
    specific_case = bool(CASE_ID_PATTERN.search(question) or re.search(
        r"\b(?:this|that|the same) case\b", question, re.I,
    ))
    intent = _intent(question.lower(), follow_up=len(users) > 1, has_cases=specific_case)
    required = _resources(question, intent, case_ids, state.get("policy_plan"))
    different_case = re.search(r"\b(?:a different|another) case\b", question.lower()) and not CASE_ID_PATTERN.search(question)
    needs_scope = len(required) > READ_LIMIT or bool(different_case and intent in {"current_state", "recheck", "live_diagnosis"})
    plan: TurnPlan = {
        "turn_id": users[-1].id, "intent": intent,
        "required": [] if needs_scope else required, "needs_scope": needs_scope,
        "allow_optional_tools": intent != "historical_follow_up" and not needs_scope,
    }
    return {**updates, "policy_plan": plan}


def required_outcomes(state: PolicyState) -> list[dict]:
    """Bind outcomes to the planned call arguments and this user message only."""
    plan = state["policy_plan"]
    observed = {}
    for item in state.get("turn_observations", []):
        if item["turn_id"] == plan["turn_id"]:
            # A later optional duplicate may be rejected by the executor.
            # Keep the outcome of the original dispatch for this requirement.
            observed.setdefault(make_call_key(item["tool"], item["arguments"]), item["result"]["status"])
    return [
        {**read, "turn_id": plan["turn_id"], "status": observed.get(make_call_key(read["tool"], read["args"]))}
        for read in plan["required"]
    ]


def route_required(state: PolicyState) -> Literal["queue_required", "decide"]:
    return "queue_required" if any(item["status"] is None for item in required_outcomes(state)) else "decide"


def queue_required(state: PolicyState) -> dict:
    read = next(item for item in required_outcomes(state) if item["status"] is None)
    return {"messages": [AIMessage(content="", tool_calls=[{
        "name": read["tool"], "args": read["args"], "id": f"call_{uuid4().hex}",
    }])]}


def allow_optional_tools(state: PolicyState) -> bool:
    return state["policy_plan"]["allow_optional_tools"]


def policy_context(state: PolicyState, context: dict, current_evidence: list[dict]):
    view, messages, evidence = separated_model_context(state, context, current_evidence)
    view.update(policy=state["policy_plan"], required_execution=required_outcomes(state))
    return view, messages, evidence


POLICY_PROMPT = CONTEXT_PROMPT + """\
- The policy section describes the current request. Required execution records
  the scope and outcome of each planned lookup for this user turn. A timeout,
  error or rejection leaves that resource unverified. In a comparison, label
  which values came from earlier observations and which were verified now.
- The graph dispatches required tools before your response. Use those results
  and call another relevant tool only when it would fill an unresolved gap.
  For a history-only request, answer from the earlier tool observations.
  If an earlier log search returned no matches, explain that it left the
  cause unverified within the scope checked then.
- Scope latest-error findings to the inspected logs. State the uninspected
  count when it is nonzero, and describe partial coverage when reported.
  If the user asks which Case failed and the matching excerpt has no Case ID,
  use the full log when available to verify identity. Reading one full log does
  not improve the coverage of the original scan.
- If needs_scope is true, ask the user for the required Case ID or to limit
  the number of requested reads to a single turn.
"""


def guard_policy_failures(decide):
    """Return a bounded answer when all required live reads failed."""
    async def decide_with_policy(state: PolicyState) -> dict:
        plan = state["policy_plan"]
        outcomes = required_outcomes(state)
        if outcomes and plan["intent"] != "general_knowledge" and all(
            item["status"] not in {"success", "empty"} for item in outcomes
        ):
            timed_out = all(item["status"] == "timeout" for item in outcomes)
            korean = bool(re.search(r"[가-힣]", get_latest_user_text(state)))
            missing_ids = {
                item["arguments"]["case_id"]
                for item in state.get("turn_observations", [])
                if item["turn_id"] == plan["turn_id"] and item["tool"] == "get_case_record"
                and (item["result"].get("data") or {}).get("error_code") == "case_not_found"
            }
            requested_ids = [item["args"].get("case_id") for item in outcomes]
            if all(item["tool"] == "get_case_record" for item in outcomes) and set(requested_ids) <= missing_ids:
                refs = ", ".join(requested_ids)
                answer = (
                    f"Case ID {refs}에 해당하는 레코드를 찾지 못했습니다. Case ID와 Salesforce 조회 권한을 확인해 주세요."
                    if korean else f"No Case was found for {refs}. Check the Case ID and your Salesforce access."
                )
                return {"messages": [AIMessage(content=answer)]}
            if korean:
                reason = "Salesforce 조회 시간이 초과됐습니다." if timed_out else "Salesforce 조회에 실패했습니다."
                answer = f"{reason} 현재 상태를 확인하지 못했습니다. 다시 조회해 주세요."
            else:
                reason = "The Salesforce lookup timed out." if timed_out else "The Salesforce lookup failed."
                answer = f"{reason} I couldn't verify the requested information for this turn. Please retry the lookup."
            return {"messages": [AIMessage(content=answer)]}
        return await decide(state)
    return decide_with_policy
