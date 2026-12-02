"""Respond node: produces final grounded customer reply."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Coroutine
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from pydantic import ValidationError

from supportmesh.llm import FakeToolCallingChatModel
from supportmesh.observability import get_logger, log_node_trace
from supportmesh.prompts import load_prompt
from supportmesh.state import ExecutedAction, RespondOutput, TicketState

logger = get_logger(__name__)

_ESCALATION_REPLY = "Your ticket has been escalated to a human support specialist for review."


def _approved_action_reply(action: ExecutedAction) -> str:
    rupees, paise = divmod(action.amount_paise, 100)
    amount = f"₹{rupees:,}.{paise:02d}"
    if action.type == "issue_refund":
        reply = f"We issued a refund of {amount} for order {action.order_id}."
    elif action.type == "issue_credit":
        reply = f"We added {amount} in credit to your account."
    else:
        reply = f"We cancelled order {action.order_id}."
    if action.reference_id and action.type in {"issue_credit", "issue_refund"}:
        reply += f" Reference: {action.reference_id}."
    return reply


def default_respond_fake_responder(
    messages: list[BaseMessage],
    _bound_tools: list[dict[str, Any]],
) -> AIMessage:
    """Deterministic respond formatter for offline/CI runs when LLM_PROVIDER=fake."""
    human_msgs = [m for m in messages if isinstance(m, HumanMessage)]
    raw_text = str(human_msgs[-1].content) if human_msgs else "{}"
    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError:
        payload = {}

    outcome = payload.get("outcome") or "escalated"
    draft_reply = str(payload.get("draft_reply") or "").strip()

    if outcome == "escalated":
        reply = _ESCALATION_REPLY
    elif draft_reply:
        reply = draft_reply
    else:
        reply = "Thank you for contacting ShopNest support. Your request has been processed."

    out = RespondOutput(final_reply=reply)
    return AIMessage(
        content=out.model_dump_json(),
        usage_metadata={"input_tokens": 50, "output_tokens": 25, "total_tokens": 75},
    )


def _extract_tokens(raw_msg: Any) -> int:
    if raw_msg is None:
        return 0
    meta = getattr(raw_msg, "usage_metadata", None) or {}
    return int(meta.get("total_tokens", 0))


def make_respond_node(
    llm: BaseChatModel,
) -> Callable[[TicketState], Coroutine[Any, Any, dict[str, Any]]]:
    """Create the async respond LangGraph node."""
    effective_llm: BaseChatModel = llm
    if isinstance(llm, FakeToolCallingChatModel) and llm.responder is None:
        effective_llm = FakeToolCallingChatModel(
            responder=default_respond_fake_responder,
            model_name=llm.model_name,
        )

    system_prompt = load_prompt("respond_v1.txt")
    structured_llm = effective_llm.with_structured_output(RespondOutput, include_raw=True)

    async def respond_node(state: TicketState) -> dict[str, Any]:
        start = time.perf_counter()
        outcome = state.get("outcome") or "escalated"
        if outcome == "escalated":
            log_node_trace(
                logger,
                ticket_id=state["ticket_id"],
                node="respond",
                inputs={"outcome": outcome},
                outputs={"final_reply": _ESCALATION_REPLY},
                latency_ms=(time.perf_counter() - start) * 1000.0,
                tokens=0,
            )
            return {"final_reply": _ESCALATION_REPLY}

        resolution = state.get("resolution")
        if resolution is not None and resolution.needs_customer_reply:
            return {"final_reply": resolution.draft_reply, "awaiting_customer": True}

        actions = state.get("executed") or []
        if state.get("approval") == "approved" and actions and all(a.success for a in actions):
            return {"final_reply": " ".join(_approved_action_reply(action) for action in actions)}

        draft_reply = resolution.draft_reply if resolution is not None else ""
        executed = [action.model_dump() for action in actions]

        payload = json.dumps(
            {
                "outcome": outcome,
                "draft_reply": draft_reply,
                "executed": executed,
                "escalation_reason": state.get("escalation_reason"),
            }
        )
        messages: list[BaseMessage] = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=payload),
        ]

        tokens = 0
        final_reply: str | None = None
        for attempt in range(2):
            try:
                res = await structured_llm.ainvoke(messages)
                if isinstance(res, dict) and "parsed" in res:
                    final_reply = res["parsed"].final_reply
                    tokens += _extract_tokens(res.get("raw"))
                elif isinstance(res, RespondOutput):
                    final_reply = res.final_reply
                break
            except (ValidationError, ValueError, json.JSONDecodeError) as exc:
                if attempt == 0:
                    messages.append(
                        HumanMessage(content=f"Invalid RespondOutput JSON ({exc}). Fix and retry.")
                    )
            except Exception:
                break

        if not final_reply:
            final_reply = draft_reply or "Your request has been reviewed."

        latency_ms = (time.perf_counter() - start) * 1000.0
        log_node_trace(
            logger,
            ticket_id=state["ticket_id"],
            node="respond",
            inputs={"outcome": outcome},
            outputs={"final_reply": final_reply},
            latency_ms=latency_ms,
            tokens=tokens,
        )
        return {
            "final_reply": final_reply,
            "outcome": outcome,
            "total_tokens": state.get("total_tokens", 0) + tokens,
        }

    return respond_node
