"""Answer draft test questions using private resources and fictional support records."""

import asyncio
import json
import re
from typing import Annotated, Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field, StringConstraints

from supportmesh.agents.visitor_context import GREETING, Conversation, conversation
from supportmesh.config import Settings
from supportmesh.kb.visitor_search import Citation, conflicting_windows
from supportmesh.llm import get_chat_model
from supportmesh.observability import get_logger
from supportmesh.prompts import load_prompt

logger = get_logger(__name__)

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Tone = Literal["friendly", "direct", "formal"]
PreviewTool = Literal[
    "lookup_order",
    "get_shipment_status",
    "gmail_search",
    "excel_inventory",
    "zendesk_ticket",
    "calendar_callback",
]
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
    tools: set[PreviewTool] = Field(default_factory=set)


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
    if "gmail_search" in draft.tools and words & {"gmail", "email", "emails", "inbox"}:
        results["gmail_search"] = (
            "The latest email for DEMO-1001 confirms the address correction before dispatch."
        )
    if "excel_inventory" in draft.tools and words & {
        "excel",
        "inventory",
        "stock",
        "availability",
    }:
        results["excel_inventory"] = (
            "The inventory sheet lists 12 Canvas Daypacks in stock for the item in DEMO-1001."
        )
    if "zendesk_ticket" in draft.tools and words & {"zendesk", "ticket", "case"}:
        results["zendesk_ticket"] = (
            "Ticket ZD-204 for DEMO-1001 is open with the shipping team for address verification."
        )
    if "calendar_callback" in draft.tools and words & {"calendar", "callback", "appointment"}:
        results["calendar_callback"] = (
            "The support callback for DEMO-1001 is scheduled for 23 December 2026 at 3 PM IST."
        )
    return results


def _unsupported(reply: str, prior: str, evidence: list[str], ctx: Conversation) -> str:
    text = reply.lower().strip()
    facts = " ".join(evidence).lower()
    if re.search(r"\[insert|https?://|@|(?:\d[ -]?){7}|\boption \d|we.ll (?:keep|send)", text):
        return "invented_contact_or_action"
    if text and text in prior.lower():
        return "repeated_reply"
    if re.search(
        r"\b(you (?:are eligible|qualify|will receive)|you're eligible|"
        r"i(?:'ll| will| have| can) (?:contact|escalate|issue|refund|"
        r"investigate|resend)|"
        r"we can (?:try|contact|investigate|ask)|"
        r"we (?:have|will) (?:issued?|refund|resend|escalate))\b",
        text,
    ):
        return "unsupported_action"
    if any(
        amount not in re.findall(r"₹\d+(?:,\d+)*", facts)
        for amount in re.findall(r"₹\d+(?:,\d+)*", text)
    ):
        return "unsupported_amount"
    if "policy-cancel" in ctx.documents:
        if "cancel" not in text or "cancel" not in facts:
            return "missing_cancellation"
        if re.search(r"\b(?:since|as|because|given that) your order (?:is|has|was)\b", text):
            return "unverified_order_status"
    if (
        "policy-shipping" in ctx.documents
        and "₹100" in facts
        and (
            "₹100" not in text
            or not re.search(r"(?:more than|over|beyond) (?:5|five) days", text)
            or "active" not in text
            or "one-time" not in text
        )
    ):
        return "incomplete_credit_conditions"
    if re.search(r"\b(?:according to (?:our |the )?evidence|evidence (?:id|[0-9]))", text):
        return "internal_reference"
    if ctx.delivery:
        if not ctx.documents and not ctx.advice and not ctx.order and "track" not in text:
            return "missing_tracking_question"
        if ctx.advice and not ctx.documents:
            for key in ("supervisor", "proof", "trace", "reshipment", "dispatch", "seller"):
                if key in ctx.advice.lower():
                    if key not in text and not (key == "reshipment" and "resend" in text):
                        return "missing_next_step"
                    break
        for claim in ("credit", "compensation", "refund", "cancellation", "replacement"):
            if claim in text and claim not in facts:
                return "unrelated_policy"
        if re.search(
            r"\b(will arrive|will be delivered|due to|caused by|guaranteed delivery)\b", text
        ):
            return "unsupported_delivery"
        if (
            ctx.advice
            and re.search(r"\b(provide|share|send|check)\b.{0,45}\btracking\b", text)
            and "tracking link" not in ctx.advice
        ):
            return "redundant_question"
    return ""


def _delay_fallback(question: str, tools: dict[PreviewTool, str], advice: str) -> PreviewResult:
    status = tools.get("get_shipment_status")
    if status:
        next_step = advice or "Ask Parcel Post for the last scan and a revised delivery estimate."
        return PreviewResult(
            reply=f"I'm sorry for the wait. {status} The tracking record doesn't show why "
            f"it's late or a new delivery date. {next_step}",
            tools_used=["get_shipment_status"],
            mode="offline",
        )
    if advice:
        return PreviewResult(reply=f"I'm sorry this is still unresolved. {advice}", mode="offline")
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


def _policy_text(policy: Citation) -> str:
    body = policy.excerpt.removeprefix(policy.title).strip()
    return re.sub(r"^#+[^\n]*\n", "", body).replace("**", "").replace("`", "").strip()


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
    *,
    context: Conversation | None = None,
    earlier_exchange: str = "",
) -> PreviewResult:
    """Keep visitor history separate from evidence and sample tools."""
    if GREETING.fullmatch(question):
        return PreviewResult(reply="Hi! How can I help you today?", mode="offline")
    ctx = context or conversation(question, [])
    prior = (
        json.dumps([t.model_dump() for t in ctx.history], ensure_ascii=False)
        if ctx.history
        else earlier_exchange
    )
    lookup = question
    if ctx.order and ctx.delivery:
        lookup += f" track {ctx.order}"
    tool_results = _sample_tools(draft, lookup)
    if conflicting_windows(resources):
        return PreviewResult(reply=_NO_EVIDENCE, mode="offline")
    delay = ctx.delivery
    guided = context is not None and delay and not ctx.documents
    advice = ctx.advice
    credit = "policy-shipping" in ctx.documents
    offline = settings.llm_provider == "fake" or settings.llm_model == "fake"
    verified_policy = None
    if credit:
        # A delay policy can establish conditions, never this order's eligibility.
        policies = [
            item
            for item in resources
            if re.search(r"\b(?:credit|compensation)\b", item.excerpt, re.I)
            and re.search(r"\b(?:late|delay(?:ed|s)?|overdue|delivery)\b", item.excerpt, re.I)
        ]
        if len(policies) == 1:
            policy = policies[0]
            terms = _policy_text(policy)
            lead = f"{advice} " if advice else ""
            verified_policy = PreviewResult(
                reply=f"{lead}I can't confirm eligibility for a specific order here.\n\n{terms}",
                sources=[policy.title],
                citations=[policy],
                mode="offline",
            )
    elif context and ctx.documents and resources:
        verified_policy = _offline_answer({}, resources)
        verified_policy.reply = _policy_text(resources[0])
        if advice:
            verified_policy.reply = f"{verified_policy.reply}\n\n{advice}"
    if delay and (not credit or advice):
        resources = [
            Citation(
                title="Delivery troubleshooting",
                excerpt=advice
                or (
                    "Ask the carrier for a revised delivery estimate."
                    if tool_results
                    else "I can't confirm the cause yet. What does the latest tracking "
                    "message say, and when was it posted?"
                ),
            ),
            *(
                item
                for item in resources
                if credit or not re.search(r"\b(credit|compensation)\b", item.excerpt, re.I)
            ),
        ]
    if guided:
        # Only the server-selected step and fresh tool results can supply operational advice.
        resources = resources[:1]
    if not (resources or tool_results):
        return PreviewResult(reply=_NO_EVIDENCE, mode="offline")

    def fallback() -> PreviewResult:
        if verified_policy:
            return verified_policy
        result = _delay_fallback(question, tool_results, advice)
        if result.reply in prior or any(result.reply == t.reply for t in ctx.history):
            return PreviewResult(
                reply="I'm sorry I couldn't verify anything new. Please ask the seller's "
                "support team to review your delivery history and the steps you've tried.",
                mode="offline",
            )
        return result

    if offline:
        if verified_policy:
            return verified_policy
        if delay:
            return fallback()
        return _offline_answer(tool_results, resources)

    evidence = [item.excerpt for item in resources] + list(tool_results.values())
    prompt_data = {
        "tone": draft.tone,
        "earlier_customer_reports": [turn.question for turn in ctx.history] or earlier_exchange,
        "current_question": question,
        "evidence": [{"id": i, "text": value} for i, value in enumerate(evidence, 1)],
    }
    mode: Literal["local_model", "hosted_model"] = (
        "local_model" if settings.llm_provider == "ollama" else "hosted_model"
    )
    timeout = min(settings.graph_node_timeout_seconds, 45.0)
    try:
        model = get_chat_model(
            settings=settings,
            timeout=timeout / 2 if settings.fallback_llm_provider else timeout,
            max_retries=0,
            max_tokens=512,
        )
        prompt_json = json.dumps(prompt_data, ensure_ascii=False).replace("<", r"\u003c")
        system = load_prompt("preview_delivery_v1.txt" if guided else "preview_v5.txt")
        if ctx.documents:
            system += "\n" + load_prompt("preview_policy_v1.txt")
        structured = model.with_structured_output(_ModelReply, method="json_schema")
        async with asyncio.timeout(timeout):
            for attempt in range(2):
                output = await structured.ainvoke(
                    [
                        SystemMessage(content=system),
                        HumanMessage(
                            content=f"<ticket_message>\n{prompt_json}\n</ticket_message>"
                        ),
                    ]
                )
                if not isinstance(output, _ModelReply):
                    raise ValueError("Invalid preview response")
                used = set(output.evidence_ids)
                if guided and used == {1}:
                    opening = re.split(r"(?<=[.!?])\s+", output.reply.strip(), maxsplit=1)[0]
                    opening = re.sub(r"^(?:hi(?: there)?|hello)[, ]+", "", opening, flags=re.I)
                    opening = opening[:1].upper() + opening[1:]
                    if not opening or re.search(
                        r"\?|\b(?:you should|please contact|i can|i.ll|we.ll|we will|"
                        r"due to|arrives?|will be)\b",
                        opening,
                        re.I,
                    ):
                        reason = "unsupported_opening"
                    else:
                        step = resources[0].excerpt
                        status = tool_results.get("get_shipment_status", "")
                        response = " ".join(part for part in (opening, status, step) if part)
                        reason = _unsupported(response, prior, evidence, ctx)
                        if not reason and len(response) <= 1500:
                            return PreviewResult(
                                reply=response,
                                mode=mode,
                                sources=[resources[0].title],
                                citations=resources,
                                tools_used=["get_shipment_status"] if status else [],
                            )
                        reason = reason or "excess_length"
                elif (
                    guided
                    or not used
                    or not used <= set(range(1, len(evidence) + 1))
                    or not output.reply.strip()
                ):
                    if not context or not delay:
                        break
                    reason = "missing_or_invalid_sources"
                else:
                    reason = _unsupported(
                        output.reply, prior, [evidence[i - 1] for i in used], ctx
                    )
                if not reason:
                    break
                logger.info("visitor_validation", extra={"reason": reason, "attempt": attempt + 1})
                if attempt:
                    return (
                        fallback()
                        if delay or verified_policy
                        else PreviewResult(reply=_NO_EVIDENCE, mode="offline")
                    )
                system += "\n" + load_prompt("preview_repair_v1.txt")
    except Exception as exc:
        logger.warning("Agent preview failed", extra={"error_type": type(exc).__name__})
        if verified_policy:
            return verified_policy
        if delay:
            return fallback()
        if tool_results or resources[0].title.casefold() == question.casefold():
            return _offline_answer(tool_results, resources)
        return PreviewResult(
            reply="I'm sorry, I couldn't verify an answer just now. Please try again shortly "
            "or contact support if this is urgent.",
            mode="offline",
        )
    used = set(output.evidence_ids)
    if not used or not used <= set(range(1, len(evidence) + 1)) or not output.reply.strip():
        logger.info("visitor_validation", extra={"reason": "missing_or_invalid_sources"})
        if context and (delay or verified_policy):
            return fallback()
        return PreviewResult(reply=_NO_EVIDENCE, mode=mode)
    cited = [item for i, item in enumerate(resources, 1) if i in used]
    return PreviewResult(
        reply=output.reply,
        sources=[item.title for item in cited],
        citations=cited,
        tools_used=[tool for i, tool in enumerate(tool_results, len(resources) + 1) if i in used],
        mode=mode,
    )
