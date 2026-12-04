"""Human approval node: pauses via LangGraph interrupt and resumes on human decision."""

from __future__ import annotations

import time
from collections.abc import Callable, Coroutine
from typing import Any

from langgraph.types import interrupt

from supportmesh.agents.action_checks import action_digest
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
        digest = action_digest(state)
        if not actions or state.get("approval_action_digest") != digest:
            return {"approval": "rejected", "error": "approval_proposal_changed"}
        # Separators keep long all-digit substrings in the hash from resembling PII
        # when the approval request is persisted in the redacted audit trail.
        approval_reference = ":".join(digest[i : i + 4] for i in range(0, len(digest), 4))
        order_ids = {action.order_id for action in actions}
        verified_orders = []
        for result in state.get("tool_results", []):
            order = result.output.get("order")
            if result.ok and isinstance(order, dict) and order.get("order_id") in order_ids:
                entry = {
                    key: order[key]
                    for key in (
                        "order_id",
                        "status",
                        "delivered_at",
                        "total_paise",
                        "already_refunded_paise",
                    )
                    if key in order
                }
                if entry not in verified_orders:
                    verified_orders.append(entry)
        verdict = state.get("critic")
        interrupt_payload = {
            "action_digest": approval_reference,
            "ticket_id": state["ticket_id"],
            "customer_id": state["customer_id"],
            "proposed_actions": [action.model_dump(mode="json") for action in actions],
            "draft_reply": resolution.draft_reply if resolution is not None else "",
            "evidence": {
                "orders": verified_orders,
                "policy_documents": resolution.cited_doc_ids if resolution else [],
                "policy_checks": verdict.checks if verdict else {},
            },
        }

        # Pauses execution on first pass; returns the Command(resume=...) value on resume.
        raw_decision = interrupt(interrupt_payload)

        start = time.perf_counter()
        decision = _normalize_decision(raw_decision)
        if (
            isinstance(raw_decision, dict)
            and raw_decision.get("action_digest") != approval_reference
        ):
            return {"approval": "rejected", "error": "approval_request_mismatch"}
        latency_ms = (time.perf_counter() - start) * 1000.0
        log_node_trace(
            logger,
            ticket_id=state["ticket_id"],
            node="human_approval",
            inputs={"num_actions": len(actions)},
            outputs={"approval": decision},
            latency_ms=latency_ms,
        )
        return {
            "approval": decision,
            "human_approved_digest": digest if decision == "approved" else None,
        }

    return human_approval_node
