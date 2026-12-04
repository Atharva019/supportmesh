"""Retrieve node: deterministic pgvector KB retrieval (no LLM)."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Coroutine
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from supportmesh.agents.policy_answers import lookup_policy_answer, reviewed_section
from supportmesh.db.models import KBChunk
from supportmesh.kb.embeddings import Embedder
from supportmesh.kb.retriever import RetrievedChunk, retrieve_kb
from supportmesh.observability import get_logger, log_node_trace
from supportmesh.state import TicketState

logger = get_logger(__name__)
_ORDER_POLICIES = {"cancel_order": "policy-cancel", "shipping_delay": "policy-shipping"}


def make_retrieve_node(
    session: AsyncSession,
    *,
    session_lock: asyncio.Lock,
    embedder: Embedder | None = None,
    k: int = 3,
) -> Callable[[TicketState], Coroutine[Any, Any, dict[str, Any]]]:
    """Create the deterministic async KB retrieval node."""

    async def retrieve_node(state: TicketState) -> dict[str, Any]:
        start = time.perf_counter()
        intent_str = str(state.get("intent") or "")
        query = f"{intent_str}: {state['message']}" if intent_str else state["message"]

        try:
            async with session_lock:
                section = reviewed_section(state["message"])
                if section is not None and intent_str == "policy_question":
                    answer = await lookup_policy_answer(session, section)
                    if answer is not None:
                        return {
                            "resolution": answer,
                            "final_reply": answer.draft_reply,
                            "outcome": "resolved",
                        }
                chunks = await retrieve_kb(session, query, k=k, embedder=embedder)
                policy_id = _ORDER_POLICIES.get(intent_str)
                if policy_id and all(chunk.doc_id != policy_id for chunk in chunks):
                    policy = await session.get(KBChunk, f"{policy_id}#c0")
                    if isinstance(policy, KBChunk):
                        chunks = [
                            RetrievedChunk(
                                chunk_id=policy.id,
                                doc_id=policy.doc_id,
                                title=policy.title,
                                effective_date=policy.effective_date,
                                chunk_text=policy.chunk_text,
                                score=0.0,
                            ),
                            *chunks[: k - 1],
                        ]
            updates: dict[str, Any] = {"retrieved": chunks}
        except Exception as exc:
            updates = {
                "retrieved": [],
                "error": f"retrieve_failed: {exc}",
            }

        latency_ms = (time.perf_counter() - start) * 1000.0
        log_node_trace(
            logger,
            ticket_id=state["ticket_id"],
            node="retrieve",
            inputs={"query": query},
            outputs={
                "doc_ids": [c.doc_id for c in updates["retrieved"]],
                "error": updates.get("error"),
            },
            latency_ms=latency_ms,
        )
        return updates

    return retrieve_node
