"""Executor node: deterministic write-tool execution (NO LLM)."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Coroutine
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from supportmesh.observability import get_logger, log_node_trace
from supportmesh.policy import shipping_delay_credit_key
from supportmesh.state import ExecutedAction, TicketState
from supportmesh.tools.write_tools import cancel_order, issue_credit, issue_refund

logger = get_logger(__name__)


def make_executor_node(
    session: AsyncSession,
    *,
    session_lock: asyncio.Lock,
) -> Callable[[TicketState], Coroutine[Any, Any, dict[str, Any]]]:
    """Create the deterministic executor LangGraph node (no LLM calls)."""

    async def executor_node(state: TicketState) -> dict[str, Any]:
        start = time.perf_counter()
        resolution = state.get("resolution")
        actions = resolution.proposed_actions if resolution is not None else []
        executed: list[ExecutedAction] = list(state.get("executed") or [])
        error: str | None = None

        for idx, action in enumerate(actions):
            idem_key = f"{state['ticket_id']}:{idx}:{action.type}"
            try:
                async with session_lock:
                    if action.type == "issue_refund":
                        if not action.order_id:
                            raise ValueError("issue_refund requires order_id")
                        res = await issue_refund(
                            session,
                            order_id=action.order_id,
                            amount_paise=action.amount_paise,
                            reason=action.reason or "Approved refund",
                            idempotency_key=idem_key,
                        )
                    elif action.type == "issue_credit":
                        if not action.order_id:
                            raise ValueError("issue_credit requires order_id")
                        idem_key = shipping_delay_credit_key(action.order_id)
                        res = await issue_credit(
                            session,
                            customer_id=action.customer_id or state["customer_id"],
                            amount_paise=action.amount_paise,
                            reason=action.reason or "Shipping delay goodwill credit",
                            idempotency_key=idem_key,
                        )
                    elif action.type == "cancel_order":
                        if not action.order_id:
                            raise ValueError("cancel_order requires order_id")
                        res = await cancel_order(
                            session,
                            order_id=action.order_id,
                            idempotency_key=idem_key,
                        )
                    else:
                        raise ValueError(f"Unsupported action type: {action.type}")
            except Exception as exc:
                error = f"executor_failed: {exc}"
                break

            executed.append(
                ExecutedAction(
                    type=action.type,
                    order_id=action.order_id,
                    customer_id=action.customer_id or state["customer_id"],
                    amount_paise=action.amount_paise,
                    reference_id=res.reference_id,
                    idempotency_key=idem_key,
                    idempotent_replay=res.idempotent_replay,
                    success=res.success,
                    message=res.message,
                )
            )
            if not res.success:
                error = f"executor_write_failed: {res.message}"
                break

        latency_ms = (time.perf_counter() - start) * 1000.0
        outcome = "escalated" if error else "resolved"
        log_node_trace(
            logger,
            ticket_id=state["ticket_id"],
            node="executor",
            inputs={"num_actions": len(actions)},
            outputs={
                "executed": [e.model_dump() for e in executed],
                "outcome": outcome,
                "error": error,
            },
            latency_ms=latency_ms,
        )
        updates: dict[str, Any] = {
            "executed": executed,
            "outcome": outcome,
        }
        if error:
            updates["error"] = error
        return updates

    return executor_node
