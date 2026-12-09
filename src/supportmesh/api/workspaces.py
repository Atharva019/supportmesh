"""Customer-owned conversations and role-scoped support queues."""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from supportmesh.api.auth import StaffIdentity
from supportmesh.api.conversation import (
    CUSTOMER_FOLLOW_UP,
    CUSTOMER_REPLY_REQUESTED,
    HANDOFF_CUSTOMER_REPLY,
    HANDOFF_STATUSES,
    STAFF_REPLY,
    STAFF_RESOLVED,
    TICKET_COMPLETED,
    TICKET_SUBMITTED,
    FollowUpRequest,
    TicketConversation,
    build_conversation,
    conversation_events,
)
from supportmesh.api.deps import (
    AppSettings,
    CheckpointerDep,
    CustomerDep,
    DbSession,
    DbSessionMaker,
    StaffDep,
)
from supportmesh.api.routes import (
    CreateTicketRequest,
    CreateTicketResponse,
    TicketEventItem,
    queue_clarification_reply,
    submit_ticket,
    validate_reply,
)
from supportmesh.db.models import StaffMember, Ticket, TicketEvent
from supportmesh.observability import record_ticket_event
from supportmesh.redact import redact_payload, redact_text
from supportmesh.staff_queue import lock_staff_queue, set_assignee

router = APIRouter()
StaffView = Literal["attention", "approvals", "escalated", "resolved", "unassigned", "all"]
_STAFF_FILTERS = {
    "attention": ("pending_approval", *HANDOFF_STATUSES),
    "approvals": ("pending_approval",),
    "escalated": HANDOFF_STATUSES,
    "resolved": ("resolved",),
    "unassigned": HANDOFF_STATUSES,
}
_RECORD_FIELDS: dict[str, tuple[str, ...]] = {
    "approval_requested": ("pending_action",),
    "approval_decision": ("decision", "note", "actor"),
    "approval_resume_failed": ("error",),
    "executor_completed": ("executed",),
    "escalate_completed": ("escalation_reason",),
    "recursion_limit_exceeded": (),
    "ticket_failed": ("error",),
    "ticket_completed": ("outcome", "approval"),
    "staff_resolved": ("actor",),
    "staff_reply": ("actor",),
    "staff_assignment_changed": ("actor", "assignee_id", "previous_assignee_id"),
}


class CustomerTicketRequest(BaseModel):
    message: str = Field(min_length=1)


class StaffReplyRequest(FollowUpRequest):
    resolve: bool = False


class TicketSummary(BaseModel):
    ticket_id: str
    status: str
    created_at: datetime
    subject: str


class StaffTicketSummary(TicketSummary):
    customer_id: str
    assignee_id: str | None


class CustomerTicketPage(BaseModel):
    tickets: list[TicketSummary]
    next_offset: int | None


class StaffTicketPage(BaseModel):
    tickets: list[StaffTicketSummary]
    next_offset: int | None


class CustomerTicket(TicketSummary):
    conversation: TicketConversation


class StaffTicket(StaffTicketSummary):
    conversation: TicketConversation
    escalation_reason: str | None
    approval_request: TicketEventItem | None
    records: list[TicketEventItem]


def _summary(ticket: Ticket) -> TicketSummary:
    return TicketSummary(
        ticket_id=ticket.id,
        status=ticket.status,
        created_at=ticket.created_at,
        subject=" ".join(redact_text(ticket.message).split())[:120],
    )


class StaffWorkload(BaseModel):
    id: str
    available: bool = True
    open_tickets: int = 0
    oldest_at: datetime | None = None


class StaffDashboard(BaseModel):
    staff_id: str
    role: Literal["worker", "lead"]
    workers: list[StaffWorkload]
    unassigned: int | None = None
    pending_approvals: int | None = None


class AvailabilityRequest(BaseModel):
    available: bool


class AssignmentRequest(BaseModel):
    assignee_id: str | None = Field(max_length=64)


def _check_ticket_assignment(ticket: Ticket, staff: StaffIdentity) -> None:
    if staff.role == "worker" and ticket.assignee_id != staff.id:
        raise HTTPException(status_code=404, detail="Ticket not found")


async def _get_ticket(
    session: AsyncSession, ticket_id: str, *, owner: str | None = None, lock: bool = False
) -> Ticket:
    query = select(Ticket).where(Ticket.id == ticket_id)
    if owner is not None:
        query = query.where(Ticket.customer_id == owner)
    if lock:
        query = query.with_for_update(key_share=True)
    ticket = await session.scalar(query)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket not found")
    return ticket


def _handoff_version(ticket: Ticket, events: list[TicketEvent]) -> str:
    return events[-1].id if events else ticket.id


async def _append_handoff_message(
    session: AsyncSession,
    ticket: Ticket,
    body: FollowUpRequest,
    message: str,
    event: str,
    *,
    actor: str | None = None,
) -> CreateTicketResponse:
    events = await conversation_events(session, ticket.id)
    if body.reply_to != _handoff_version(ticket, events):
        raise HTTPException(status_code=409, detail="The conversation changed. Refresh ticket.")

    # Preserve legacy replies that were stored on the ticket without a transcript event.
    if ticket.final_reply and (
        not events or events[-1].event in {TICKET_SUBMITTED, CUSTOMER_FOLLOW_UP}
    ):
        await record_ticket_event(
            session,
            ticket_id=ticket.id,
            node="api",
            event=TICKET_COMPLETED,
            payload={"outcome": ticket.outcome, "message": ticket.final_reply},
        )
    await record_ticket_event(
        session,
        ticket_id=ticket.id,
        node="staff" if event != HANDOFF_CUSTOMER_REPLY else "customer",
        event=event,
        payload={"message": message, **({"actor": actor} if actor else {})},
    )
    if event == STAFF_RESOLVED:
        await lock_staff_queue(session)
        ticket.status = "resolved"
        ticket.outcome = "resolved"
        ticket.final_reply = redact_text(message)
    await session.commit()
    return CreateTicketResponse(ticket_id=ticket.id, status=ticket.status)


@router.get("/customer/tickets")
async def list_customer_tickets(
    customer_id: CustomerDep,
    session: DbSession,
    offset: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=100),
) -> CustomerTicketPage:
    rows = list(
        await session.scalars(
            select(Ticket)
            .where(Ticket.customer_id == customer_id)
            .order_by(Ticket.created_at.desc(), Ticket.id.desc())
            .offset(offset)
            .limit(limit + 1)
        )
    )
    return CustomerTicketPage(
        tickets=[_summary(ticket) for ticket in rows[:limit]],
        next_offset=offset + limit if len(rows) > limit else None,
    )


@router.post("/customer/tickets", status_code=202)
async def create_customer_ticket(
    body: CustomerTicketRequest,
    customer_id: CustomerDep,
    background_tasks: BackgroundTasks,
    request: Request,
    settings: AppSettings,
    session: DbSession,
    session_maker: DbSessionMaker,
    checkpointer: CheckpointerDep,
) -> CreateTicketResponse:
    return await submit_ticket(
        CreateTicketRequest(
            customer_id=customer_id, message=validate_reply(body.message, settings)
        ),
        background_tasks,
        request,
        settings,
        session,
        session_maker,
        checkpointer,
    )


@router.get("/customer/tickets/{ticket_id}")
async def get_customer_ticket(
    ticket_id: str, customer_id: CustomerDep, session: DbSession
) -> CustomerTicket:
    ticket = await _get_ticket(session, ticket_id, owner=customer_id)
    events = await conversation_events(session, ticket_id)
    conversation = build_conversation(ticket, events)
    if ticket.status in HANDOFF_STATUSES:
        conversation.reply_to = _handoff_version(ticket, events)
    return CustomerTicket(**_summary(ticket).model_dump(), conversation=conversation)


@router.post("/customer/tickets/{ticket_id}/conversation", status_code=202)
async def reply_as_customer(
    ticket_id: str,
    body: FollowUpRequest,
    customer_id: CustomerDep,
    background_tasks: BackgroundTasks,
    request: Request,
    settings: AppSettings,
    session: DbSession,
    session_maker: DbSessionMaker,
    checkpointer: CheckpointerDep,
) -> CreateTicketResponse:
    ticket = await _get_ticket(session, ticket_id, owner=customer_id, lock=True)
    if ticket.status in HANDOFF_STATUSES:
        return await _append_handoff_message(
            session, ticket, body, validate_reply(body.message, settings), HANDOFF_CUSTOMER_REPLY
        )
    return await queue_clarification_reply(
        body, ticket, background_tasks, request, settings, session, session_maker, checkpointer
    )


@router.get("/staff/dashboard")
async def staff_dashboard(
    staff: StaffDep, session: DbSession, settings: AppSettings
) -> StaffDashboard:
    worker_ids = sorted(settings.staff_access_keys) if staff.role == "lead" else [staff.id]
    availability = {
        worker_id: available
        for worker_id, available in (
            await session.execute(
                select(StaffMember.id, StaffMember.available).where(StaffMember.id.in_(worker_ids))
            )
        )
    }
    workloads = {
        worker_id: (count, oldest)
        for worker_id, count, oldest in (
            await session.execute(
                select(Ticket.assignee_id, func.count(), func.min(Ticket.created_at))
                .where(Ticket.status.in_(HANDOFF_STATUSES), Ticket.assignee_id.in_(worker_ids))
                .group_by(Ticket.assignee_id)
            )
        )
    }
    dashboard = StaffDashboard(
        staff_id=staff.id,
        role=staff.role,
        workers=[
            StaffWorkload(
                id=worker_id,
                available=availability.get(worker_id, True),
                open_tickets=workloads.get(worker_id, (0, None))[0],
                oldest_at=workloads.get(worker_id, (0, None))[1],
            )
            for worker_id in worker_ids
        ],
    )
    if staff.role == "lead":
        dashboard.unassigned = await session.scalar(
            select(func.count())
            .select_from(Ticket)
            .where(Ticket.assignee_id.is_(None), Ticket.status.in_(HANDOFF_STATUSES))
        )
        dashboard.pending_approvals = await session.scalar(
            select(func.count()).select_from(Ticket).where(Ticket.status == "pending_approval")
        )
    return dashboard


@router.put("/staff/availability")
async def change_availability(
    body: AvailabilityRequest, staff: StaffDep, session: DbSession
) -> AvailabilityRequest:
    if staff.role != "worker":
        raise HTTPException(status_code=403, detail="Only workers can set their availability")
    await lock_staff_queue(session)
    await session.execute(
        insert(StaffMember)
        .values(id=staff.id, available=body.available)
        .on_conflict_do_update(index_elements=[StaffMember.id], set_={"available": body.available})
    )
    await session.commit()
    return body


@router.put("/staff/tickets/{ticket_id}/assignment")
async def change_assignment(
    ticket_id: str,
    body: AssignmentRequest,
    staff: StaffDep,
    session: DbSession,
    settings: AppSettings,
) -> AssignmentRequest:
    if staff.role != "lead":
        raise HTTPException(status_code=403, detail="Only leads can reassign tickets")
    ticket = await _get_ticket(session, ticket_id, lock=True)
    if ticket.status not in HANDOFF_STATUSES:
        raise HTTPException(status_code=409, detail="Ticket is not awaiting staff")
    await lock_staff_queue(session)
    member = None
    if body.assignee_id is not None:
        if body.assignee_id not in settings.staff_access_keys:
            raise HTTPException(status_code=422, detail="Choose a configured worker")
        await session.execute(
            insert(StaffMember).values(id=body.assignee_id).on_conflict_do_nothing()
        )
        member = await session.get(StaffMember, body.assignee_id)
    await set_assignee(session, ticket, member, actor=staff.id)
    await session.commit()
    return body


@router.get("/staff/tickets")
async def list_staff_tickets(
    staff: StaffDep,
    session: DbSession,
    view: StaffView = "attention",
    ticket_id: str | None = Query(None, max_length=64),
    offset: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=100),
) -> StaffTicketPage:
    query = select(Ticket)
    if staff.role == "worker":
        query = query.where(Ticket.assignee_id == staff.id)
    if view == "unassigned":
        query = query.where(Ticket.assignee_id.is_(None))
    if ticket_id:
        query = query.where(func.lower(Ticket.id) == ticket_id.lower())
    elif view != "all":
        query = query.where(Ticket.status.in_(_STAFF_FILTERS[view]))
        if view == "resolved":
            # Agent clarifications temporarily use the resolved status.
            latest = (
                select(TicketEvent.event)
                .where(
                    TicketEvent.ticket_id == Ticket.id,
                    TicketEvent.event.in_(
                        (TICKET_COMPLETED, CUSTOMER_REPLY_REQUESTED, STAFF_RESOLVED)
                    ),
                )
                .order_by(TicketEvent.created_at.desc(), TicketEvent.id.desc())
                .limit(1)
                .scalar_subquery()
            )
            query = query.where(latest.is_distinct_from(CUSTOMER_REPLY_REQUESTED))
    rows = list(
        await session.scalars(
            query.order_by(Ticket.created_at.desc(), Ticket.id.desc())
            .offset(offset)
            .limit(limit + 1)
        )
    )
    return StaffTicketPage(
        tickets=[
            StaffTicketSummary(
                **_summary(ticket).model_dump(),
                customer_id=ticket.customer_id,
                assignee_id=ticket.assignee_id,
            )
            for ticket in rows[:limit]
        ],
        next_offset=offset + limit if len(rows) > limit else None,
    )


@router.get("/staff/tickets/{ticket_id}")
async def get_staff_ticket(ticket_id: str, staff: StaffDep, session: DbSession) -> StaffTicket:
    ticket = await _get_ticket(session, ticket_id)
    _check_ticket_assignment(ticket, staff)
    events = await conversation_events(session, ticket_id)
    conversation = build_conversation(ticket, events)
    conversation.reply_to = (
        _handoff_version(ticket, events) if ticket.status in HANDOFF_STATUSES else None
    )
    rows = await session.scalars(
        select(TicketEvent)
        .where(TicketEvent.ticket_id == ticket_id, TicketEvent.event.in_(_RECORD_FIELDS))
        .order_by(TicketEvent.created_at, TicketEvent.id)
    )
    records = [
        TicketEventItem(
            id=row.id,
            ticket_id=row.ticket_id,
            node=row.node,
            event=row.event,
            payload=redact_payload(
                {
                    field: row.payload_json[field]
                    for field in _RECORD_FIELDS[row.event]
                    if field in row.payload_json
                }
            ),
            created_at=row.created_at,
        )
        for row in rows
    ]
    escalation_reason = None
    approval_request = None
    for record in reversed(records):
        if escalation_reason is None:
            if record.event == "escalate_completed":
                escalation_reason = record.payload.get("escalation_reason")
            elif record.event == "recursion_limit_exceeded":
                escalation_reason = "Agent workflow exceeded its step limit."
            elif record.event in ("ticket_failed", "approval_resume_failed"):
                error = record.payload.get("error", "Unknown error")
                escalation_reason = f"Agent workflow failed ({error})."
        if (
            approval_request is None
            and ticket.status == "pending_approval"
            and record.event == "approval_requested"
        ):
            approval_request = record
    return StaffTicket(
        **_summary(ticket).model_dump(),
        customer_id=ticket.customer_id,
        assignee_id=ticket.assignee_id,
        conversation=conversation,
        escalation_reason=escalation_reason,
        approval_request=approval_request,
        records=records,
    )


@router.post("/staff/tickets/{ticket_id}/conversation", status_code=202)
async def reply_as_staff(
    ticket_id: str,
    body: StaffReplyRequest,
    staff: StaffDep,
    session: DbSession,
    settings: AppSettings,
) -> CreateTicketResponse:
    ticket = await _get_ticket(session, ticket_id, lock=True)
    _check_ticket_assignment(ticket, staff)
    if ticket.status not in HANDOFF_STATUSES:
        raise HTTPException(status_code=409, detail="Ticket is no longer awaiting IT support.")
    return await _append_handoff_message(
        session,
        ticket,
        body,
        validate_reply(body.message, settings),
        STAFF_RESOLVED if body.resolve else STAFF_REPLY,
        actor=staff.id,
    )
