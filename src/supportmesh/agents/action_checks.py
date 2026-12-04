"""Deterministic action authorization shared by the critic and transactional executor."""

import hashlib
import json
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from supportmesh.db.models import Credit, Order, Refund
from supportmesh.policy import (
    GOODWILL_CREDIT_PAISE,
    OrderSnapshot,
    check_cancel_eligibility,
    check_refund_eligibility,
    check_shipping_delay_credit,
    shipping_delay_credit_key,
)
from supportmesh.state import CriticVerdict, Intent, ProposedAction, TicketState


def action_digest(state: TicketState) -> str:
    """Bind each decision to the ordered, fully typed proposal and its owner."""
    resolution = state.get("resolution")
    if resolution is None:
        raise ValueError("Missing proposal")
    payload = [
        state["ticket_id"],
        state["customer_id"],
        state["intent"],
        [a.model_dump(mode="json") for a in resolution.proposed_actions],
    ]
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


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


DETERMINISTIC_CHECKS = (
    "order_belongs_to_customer",
    "action_allowed_for_intent",
    "refund_amount_valid",
    "window_satisfied",
    "item_refundable",
    "velocity_under_limit",
    "idempotency_key_unused",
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
    checks: dict[str, bool] = dict.fromkeys(DETERMINISTIC_CHECKS, True)
    reasons: list[str] = []

    if not actions:
        return CriticVerdict(passed=True, reasons=[], checks=checks)

    allowed_for_intent = _ALLOWED_ACTIONS_BY_INTENT.get(intent or Intent.OTHER, frozenset())
    now = datetime.now(UTC)
    modified_orders: set[str] = set()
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
        if action.customer_id not in {None, customer_id}:
            checks["order_belongs_to_customer"] = False
            reasons.append("Action customer does not match the ticket owner.")
        if action.order_id in modified_orders:
            checks["idempotency_key_unused"] = False
            reasons.append("Duplicate action for the same order.")
        if action.order_id:
            modified_orders.add(action.order_id)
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
        elif action.type == "cancel_order" and action.amount_paise != 0:
            checks["refund_amount_valid"] = False
            reasons.append("Cancellation has no monetary amount.")
        elif action.type == "issue_credit":
            if action.amount_paise != GOODWILL_CREDIT_PAISE:
                checks["refund_amount_valid"] = False
                reasons.append("A shipping-delay credit must use the policy amount.")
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
                    .execution_options(populate_existing=True)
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
                    is_damaged=action.is_damaged or intent == Intent.DAMAGED_ITEM,
                    recent_refund_count_30d=recent_refunds,
                    now=now,
                )
                if decision.allowed:
                    recent_refunds += 1
                else:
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
