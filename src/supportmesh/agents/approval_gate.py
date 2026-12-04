"""Approval gate node: deterministic check for whether actions need human approval."""

from __future__ import annotations

import time
from collections.abc import Callable, Coroutine
from typing import Any

from supportmesh.agents.action_checks import action_digest
from supportmesh.observability import get_logger, log_node_trace
from supportmesh.policy import DEFAULT_AUTO_REFUND_LIMIT_PAISE, requires_approval
from supportmesh.state import TicketState

logger = get_logger(__name__)


def make_approval_gate_node(
    *,
    auto_approve_over_limit: bool = True,
    auto_refund_limit_paise: int = DEFAULT_AUTO_REFUND_LIMIT_PAISE,
) -> Callable[[TicketState], Coroutine[Any, Any, dict[str, Any]]]:
    """Create the deterministic approval gate node.

    When ``auto_approve_over_limit=False`` and an action exceeds the limit, sets
    ``approval = "pending"`` so the graph routes to ``human_approval`` (interrupt).
    """

    async def approval_gate_node(state: TicketState) -> dict[str, Any]:
        start = time.perf_counter()
        resolution = state.get("resolution")
        actions = resolution.proposed_actions if resolution is not None else []

        if not actions:
            approval = "not_needed"
            outcome: str | None = "resolved"
        else:
            needs_human = any(
                requires_approval(
                    action.type,
                    action.amount_paise,
                    auto_refund_limit_paise=auto_refund_limit_paise,
                )
                for action in actions
            )
            if needs_human and not auto_approve_over_limit:
                approval = "pending"
                outcome = None
            else:
                approval = "approved"
                outcome = None

        latency_ms = (time.perf_counter() - start) * 1000.0
        log_node_trace(
            logger,
            ticket_id=state["ticket_id"],
            node="approval_gate",
            inputs={
                "num_actions": len(actions),
                "auto_approve_over_limit": auto_approve_over_limit,
            },
            outputs={"approval": approval},
            latency_ms=latency_ms,
        )
        updates: dict[str, Any] = {
            "approval": approval,
            "approval_action_digest": action_digest(state) if actions else None,
            "human_approved_digest": None,
        }
        if outcome is not None:
            updates["outcome"] = outcome
        return updates

    return approval_gate_node
