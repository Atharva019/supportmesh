"""Retrieve node: deterministic pgvector KB retrieval (no LLM)."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Coroutine
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from supportmesh.kb.embeddings import Embedder
from supportmesh.kb.retriever import retrieve_kb
from supportmesh.observability import get_logger, log_node_trace
from supportmesh.state import TicketState

logger = get_logger(__name__)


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
                chunks = await retrieve_kb(session, query, k=k, embedder=embedder)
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
