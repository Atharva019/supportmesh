"""FastAPI v1 routes for tickets, approvals, audit events, and health probes."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, status
from langgraph.errors import GraphRecursionError
from langgraph.types import Command
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from supportmesh.api.deps import (
    ApproverDep,
    AppSettings,
    CheckpointerDep,
    DbSession,
    DbSessionMaker,
    RateLimitedKey,
)
from supportmesh.config import Settings
from supportmesh.db.models import Customer, Ticket, TicketEvent
from supportmesh.graph import build_support_graph, make_initial_state
from supportmesh.kb.embeddings import get_embedder
from supportmesh.llm import get_chat_model
from supportmesh.observability import get_logger, record_ticket_event, to_json_safe
from supportmesh.redact import redact_payload

logger = get_logger(__name__)

router = APIRouter()


class CreateTicketRequest(BaseModel):
    """Request body for submitting a new support ticket."""

    customer_id: str = Field(min_length=1, max_length=64)
    message: str = Field(min_length=1)


class CreateTicketResponse(BaseModel):
    """Accepted response returned immediately on ticket submission."""

    ticket_id: str
    status: str


class TicketStatusResponse(BaseModel):
    """Ticket details and pending HITL action (if awaiting approval)."""

    ticket_id: str
    customer_id: str
    status: str
    intent: str | None = None
    outcome: str | None = None
    reply: str | None = None
    pending_action: dict[str, Any] | list[dict[str, Any]] | None = None


class ApprovalRequest(BaseModel):
    """Request body for human approval or rejection."""

    decision: Literal["approve", "reject", "approved", "rejected"]
    note: str | None = Field(default=None, max_length=1000)


class ApprovalResponse(BaseModel):
    """Response after resuming the graph with a human approval decision."""

    ticket_id: str
    status: str
    outcome: str | None = None
    reply: str | None = None


class TicketEventItem(BaseModel):
    """Single redacted audit trail entry for a ticket."""

    id: str
    ticket_id: str
    node: str
    event: str
    payload: dict[str, Any]
    created_at: datetime


def _normalize_decision(decision: str) -> Literal["approved", "rejected"]:
    return "approved" if decision in {"approve", "approved"} else "rejected"


def _build_api_graph(
    session: AsyncSession,
    *,
    settings: Settings,
    checkpointer: Any,
    llm_overrides: dict[str, Any] | None = None,
) -> Any:
    overrides = llm_overrides or {}
    triage_llm = overrides.get("triage_llm") or get_chat_model(
        provider=settings.llm_provider,
        model=settings.effective_triage_model,
    )
    resolver_llm = overrides.get("resolver_llm") or get_chat_model(
        provider=settings.llm_provider,
        model=settings.llm_model,
    )
    critic_llm = overrides.get("critic_llm") or get_chat_model(
        provider=settings.llm_provider,
        model=settings.llm_model,
    )
    respond_llm = overrides.get("respond_llm") or get_chat_model(
        provider=settings.llm_provider,
        model=settings.llm_model,
    )
    embedder = overrides.get("embedder") or get_embedder(
        provider=settings.embedding_provider,
        model=settings.embedding_model,
    )
    return build_support_graph(
        session,
        session_lock=asyncio.Lock(),
        triage_llm=triage_llm,
        resolver_llm=resolver_llm,
        critic_llm=critic_llm,
        respond_llm=respond_llm,
        embedder=embedder,
        auto_approve_over_limit=False,
        auto_refund_limit_paise=settings.auto_refund_limit_paise,
        max_tool_calls=settings.max_tool_calls_per_run,
        checkpointer=checkpointer,
        record_events=True,
    )


async def _process_ticket_in_background(
    *,
    ticket_id: str,
    customer_id: str,
    message: str,
    settings: Settings,
    session_maker: async_sessionmaker[AsyncSession],
    checkpointer: Any,
    llm_overrides: dict[str, Any] | None = None,
) -> None:
    """Execute the multi-agent graph for a newly submitted ticket."""
    async with session_maker() as session:
        ticket = (
            await session.execute(select(Ticket).where(Ticket.id == ticket_id))
        ).scalar_one_or_none()
        if ticket is None:
            return
        ticket.status = "processing"
        await session.commit()

        graph = _build_api_graph(
            session,
            settings=settings,
            checkpointer=checkpointer,
            llm_overrides=llm_overrides,
        )
        config = {
            "configurable": {"thread_id": ticket_id},
            "recursion_limit": settings.graph_recursion_limit,
        }
        initial_state = make_initial_state(
            ticket_id=ticket_id,
            customer_id=customer_id,
            message=message,
        )

        try:
            result = await graph.ainvoke(initial_state, config=config)
        except GraphRecursionError as exc:
            await session.rollback()
            ticket = (
                await session.execute(select(Ticket).where(Ticket.id == ticket_id))
            ).scalar_one()
            ticket.status = "escalated"
            ticket.outcome = "escalated"
            ticket.final_reply = (
                "I have escalated your ticket to a human support specialist for review."
            )
            await record_ticket_event(
                session,
                ticket_id=ticket_id,
                node="api",
                event="recursion_limit_exceeded",
                payload={"error": str(exc)},
            )
            await session.commit()
            return
        except Exception as exc:
            logger.exception("Background ticket processing failed", extra={"ticket_id": ticket_id})
            await session.rollback()
            ticket = (
                await session.execute(select(Ticket).where(Ticket.id == ticket_id))
            ).scalar_one()
            ticket.status = "failed"
            ticket.outcome = "escalated"
            await record_ticket_event(
                session,
                ticket_id=ticket_id,
                node="api",
                event="ticket_failed",
                payload={"error": type(exc).__name__},
            )
            await session.commit()
            return

        ticket = (await session.execute(select(Ticket).where(Ticket.id == ticket_id))).scalar_one()
        intent_val = result.get("intent")
        if intent_val is not None:
            ticket.intent = str(intent_val)

        interrupts = result.get("__interrupt__")
        if interrupts:
            first_interrupt = interrupts[0]
            pending_val = (
                first_interrupt.value if hasattr(first_interrupt, "value") else first_interrupt
            )
            ticket.status = "pending_approval"
            await record_ticket_event(
                session,
                ticket_id=ticket_id,
                node="human_approval",
                event="approval_requested",
                payload={"pending_action": pending_val},
            )
        else:
            outcome = result.get("outcome") or "escalated"
            ticket.outcome = outcome
            ticket.status = outcome
            ticket.final_reply = result.get("final_reply")
            await record_ticket_event(
                session,
                ticket_id=ticket_id,
                node="api",
                event="ticket_completed",
                payload={"outcome": outcome, "intent": ticket.intent},
            )

        await session.commit()


@router.get("/health")
async def health() -> dict[str, str]:
    """Liveness probe — always returns 200 without external dependencies."""
    return {"status": "ok"}


@router.get("/ready")
async def ready(
    session: DbSession,
    checkpointer: CheckpointerDep,
) -> dict[str, str]:
    """Readiness probe verifying database and checkpointer availability."""
    if checkpointer is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Checkpointer not initialized",
        )
    try:
        await session.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Database unavailable: {type(exc).__name__}",
        ) from exc
    return {"status": "ready"}


@router.post(
    "/tickets",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=CreateTicketResponse,
)
async def create_ticket(
    body: CreateTicketRequest,
    background_tasks: BackgroundTasks,
    request: Request,
    _key_id: RateLimitedKey,
    settings: AppSettings,
    session: DbSession,
    session_maker: DbSessionMaker,
    checkpointer: CheckpointerDep,
) -> CreateTicketResponse:
    """Submit a customer ticket for asynchronous multi-agent processing."""
    if len(body.message) > settings.max_message_chars:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"Message exceeds maximum length of {settings.max_message_chars} characters",
        )

    if checkpointer is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Checkpointer not initialized",
        )

    day_start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    today_count = (
        await session.execute(select(func.count(Ticket.id)).where(Ticket.created_at >= day_start))
    ).scalar_one()
    if today_count >= settings.daily_ticket_cap:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Daily ticket cap reached",
        )

    customer = (
        await session.execute(select(Customer).where(Customer.id == body.customer_id))
    ).scalar_one_or_none()
    if customer is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Customer '{body.customer_id}' not found",
        )

    ticket_id = f"T-{uuid.uuid4().hex[:12]}"
    ticket = Ticket(
        id=ticket_id,
        customer_id=body.customer_id,
        message=body.message,
        status="queued",
    )
    session.add(ticket)
    await session.flush()

    await record_ticket_event(
        session,
        ticket_id=ticket_id,
        node="api",
        event="ticket_submitted",
        payload={"customer_id": body.customer_id, "message": body.message},
    )
    await session.commit()

    llm_overrides: dict[str, Any] = getattr(request.app.state, "llm_overrides", {}) or {}
    background_tasks.add_task(
        _process_ticket_in_background,
        ticket_id=ticket_id,
        customer_id=body.customer_id,
        message=body.message,
        settings=settings,
        session_maker=session_maker,
        checkpointer=checkpointer,
        llm_overrides=llm_overrides,
    )
    return CreateTicketResponse(ticket_id=ticket_id, status="queued")


@router.get("/tickets/{ticket_id}", response_model=TicketStatusResponse)
async def get_ticket(
    ticket_id: str,
    request: Request,
    _key_id: RateLimitedKey,
    settings: AppSettings,
    session: DbSession,
    checkpointer: CheckpointerDep,
) -> TicketStatusResponse:
    """Fetch current ticket state, final reply, and any pending HITL action."""
    ticket = (
        await session.execute(select(Ticket).where(Ticket.id == ticket_id))
    ).scalar_one_or_none()
    if ticket is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")

    pending_action: dict[str, Any] | list[dict[str, Any]] | None = None
    if ticket.status == "pending_approval" and checkpointer is not None:
        llm_overrides: dict[str, Any] = getattr(request.app.state, "llm_overrides", {}) or {}
        graph = _build_api_graph(
            session,
            settings=settings,
            checkpointer=checkpointer,
            llm_overrides=llm_overrides,
        )
        snapshot = await graph.aget_state({"configurable": {"thread_id": ticket_id}})
        if snapshot.interrupts:
            raw_val = snapshot.interrupts[0].value
            safe_val = redact_payload(to_json_safe(raw_val))
            if isinstance(safe_val, dict):
                pending_action = safe_val

    return TicketStatusResponse(
        ticket_id=ticket.id,
        customer_id=ticket.customer_id,
        status=ticket.status,
        intent=ticket.intent,
        outcome=ticket.outcome,
        reply=ticket.final_reply,
        pending_action=pending_action,
    )


@router.post("/tickets/{ticket_id}/approval", response_model=ApprovalResponse)
async def approve_ticket(
    ticket_id: str,
    body: ApprovalRequest,
    request: Request,
    _approver: ApproverDep,
    settings: AppSettings,
    session: DbSession,
    checkpointer: CheckpointerDep,
) -> ApprovalResponse:
    """Approve or reject a pending HITL action and resume the checkpointed graph."""
    if checkpointer is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Checkpointer not initialized",
        )

    ticket = (
        await session.execute(select(Ticket).where(Ticket.id == ticket_id))
    ).scalar_one_or_none()
    if ticket is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")

    if ticket.status != "pending_approval":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Ticket '{ticket_id}' is in status '{ticket.status}', not 'pending_approval'",
        )

    normalized_decision = _normalize_decision(body.decision)
    await record_ticket_event(
        session,
        ticket_id=ticket_id,
        node="human_approval",
        event="approval_decision",
        payload={"decision": normalized_decision, "note": body.note or ""},
    )
    ticket.status = "processing"
    await session.flush()

    llm_overrides: dict[str, Any] = getattr(request.app.state, "llm_overrides", {}) or {}
    graph = _build_api_graph(
        session,
        settings=settings,
        checkpointer=checkpointer,
        llm_overrides=llm_overrides,
    )
    config = {
        "configurable": {"thread_id": ticket_id},
        "recursion_limit": settings.graph_recursion_limit,
    }
    try:
        result = await graph.ainvoke(Command(resume=normalized_decision), config=config)
    except Exception as exc:
        logger.exception("Approval resume failed", extra={"ticket_id": ticket_id})
        await session.rollback()
        ticket = (await session.execute(select(Ticket).where(Ticket.id == ticket_id))).scalar_one()
        ticket.status = "failed"
        ticket.outcome = "escalated"
        await record_ticket_event(
            session,
            ticket_id=ticket_id,
            node="api",
            event="approval_resume_failed",
            payload={"error": type(exc).__name__},
        )
        await session.commit()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to resume ticket workflow",
        ) from exc

    outcome = result.get("outcome") or "escalated"
    ticket.outcome = outcome
    ticket.status = outcome
    ticket.final_reply = result.get("final_reply")
    if result.get("intent") is not None:
        ticket.intent = str(result["intent"])

    await record_ticket_event(
        session,
        ticket_id=ticket_id,
        node="api",
        event="ticket_completed",
        payload={"outcome": outcome, "approval": normalized_decision},
    )
    await session.commit()

    return ApprovalResponse(
        ticket_id=ticket.id,
        status=ticket.status,
        outcome=ticket.outcome,
        reply=ticket.final_reply,
    )


@router.get("/tickets/{ticket_id}/events", response_model=list[TicketEventItem])
async def get_ticket_events(
    ticket_id: str,
    _key_id: RateLimitedKey,
    session: DbSession,
) -> list[TicketEventItem]:
    """Return the ordered, redacted audit trail for a ticket."""
    ticket = (
        await session.execute(select(Ticket.id).where(Ticket.id == ticket_id))
    ).scalar_one_or_none()
    if ticket is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")

    rows = (
        (
            await session.execute(
                select(TicketEvent)
                .where(TicketEvent.ticket_id == ticket_id)
                .order_by(TicketEvent.created_at.asc(), TicketEvent.id.asc())
            )
        )
        .scalars()
        .all()
    )
    return [
        TicketEventItem(
            id=row.id,
            ticket_id=row.ticket_id,
            node=row.node,
            event=row.event,
            payload=redact_payload(row.payload_json),
            created_at=row.created_at,
        )
        for row in rows
    ]
