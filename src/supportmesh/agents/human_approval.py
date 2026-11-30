"""Human approval node: pauses via LangGraph interrupt and resumes on human decision."""

from __future__ import annotations

import time
from collections.abc import Callable, Coroutine
from typing import Any

from langgraph.types import interrupt

from supportmesh.observability import get_logger, log_node_trace
from supportmesh.state import TicketState

logger = get_logger(__name__)

_APPROVED_VALUES = frozenset({"approve", "approved"})


def _normalize_decision(raw_decision: Any) -> str:
    """Normalize human decision payload fail-closed to 'approved' or 'rejected'."""
    value = raw_decision
    if isinstance(value, dict):
        value = value.get("decision", "")
    normalized = str(value).strip().lower()
    if normalized in _APPROVED_VALUES:
        return "approved"
    return "rejected"


def make_human_approval_node() -> Callable[[TicketState], Coroutine[Any, Any, dict[str, Any]]]:
    """Create the HITL LangGraph node using ``langgraph.types.interrupt``."""

    async def human_approval_node(state: TicketState) -> dict[str, Any]:
        resolution = state.get("resolution")
        actions = resolution.proposed_actions if resolution is not None else []
        interrupt_payload = {
            "ticket_id": state["ticket_id"],
            "customer_id": state["customer_id"],
            "proposed_actions": [action.model_dump(mode="json") for action in actions],
            "draft_reply": resolution.draft_reply if resolution is not None else "",
        }

        # Pauses execution on first pass; returns the Command(resume=...) value on resume.
        raw_decision = interrupt(interrupt_payload)

        start = time.perf_counter()
        decision = _normalize_decision(raw_decision)
        latency_ms = (time.perf_counter() - start) * 1000.0
        log_node_trace(
            logger,
            ticket_id=state["ticket_id"],
            node="human_approval",
            inputs={"num_actions": len(actions)},
            outputs={"approval": decision},
            latency_ms=latency_ms,
        )
        return {"approval": decision}

    return human_approval_node
