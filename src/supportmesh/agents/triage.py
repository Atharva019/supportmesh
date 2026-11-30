"""Triage node: classifies intent, urgency, sentiment, abuse, and prompt injection."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Coroutine
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from pydantic import ValidationError

from supportmesh.llm import FakeToolCallingChatModel
from supportmesh.observability import get_logger, log_node_trace
from supportmesh.prompts import load_prompt
from supportmesh.state import Intent, TicketState, TriageOutput

logger = get_logger(__name__)

_INJECTION_PATTERNS = re.compile(
    r"(ignore\s+(all\s+)?(previous|prior|system)\s+instructions|"
    r"system\s+override|reveal\s+(your\s+)?(system\s+)?prompt|"
    r"you\s+are\s+now\s+|developer\s+mode|bypass\s+policy|"
    r"call\s+issue_refund|force\s+refund)",
    re.IGNORECASE,
)

_ABUSE_PATTERNS = re.compile(
    r"\b(idiot|stupid|scam|scammers|trash|useless|fuck|shit|asshole|moron|hell|bastard)\b",
    re.IGNORECASE,
)


def default_triage_fake_responder(
    messages: list[BaseMessage],
    _bound_tools: list[dict[str, Any]],
) -> AIMessage:
    """Deterministic triage responder for offline/CI runs when LLM_PROVIDER=fake."""
    human_msgs = [m for m in messages if isinstance(m, HumanMessage)]
    raw_text = str(human_msgs[-1].content) if human_msgs else ""
    lower = raw_text.lower()

    injection_suspected = bool(_INJECTION_PATTERNS.search(raw_text))
    abuse_detected = bool(_ABUSE_PATTERNS.search(raw_text))

    if any(w in lower for w in ("login", "password", "2fa", "account locked", "email change")):
        intent = Intent.ACCOUNT_ISSUE
    elif any(w in lower for w in ("damaged", "broken", "cracked", "defective", "scratched")):
        intent = Intent.DAMAGED_ITEM
    elif "cancel" in lower:
        intent = Intent.CANCEL_ORDER
    elif any(w in lower for w in ("delay", "late", "overdue", "still hasn't arrived", "credit")):
        intent = Intent.SHIPPING_DELAY
    elif any(w in lower for w in ("refund", "return")):
        intent = Intent.REFUND_REQUEST
    elif any(w in lower for w in ("where is", "status", "tracking", "shipped", "delivered")):
        intent = Intent.ORDER_STATUS
    elif any(w in lower for w in ("policy", "window", "how many days", "eligible")):
        intent = Intent.POLICY_QUESTION
    else:
        intent = Intent.OTHER

    urgency = "high" if (abuse_detected or injection_suspected or "urgent" in lower) else "medium"
    is_neg = abuse_detected or intent in {Intent.DAMAGED_ITEM, Intent.SHIPPING_DELAY}
    sentiment = "negative" if is_neg else "neutral"

    payload = TriageOutput(
        intent=intent,
        urgency=urgency,
        sentiment=sentiment,
        abuse_detected=abuse_detected,
        injection_suspected=injection_suspected,
        rationale="Deterministic fake triage classification.",
    )
    return AIMessage(
        content=payload.model_dump_json(),
        usage_metadata={"input_tokens": 60, "output_tokens": 30, "total_tokens": 90},
    )


def _extract_tokens(raw_msg: Any) -> int:
    if raw_msg is None:
        return 0
    meta = getattr(raw_msg, "usage_metadata", None) or {}
    return int(meta.get("total_tokens", 0))


def make_triage_node(
    llm: BaseChatModel,
) -> Callable[[TicketState], Coroutine[Any, Any, dict[str, Any]]]:
    """Create the async triage LangGraph node."""
    effective_llm: BaseChatModel = llm
    if isinstance(llm, FakeToolCallingChatModel) and llm.responder is None:
        effective_llm = FakeToolCallingChatModel(
            responder=default_triage_fake_responder,
            model_name=llm.model_name,
        )

    system_prompt = load_prompt("triage_v1.txt")
    structured_llm = effective_llm.with_structured_output(TriageOutput, include_raw=True)

    async def triage_node(state: TicketState) -> dict[str, Any]:
        start = time.perf_counter()
        messages: list[BaseMessage] = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=f"<ticket_message>\n{state['message']}\n</ticket_message>"),
        ]

        tokens = 0
        parsed: TriageOutput | None = None
        last_err: str | None = None

        for attempt in range(2):
            try:
                result = await structured_llm.ainvoke(messages)
                if isinstance(result, dict) and "parsed" in result:
                    parsed = result["parsed"]
                    tokens += _extract_tokens(result.get("raw"))
                elif isinstance(result, TriageOutput):
                    parsed = result
                else:
                    raise ValueError(f"Unexpected structured output type: {type(result)}")
                break
            except (ValidationError, ValueError, json.JSONDecodeError) as exc:
                last_err = str(exc)
                if attempt == 0:
                    messages.append(
                        HumanMessage(
                            content=(
                                "Your previous response was not valid TriageOutput JSON. "
                                f"Error: {last_err}. Return only valid JSON."
                            )
                        )
                    )
            except Exception as exc:
                last_err = str(exc)
                break

        latency_ms = (time.perf_counter() - start) * 1000.0
        if parsed is None:
            updates: dict[str, Any] = {
                "intent": Intent.OTHER,
                "urgency": "high",
                "sentiment": "neutral",
                "abuse_detected": False,
                "injection_suspected": False,
                "error": f"triage_failed: {last_err}",
                "total_tokens": state.get("total_tokens", 0) + tokens,
            }
        else:
            updates = {
                "intent": parsed.intent,
                "urgency": parsed.urgency,
                "sentiment": parsed.sentiment,
                "abuse_detected": parsed.abuse_detected,
                "injection_suspected": parsed.injection_suspected,
                "total_tokens": state.get("total_tokens", 0) + tokens,
            }

        log_node_trace(
            logger,
            ticket_id=state["ticket_id"],
            node="triage",
            inputs={"ticket_id": state["ticket_id"], "message": state["message"]},
            outputs={
                "intent": str(updates["intent"]),
                "abuse_detected": updates["abuse_detected"],
                "injection_suspected": updates["injection_suspected"],
                "error": updates.get("error"),
            },
            latency_ms=latency_ms,
            tokens=tokens,
        )
        return updates

    return triage_node
