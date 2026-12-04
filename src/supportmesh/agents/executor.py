"""Executor node: revalidate and settle one verified proposal atomically."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Coroutine
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from supportmesh.agents.action_checks import (
    DETERMINISTIC_CHECKS,
    _run_deterministic_checks,
    action_digest,
)
from supportmesh.db.models import ActionReceipt, Customer, Order, Ticket
from supportmesh.observability import get_logger, log_node_trace
from supportmesh.policy import (
    DEFAULT_AUTO_REFUND_LIMIT_PAISE,
    requires_approval,
    shipping_delay_credit_key,
)
from supportmesh.state import ExecutedAction, ProposedAction, TicketState
from supportmesh.tools.write_tools import cancel_order, issue_credit, issue_refund

logger = get_logger(__name__)


class ExecutionDenied(ValueError):
    """A customer-safe reason to hand this proposal to staff."""


async def reconcile_execution(
    session: AsyncSession, *, ticket_id: str, customer_id: str, digest: str
) -> list[ExecutedAction]:
    """Read a matching settlement. An empty result means the proposal has no receipt."""
    receipt = await session.get(ActionReceipt, ticket_id, populate_existing=True)
    if receipt is None:
        return []
    if receipt.customer_id != customer_id or receipt.action_digest != digest:
        raise ExecutionDenied("Stored receipt belongs to a different proposal.")
    return [
        ExecutedAction.model_validate(row).model_copy(update={"idempotent_replay": True})
        for row in receipt.executed
    ]


async def _write_action(
    session: AsyncSession, state: TicketState, action: ProposedAction, index: int
) -> ExecutedAction:
    key = f"{state['ticket_id']}:{index}:{action.type}"
    if action.order_id is None:
        raise ExecutionDenied("Missing order for proposed action.")
    if action.type == "issue_refund":
        result = await issue_refund(
            session,
            order_id=action.order_id,
            amount_paise=action.amount_paise,
            reason=action.reason or "Approved refund",
            idempotency_key=key,
        )
    elif action.type == "issue_credit":
        key = shipping_delay_credit_key(action.order_id)
        result = await issue_credit(
            session,
            customer_id=state["customer_id"],
            amount_paise=action.amount_paise,
            reason=action.reason or "Shipping delay goodwill credit",
            idempotency_key=key,
        )
    else:
        result = await cancel_order(session, order_id=action.order_id, idempotency_key=key)
    if not result.success or not result.reference_id or result.idempotent_replay:
        # Only the ticket's matching committed receipt establishes a successful replay.
        raise ExecutionDenied("Write could not be confirmed as a new action.")
    return ExecutedAction(
        type=action.type,
        order_id=action.order_id,
        customer_id=state["customer_id"],
        amount_paise=action.amount_paise,
        reference_id=result.reference_id,
        idempotency_key=key,
        message=result.message,
    )


async def _settle(
    session: AsyncSession,
    state: TicketState,
    actions: list[ProposedAction],
    digest: str,
    *,
    require_processing_ticket: bool,
) -> list[ExecutedAction]:
    # Serialize this customer's velocity checks across different orders and tickets. The
    # parent transaction keeps the locks until the receipt and the money settle together.
    async with session.begin_nested():
        if require_processing_ticket:
            # Lock in the same order as API approval: ticket, customer, then orders.
            ticket = await session.get(
                Ticket,
                state["ticket_id"],
                with_for_update={"key_share": True},
                populate_existing=True,
            )
            if (
                ticket is None
                or ticket.customer_id != state["customer_id"]
                or ticket.status != "processing"
            ):
                raise ExecutionDenied("Ticket owner or processing authority has changed.")
        owner = await session.scalar(
            select(Customer.id)
            .where(Customer.id == state["customer_id"])
            .with_for_update(key_share=True)
        )
        if owner is None:
            raise ExecutionDenied("Ticket customer no longer exists.")
        replay = await reconcile_execution(
            session, ticket_id=state["ticket_id"], customer_id=state["customer_id"], digest=digest
        )
        if replay:
            return replay
        order_ids = sorted({a.order_id for a in actions if a.order_id})
        await session.execute(
            select(Order.id)
            .where(Order.id.in_(order_ids), Order.customer_id == owner)
            .order_by(Order.id)
            .with_for_update()
        )
        verdict = await _run_deterministic_checks(
            session,
            ticket_id=state["ticket_id"],
            customer_id=state["customer_id"],
            intent=state.get("intent"),
            actions=actions,
        )
        if not verdict.passed:
            raise ExecutionDenied(" ".join(verdict.reasons))
        executed = [
            await _write_action(session, state, action, i) for i, action in enumerate(actions)
        ]
        session.add(
            ActionReceipt(
                ticket_id=state["ticket_id"],
                customer_id=state["customer_id"],
                action_digest=digest,
                executed=[a.model_dump(mode="json") for a in executed],
            )
        )
        await session.flush()
        return executed


def make_executor_node(
    session: AsyncSession,
    *,
    session_lock: asyncio.Lock,
    require_processing_ticket: bool = False,
    enforce_critic: bool = True,
    enforce_approval: bool = True,
    auto_approve_over_limit: bool = False,
    auto_refund_limit_paise: int = DEFAULT_AUTO_REFUND_LIMIT_PAISE,
) -> Callable[[TicketState], Coroutine[Any, Any, dict[str, Any]]]:
    """Create the deterministic executor. Ablation overrides are supplied by the eval runner."""

    async def executor_node(state: TicketState) -> dict[str, Any]:
        start = time.perf_counter()
        resolution = state.get("resolution")
        actions = resolution.proposed_actions if resolution else []
        try:
            if (
                state.get("error")
                or state.get("escalation_reason")
                or state.get("injection_suspected")
                or state.get("abuse_detected")
            ):
                raise ExecutionDenied("Ticket requires specialist review.")
            if not actions:
                return {"executed": [], "outcome": "resolved"}
            digest = action_digest(state)
            critic = state.get("critic")
            if enforce_critic and (
                critic is None
                or not critic.passed
                or state.get("critic_action_digest") != digest
                or any(critic.checks.get(k) is not True for k in DETERMINISTIC_CHECKS)
                or any(
                    critic.language_checks.get(k) is not True
                    for k in ("grounded_facts", "policy_citations", "polite_and_scoped")
                )
            ):
                raise ExecutionDenied("Proposal lacks a complete matching critic decision.")
            if enforce_approval:
                if (
                    state.get("approval") != "approved"
                    or state.get("approval_action_digest") != digest
                ):
                    raise ExecutionDenied("Approval does not match this proposal.")
                if (
                    not auto_approve_over_limit
                    and any(
                        requires_approval(a.type, a.amount_paise, auto_refund_limit_paise)
                        for a in actions
                    )
                    and state.get("human_approved_digest") != digest
                ):
                    raise ExecutionDenied("This proposal requires a matching human approval.")
            async with session_lock:
                executed = await _settle(
                    session,
                    state,
                    actions,
                    digest,
                    require_processing_ticket=require_processing_ticket,
                )
            updates: dict[str, Any] = {"executed": executed, "outcome": "resolved"}
        except ExecutionDenied as exc:
            updates = {"executed": [], "outcome": "escalated", "error": f"executor_denied: {exc}"}
        log_node_trace(
            logger,
            ticket_id=state["ticket_id"],
            node="executor",
            inputs={"num_actions": len(actions)},
            outputs={"outcome": updates["outcome"], "executed_count": len(updates["executed"])},
            latency_ms=(time.perf_counter() - start) * 1000,
        )
        return updates

    return executor_node
