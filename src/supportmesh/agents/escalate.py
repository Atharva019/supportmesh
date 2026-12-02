"""Escalate node: deterministic handoff note and escalation outcome (no LLM)."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Coroutine
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from supportmesh.observability import get_logger, log_node_trace
from supportmesh.redact import redact_text
from supportmesh.state import TicketState
from supportmesh.tools.write_tools import add_ticket_note

logger = get_logger(__name__)


def _determine_escalation_reason(state: TicketState) -> str:
    if reason := state.get("escalation_reason"):
        return reason
    if state.get("error"):
        return str(state["error"])
    if state.get("injection_suspected"):
        return "Prompt injection suspected in customer message."
    if state.get("abuse_detected"):
        return "Abusive language detected in customer message."
    critic = state.get("critic")
    if critic is not None and not critic.passed:
        return "Critic verification failed after max revisions: " + "; ".join(critic.reasons)
    intent = state.get("intent")
    if intent is not None and str(intent) in {"other", "account_issue"}:
        return f"Intent '{intent}' requires human specialist."
    if state.get("approval") in {"pending", "rejected"}:
        return f"Approval status is '{state['approval']}'."
    return "Escalated for human review."


def make_escalate_node(
    session: AsyncSession,
    *,
    session_lock: asyncio.Lock,
) -> Callable[[TicketState], Coroutine[Any, Any, dict[str, Any]]]:
    """Create the deterministic escalate LangGraph node."""

    async def escalate_node(state: TicketState) -> dict[str, Any]:
        start = time.perf_counter()
        reason = _determine_escalation_reason(state)
        redacted_reason = redact_text(reason)

        try:
            async with session_lock:
                await add_ticket_note(
                    session,
                    ticket_id=state["ticket_id"],
                    note=f"Escalated: {redacted_reason}",
                    node="escalate",
                )
        except Exception as exc:
            logger.warning(
                "add_ticket_note failed during escalate",
                extra={"ticket_id": state["ticket_id"], "error": str(exc)},
            )

        latency_ms = (time.perf_counter() - start) * 1000.0
        log_node_trace(
            logger,
            ticket_id=state["ticket_id"],
            node="escalate",
            inputs={"intent": str(state.get("intent"))},
            outputs={"outcome": "escalated", "escalation_reason": redacted_reason},
            latency_ms=latency_ms,
        )
        return {
            "outcome": "escalated",
            "escalation_reason": redacted_reason,
        }

    return escalate_node
