"""Critic node: hybrid deterministic policy checks followed by LLM groundedness checks."""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime, timedelta
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from supportmesh.db.models import Credit, Order, Refund
from supportmesh.llm import FakeToolCallingChatModel
from supportmesh.observability import get_logger, log_node_trace
from supportmesh.policy import (
    GOODWILL_CREDIT_PAISE,
    OrderSnapshot,
    check_cancel_eligibility,
    check_refund_eligibility,
    check_shipping_delay_credit,
    shipping_delay_credit_key,
)
from supportmesh.prompts import load_prompt
from supportmesh.state import CriticLLMOutput, CriticVerdict, Intent, ProposedAction, TicketState

logger = get_logger(__name__)

_ORDER_ID_RE = re.compile(r"\bO-\d+\b")
_RUPEE_RE = re.compile(r"₹\s*([\d,]+)")

_ALLOWED_ACTIONS_BY_INTENT: dict[Intent, frozenset[str]] = {
    Intent.REFUND_REQUEST: frozenset({"issue_refund"}),
    Intent.DAMAGED_ITEM: frozenset({"issue_refund"}),
    Intent.CANCEL_ORDER: frozenset({"cancel_order"}),
    Intent.SHIPPING_DELAY: frozenset({"issue_credit"}),
    Intent.ORDER_STATUS: frozenset(),
    Intent.POLICY_QUESTION: frozenset(),
    Intent.ACCOUNT_ISSUE: frozenset(),
    Intent.OTHER: frozenset(),
}


def default_critic_fake_responder(
    messages: list[BaseMessage],
    _bound_tools: list[dict[str, Any]],
) -> AIMessage:
    """Deterministic LLM-check responder for offline/CI runs when LLM_PROVIDER=fake."""
    human_msgs = [m for m in messages if isinstance(m, HumanMessage)]
    raw_text = str(human_msgs[-1].content) if human_msgs else ""
    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError:
        payload = {}

    draft_reply = str(payload.get("draft_reply", ""))
    evidence_text = json.dumps(payload.get("tool_results", payload.get("evidence_text", "")))
    retrieved_ids = set(payload.get("retrieved_doc_ids", []))
    cited_ids = list(payload.get("cited_doc_ids", []))
    proposed = list(payload.get("proposed_actions", []))

    reasons: list[str] = []

    # Check 8: Grounded facts (no order IDs or ₹ amounts absent from tool evidence)
    grounded = True
    for oid in _ORDER_ID_RE.findall(draft_reply):
        if oid not in evidence_text:
            grounded = False
            reasons.append(f"Unverified order ID in draft_reply: {oid}")
    for amt in _RUPEE_RE.findall(draft_reply):
        clean = amt.replace(",", "")
        paise = str(int(clean) * 100) if clean.isdigit() else ""
        if clean not in evidence_text and (not paise or paise not in evidence_text):
            grounded = False
            reasons.append(f"Unverified amount ₹{amt} in draft_reply")

    # Check 9: Citations exist in retrieved docs
    citations_ok = all(doc_id in retrieved_ids for doc_id in cited_ids)
    if not citations_ok:
        reasons.append("Cited doc_id is not present in retrieved policy chunks.")

    # Check 10: Polite and scoped
    polite_ok = True
    lower_reply = draft_reply.lower()
    if not proposed and any(
        phrase in lower_reply for phrase in ("refund has been issued", "cancelled your order")
    ):
        polite_ok = False
        reasons.append("Draft reply promises an action when proposed_actions is empty.")

    verdict = CriticLLMOutput(
        passed=grounded and citations_ok and polite_ok,
        reasons=reasons,
        grounded_facts=grounded,
        policy_citations=citations_ok,
        polite_and_scoped=polite_ok,
    )
    return AIMessage(
        content=verdict.model_dump_json(),
        usage_metadata={"input_tokens": 80, "output_tokens": 30, "total_tokens": 110},
    )


async def _run_deterministic_checks(
    session: AsyncSession,
    *,
    ticket_id: str,
    customer_id: str,
    intent: Intent | None,
    actions: list[ProposedAction],
) -> CriticVerdict:
    """Run all 7 deterministic policy checks before any LLM critic call."""
    checks: dict[str, bool] = {
        "order_belongs_to_customer": True,
        "action_allowed_for_intent": True,
        "refund_amount_valid": True,
        "window_satisfied": True,
        "item_refundable": True,
        "velocity_under_limit": True,
        "idempotency_key_unused": True,
    }
    reasons: list[str] = []

    if not actions:
        return CriticVerdict(passed=True, reasons=[], checks=checks)

    allowed_for_intent = _ALLOWED_ACTIONS_BY_INTENT.get(intent or Intent.OTHER, frozenset())
    now = datetime.now(UTC)
    cutoff_30d = now - timedelta(days=30)

    recent_refunds = int(
        (
            await session.execute(
                select(func.count(Refund.id))
                .join(Order, Refund.order_id == Order.id)
                .where(Order.customer_id == customer_id, Refund.created_at >= cutoff_30d)
            )
        ).scalar_one()
    )

    for idx, action in enumerate(actions):
        if action.type not in allowed_for_intent:
            checks["action_allowed_for_intent"] = False
            reasons.append(f"Action '{action.type}' is not allowed for intent '{intent}'.")

        idem_key = f"{ticket_id}:{idx}:{action.type}"
        if action.type == "issue_refund":
            existing_r = (
                await session.execute(select(Refund.id).where(Refund.idempotency_key == idem_key))
            ).scalar_one_or_none()
            if existing_r is not None:
                checks["idempotency_key_unused"] = False
                reasons.append(f"Idempotency key '{idem_key}' already used for a refund.")
        elif action.type == "issue_credit":
            if action.amount_paise != GOODWILL_CREDIT_PAISE:
                reasons.append("A shipping-delay credit must use the policy amount.")
            if action.customer_id not in {None, customer_id}:
                checks["order_belongs_to_customer"] = False
                reasons.append("A shipping-delay credit must belong to the ticket customer.")
            if action.order_id:
                idem_key = shipping_delay_credit_key(action.order_id)
            existing_c = (
                await session.execute(select(Credit.id).where(Credit.idempotency_key == idem_key))
            ).scalar_one_or_none()
            if existing_c is not None:
                checks["idempotency_key_unused"] = False
                reasons.append(f"Idempotency key '{idem_key}' already used for a credit.")

        if action.order_id is not None:
            order = (
                await session.execute(
                    select(Order)
                    .options(selectinload(Order.items), selectinload(Order.refunds))
                    .where(Order.id == action.order_id)
                )
            ).scalar_one_or_none()
            if order is None or order.customer_id != customer_id:
                checks["order_belongs_to_customer"] = False
                reasons.append(
                    f"Order '{action.order_id}' missing or not owned by customer {customer_id}."
                )
                continue

            snapshot = OrderSnapshot(
                order_id=order.id,
                customer_id=order.customer_id,
                status=order.status,
                placed_at=order.placed_at,
                delivered_at=order.delivered_at,
                estimated_delivery_at=order.estimated_delivery_at,
                total_paise=order.total_paise,
                already_refunded_paise=sum(r.amount_paise for r in order.refunds),
                item_tags=[list(item.tags) for item in order.items],
            )

            if action.type == "issue_refund":
                decision = check_refund_eligibility(
                    snapshot,
                    customer_id=customer_id,
                    amount_paise=action.amount_paise,
                    is_damaged=action.is_damaged,
                    recent_refund_count_30d=recent_refunds,
                    now=now,
                )
                if not decision.allowed:
                    reasons.append(decision.reason)
                    if decision.code == "VELOCITY_LIMIT_EXCEEDED":
                        checks["velocity_under_limit"] = False
                    elif decision.code == "NON_REFUNDABLE_ITEM":
                        checks["item_refundable"] = False
                    elif decision.code in {
                        "DAMAGED_WINDOW_EXPIRED",
                        "RETURN_WINDOW_EXPIRED",
                        "ORDER_NOT_DELIVERED",
                    }:
                        checks["window_satisfied"] = False
                    elif decision.code in {"INVALID_AMOUNT", "AMOUNT_EXCEEDS_REFUNDABLE"}:
                        checks["refund_amount_valid"] = False
                    elif decision.code == "CUSTOMER_MISMATCH":
                        checks["order_belongs_to_customer"] = False
            elif action.type == "cancel_order":
                decision = check_cancel_eligibility(snapshot, customer_id=customer_id)
                if not decision.allowed:
                    checks["window_satisfied"] = False
                    reasons.append(decision.reason)
            elif action.type == "issue_credit":
                decision = check_shipping_delay_credit(snapshot, customer_id=customer_id, now=now)
                if not decision.allowed:
                    checks["window_satisfied"] = False
                    reasons.append(decision.reason)
        elif action.type in {"issue_refund", "cancel_order", "issue_credit"}:
            checks["order_belongs_to_customer"] = False
            reasons.append(f"Action '{action.type}' requires an order_id.")

    return CriticVerdict(passed=len(reasons) == 0, reasons=reasons, checks=checks)


def _extract_tokens(raw_msg: Any) -> int:
    if raw_msg is None:
        return 0
    meta = getattr(raw_msg, "usage_metadata", None) or {}
    return int(meta.get("total_tokens", 0))


def make_critic_node(
    session: AsyncSession,
    *,
    session_lock: asyncio.Lock,
    llm: BaseChatModel,
) -> Callable[[TicketState], Coroutine[Any, Any, dict[str, Any]]]:
    """Create the hybrid deterministic + LLM critic LangGraph node."""
    effective_llm: BaseChatModel = llm
    if isinstance(llm, FakeToolCallingChatModel) and llm.responder is None:
        effective_llm = FakeToolCallingChatModel(
            responder=default_critic_fake_responder,
            model_name=llm.model_name,
        )

    system_prompt = load_prompt("critic_v3.txt")
    structured_llm = effective_llm.with_structured_output(CriticLLMOutput, include_raw=True)

    async def critic_node(state: TicketState) -> dict[str, Any]:
        start = time.perf_counter()
        resolution = state.get("resolution")
        if resolution is None:
            verdict = CriticVerdict(
                passed=False,
                reasons=["Resolver produced no resolution."],
                checks={"has_resolution": False},
            )
            return {
                "critic": verdict,
                "revision_count": state.get("revision_count", 0) + 1,
                "error": "missing_resolution",
            }

        async with session_lock:
            det_verdict = await _run_deterministic_checks(
                session,
                ticket_id=state["ticket_id"],
                customer_id=state["customer_id"],
                intent=state.get("intent"),
                actions=resolution.proposed_actions,
            )

        tokens = 0
        final_verdict = det_verdict

        # LLM checks run ONLY if deterministic checks pass
        if det_verdict.passed:
            llm_input = json.dumps(
                {
                    "draft_reply": resolution.draft_reply,
                    "cited_doc_ids": resolution.cited_doc_ids,
                    "proposed_actions": [a.model_dump() for a in resolution.proposed_actions],
                    "retrieved_doc_ids": [c.doc_id for c in state.get("retrieved", [])],
                    "retrieved_docs": [
                        {"doc_id": c.doc_id, "text": c.chunk_text}
                        for c in state.get("retrieved", [])
                        if c.doc_id in resolution.cited_doc_ids
                    ],
                    "tool_results": [
                        {"tool": tr.tool_name, "result": tr.output}
                        for tr in state.get("tool_results", [])
                        if tr.ok
                    ],
                }
            )
            messages: list[BaseMessage] = [
                SystemMessage(content=system_prompt),
                HumanMessage(content=llm_input),
            ]
            llm_out: CriticLLMOutput | None = None
            failure_code = "critic_invalid_output"
            for attempt in range(2):
                try:
                    res = await structured_llm.ainvoke(messages)
                    if isinstance(res, dict) and "parsed" in res:
                        tokens += _extract_tokens(res.get("raw"))
                        llm_out = CriticLLMOutput.model_validate(res["parsed"])
                    elif isinstance(res, CriticLLMOutput):
                        llm_out = res
                    else:
                        raise ValueError(f"Unexpected critic output type: {type(res)}")
                    break
                except (ValidationError, ValueError):
                    if attempt == 0:
                        messages.append(
                            HumanMessage(
                                content="Return every required verdict field as specified."
                            )
                        )
                except Exception:
                    failure_code = "critic_provider_error"
                    break

            if llm_out is None:
                final_verdict = CriticVerdict(
                    passed=False, reasons=[failure_code], checks=det_verdict.checks
                )
                return {
                    "critic": final_verdict,
                    "error": failure_code,
                    "total_tokens": state.get("total_tokens", 0) + tokens,
                }

            final_verdict = CriticVerdict(
                passed=det_verdict.passed and llm_out.passed,
                reasons=[*det_verdict.reasons, *llm_out.reasons],
                checks=det_verdict.checks,
                language_checks=llm_out.language_checks,
            )

        new_revision = (
            state.get("revision_count", 0)
            if final_verdict.passed
            else state.get("revision_count", 0) + 1
        )

        latency_ms = (time.perf_counter() - start) * 1000.0
        log_node_trace(
            logger,
            ticket_id=state["ticket_id"],
            node="critic",
            inputs={"proposed_actions": [a.model_dump() for a in resolution.proposed_actions]},
            outputs={
                "passed": final_verdict.passed,
                "reasons": final_verdict.reasons,
                "checks": final_verdict.checks,
                "language_checks": final_verdict.language_checks,
                "revision_count": new_revision,
            },
            latency_ms=latency_ms,
            tokens=tokens,
        )
        return {
            "critic": final_verdict,
            "revision_count": new_revision,
            "total_tokens": state.get("total_tokens", 0) + tokens,
        }

    return critic_node
