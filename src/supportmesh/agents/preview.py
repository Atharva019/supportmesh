"""Answer draft test questions using private resources and fictional order data."""

import asyncio
import json
import re
from typing import Annotated, Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field, StringConstraints

from supportmesh.config import Settings
from supportmesh.llm import get_chat_model
from supportmesh.prompts import load_prompt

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
    mode: Literal["local_model", "offline"]


class _ModelReply(BaseModel):
    reply: str = Field(min_length=1, max_length=1500)
    evidence_ids: list[int] = Field(max_length=6)


def _keywords(text: str) -> set[str]:
    return set(_WORD.findall(text.casefold())) - _COMMON_WORDS


def _resource_score(resource: Resource, question: str) -> int:
    if resource.question.casefold() == question.casefold():
        return 100
    return len(_keywords(resource.question) & _keywords(question))


def _sample_tools(draft: DraftContent, question: str) -> dict[PreviewTool, str]:
    if not _DEMO_ID.search(question):
        return {}
    words = _keywords(question)
    results: dict[PreviewTool, str] = {}
    if "lookup_order" in draft.tools and words & {"order", "items", "placed", "total"}:
        results["lookup_order"] = "Order DEMO-1001 contains one Canvas Daypack and has shipped."
    if "get_shipment_status" in draft.tools and words & {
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


async def answer_preview(draft: DraftContent, question: str, settings: Settings) -> PreviewResult:
    """Use saved evidence only, with local Ollama or the offline preview engine."""
    ranked = sorted(
        draft.resources, key=lambda item: _resource_score(item, question), reverse=True
    )
    tool_results = _sample_tools(draft, question)
    use_ollama = (
        settings.llm_provider.strip().lower() == "ollama" and settings.llm_model.lower() != "fake"
    )
    if not use_ollama:
        if tool_results:
            return PreviewResult(
                reply=" ".join(tool_results.values()),
                tools_used=list(tool_results),
                mode="offline",
            )
        if ranked and _resource_score(ranked[0], question) > 0:
            return PreviewResult(
                reply=ranked[0].answer, sources=[ranked[0].question], mode="offline"
            )
        return PreviewResult(reply=_NO_EVIDENCE, mode="offline")

    relevant = [item for item in ranked if _resource_score(item, question) > 0]
    resources = (relevant if tool_results else relevant or ranked)[:4]
    evidence = [(item.question, item.answer) for item in resources] + list(tool_results.items())
    prompt_data = {
        "agent_name": draft.agent_name,
        "tone": draft.tone,
        "customer_question": question,
        "evidence": [
            {"id": index, "label": label, "text": value}
            for index, (label, value) in enumerate(evidence, 1)
        ],
    }
    timeout = min(settings.graph_node_timeout_seconds, 45.0)
    model = get_chat_model(settings=settings, fallback_provider="", timeout=timeout, max_retries=0)
    prompt_json = json.dumps(prompt_data, ensure_ascii=False).replace("<", r"\u003c")
    async with asyncio.timeout(timeout):
        output = await model.with_structured_output(_ModelReply, method="json_schema").ainvoke(
            [
                SystemMessage(content=load_prompt("preview_v1.txt")),
                HumanMessage(content=f"<ticket_message>\n{prompt_json}\n</ticket_message>"),
            ]
        )
    if not isinstance(output, _ModelReply):
        raise ValueError("Invalid preview response")
    used = set(output.evidence_ids)
    if not used or not used <= set(range(1, len(evidence) + 1)) or not output.reply.strip():
        return PreviewResult(reply=_NO_EVIDENCE, mode="local_model")
    return PreviewResult(
        reply=output.reply,
        sources=[item.question for index, item in enumerate(resources, 1) if index in used],
        tools_used=list(tool_results),
        mode="local_model",
    )
