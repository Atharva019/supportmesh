"""Answer draft test questions using private resources and fictional order data."""

import asyncio
import json
import re
from typing import Annotated, Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field, StringConstraints

from supportmesh.config import Settings
from supportmesh.kb.visitor_search import Citation, conflicting_windows
from supportmesh.llm import get_chat_model
from supportmesh.observability import get_logger
from supportmesh.prompts import load_prompt

logger = get_logger(__name__)

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Tone = Literal["friendly", "direct", "formal"]
PreviewTool = Literal["lookup_order", "get_shipment_status"]
_NO_EVIDENCE = "I don't have enough information to answer that. A support teammate can help."
_WORD = re.compile(r"[^\W_]+")
_COMMON_WORDS = set(
    [
        "a",
        "an",
        "are",
        "can",
        "do",
        "for",
        "how",
        "i",
        "is",
        "it",
        "my",
        "of",
        "the",
        "to",
        "what",
        "where",
        "you",
        "your",
    ]
)
_DEMO_ID = re.compile(r"\bdemo-1001\b", re.IGNORECASE)


class Resource(BaseModel):
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)
    ]
    answer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1200)]


class DraftContent(BaseModel):
    agent_name: Name = "Support assistant"
    tone: Tone = "friendly"
    resources: list[Resource] = Field(default_factory=list, max_length=12)
    tools: set[PreviewTool] = Field(default_factory=set, max_length=2)


class PreviewResult(BaseModel):
    reply: str
    sources: list[str] = Field(default_factory=list)
    tools_used: list[PreviewTool] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    mode: Literal["local_model", "hosted_model", "offline"]


class _ModelReply(BaseModel):
    evidence_ids: list[int] = Field(max_length=6, description="IDs supporting the answer")
    reply: str = Field(min_length=1, max_length=1500)


def _keywords(text: str) -> set[str]:
    return set(_WORD.findall(text.casefold())) - _COMMON_WORDS


def _sample_tools(draft: DraftContent, question: str) -> dict[PreviewTool, str]:
    if not _DEMO_ID.search(question):
        return {}
    words = _keywords(question)
    results: dict[PreviewTool, str] = {}
    if "lookup_order" in draft.tools and words & {"order", "items", "placed", "total"}:
        results["lookup_order"] = "Order DEMO-1001 contains one Canvas Daypack and has shipped."
    if "get_shipment_status" in draft.tools and words & {
        "late",
        "delayed",
        "delay",
        "overdue",
        "track",
        "tracking",
        "shipment",
        "shipping",
        "delivery",
        "delivered",
        "arrive",
        "status",
        "transit",
    }:
        results["get_shipment_status"] = (
            "Shipment for DEMO-1001 is in transit with Parcel Post. Tracking number DEMO-P1001."
        )
    return results


def _delay_reply(
    question: str, tools: dict[PreviewTool, str], resources: list[Citation]
) -> PreviewResult | None:
    words = _keywords(question)
    if not words & {"late", "delayed", "delay", "overdue"} or not words & {
        "order",
        "delivery",
        "parcel",
        "package",
        "shipment",
        "shipping",
        "demo",
    }:
        return None
    if words & {"refund", "cancel", "return", "reimbursement"}:
        return None
    if words & {"credit", "compensation", "eligible", "qualify", "goodwill", "policy", "if"}:
        # A delay policy can establish conditions, never this order's eligibility.
        policies = [
            item
            for item in resources
            if re.search(r"\b(?:credit|compensation)\b", item.excerpt, re.I)
            and re.search(r"\b(?:late|delay(?:ed|s)?|overdue|delivery)\b", item.excerpt, re.I)
        ]
        if len(policies) != 1:
            return None
        policy = policies[0]
        terms = re.sub(r"^#+[^\n]*\n", "", policy.excerpt.strip()).replace("**", "").strip()
        return PreviewResult(
            reply="I can explain the policy, but I can't confirm eligibility for a specific "
            f"order here.\n\n{terms}",
            sources=[policy.title],
            citations=[policy],
            mode="offline",
        )
    status = tools.get("get_shipment_status")
    if status:
        return PreviewResult(
            reply=f"I'm sorry for the wait. {status} The tracking record doesn't show why "
            "it's late or a new delivery date. Please ask Parcel Post for the last scan and "
            "a revised delivery estimate using that tracking number.",
            tools_used=["get_shipment_status"],
            mode="offline",
        )
    if re.search(
        r"\b(in transit|stuck|no (?:updates?|scans?)|unchanged|hasn.t moved|"
        r"last scan|no tracking|out for delivery|at the hub)\b",
        question,
        re.I,
    ):
        return PreviewResult(
            reply="That tracking update doesn't explain the delay. Please ask the carrier "
            "to trace the parcel and confirm a new delivery date. If they can't locate it, "
            "contact the seller with the last scan date.",
            mode="offline",
        )
    days = re.search(
        r"\b([1-9]\d{0,2})[ -]+days?\s+(?:late|overdue|past|beyond|from (?:the )?expected)\b",
        question,
        re.I,
    )
    apology = "I'm sorry your delivery is late."
    if days:
        duration = "a day" if days[1] == "1" else f"{days[1]} days"
        apology = f"I'm sorry your order is {duration} late."
    return PreviewResult(
        reply=f"{apology} I understand how frustrating it is to wait without knowing why. "
        "I can't see the cause yet. Could you share the latest tracking message and its date?",
        mode="offline",
    )


def _offline_answer(
    tool_results: dict[PreviewTool, str], resources: list[Citation]
) -> PreviewResult:
    if tool_results:
        return PreviewResult(
            reply=" ".join(tool_results.values()),
            tools_used=list(tool_results),
            mode="offline",
        )
    return PreviewResult(
        reply=resources[0].excerpt,
        sources=[resources[0].title],
        citations=resources[:1],
        mode="offline",
    )


async def answer_preview(
    draft: DraftContent,
    question: str,
    settings: Settings,
    resources: list[Citation],
) -> PreviewResult:
    """Only the selected excerpts and sample facts may enter the model context."""
    tool_results = _sample_tools(draft, question)
    if conflicting_windows(resources):
        return PreviewResult(reply=_NO_EVIDENCE, mode="offline")
    if reply := _delay_reply(question, tool_results, resources):
        return reply
    if not (resources or tool_results):
        return PreviewResult(reply=_NO_EVIDENCE, mode="offline")
    if settings.llm_provider == "fake" or settings.llm_model == "fake":
        return _offline_answer(tool_results, resources)

    evidence = [item.excerpt for item in resources] + list(tool_results.values())
    prompt_data = {
        "tone": draft.tone,
        "customer_question": question,
        "evidence": [{"id": i, "text": value} for i, value in enumerate(evidence, 1)],
    }
    timeout = min(settings.graph_node_timeout_seconds, 45.0)
    try:
        model = get_chat_model(
            settings=settings,
            timeout=timeout / 2 if settings.fallback_llm_provider else timeout,
            max_retries=0,
            max_tokens=512,
        )
        prompt_json = json.dumps(prompt_data, ensure_ascii=False).replace("<", r"\u003c")
        async with asyncio.timeout(timeout):
            output = await model.with_structured_output(_ModelReply, method="json_schema").ainvoke(
                [
                    SystemMessage(content=load_prompt("preview_v3.txt")),
                    HumanMessage(content=f"<ticket_message>\n{prompt_json}\n</ticket_message>"),
                ]
            )
        if not isinstance(output, _ModelReply):
            raise ValueError("Invalid preview response")
    except Exception as exc:
        logger.warning("Agent preview failed", extra={"error_type": type(exc).__name__})
        if tool_results or resources[0].title.casefold() == question.casefold():
            return _offline_answer(tool_results, resources)
        return PreviewResult(
            reply="I'm sorry, I couldn't verify an answer just now. Please try again shortly "
            "or contact support if this is urgent.",
            mode="offline",
        )
    mode: Literal["local_model", "hosted_model"] = (
        "local_model" if settings.llm_provider == "ollama" else "hosted_model"
    )
    used = set(output.evidence_ids)
    if not used or not used <= set(range(1, len(evidence) + 1)) or not output.reply.strip():
        return PreviewResult(reply=_NO_EVIDENCE, mode=mode)
    cited = [item for i, item in enumerate(resources, 1) if i in used]
    return PreviewResult(
        reply=output.reply,
        sources=[item.title for item in cited],
        citations=cited,
        tools_used=[tool for i, tool in enumerate(tool_results, len(resources) + 1) if i in used],
        mode=mode,
    )
