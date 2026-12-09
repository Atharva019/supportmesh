"""Transactional ownership for the human handoff queue."""

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from supportmesh.api.conversation import HANDOFF_STATUSES
from supportmesh.config import Settings
from supportmesh.db.models import StaffMember, Ticket
from supportmesh.observability import record_ticket_event


async def lock_staff_queue(session: AsyncSession) -> None:
    await session.execute(select(func.pg_advisory_xact_lock(5064121)))


async def set_assignee(
    session: AsyncSession, ticket: Ticket, staff: StaffMember | None, *, actor: str
) -> None:
    assignee = staff.id if staff else None
    if ticket.assignee_id == assignee:
        return
    previous = ticket.assignee_id
    ticket.assignee_id = assignee
    if staff:
        staff.last_assigned_at = datetime.now(UTC)
    await record_ticket_event(
        session,
        ticket_id=ticket.id,
        node="staff",
        event="staff_assignment_changed",
        payload={"actor": actor, "previous_assignee_id": previous, "assignee_id": assignee},
    )


async def assign_handoff(session: AsyncSession, ticket: Ticket, settings: Settings) -> None:
    if (
        ticket.status not in HANDOFF_STATUSES
        or ticket.assignee_id
        or not settings.staff_access_keys
    ):
        return

    # All assignments lock after the ticket lock and before reading workload.
    await lock_staff_queue(session)
    workers = sorted(settings.staff_access_keys)
    await session.execute(
        insert(StaffMember).values([{"id": worker} for worker in workers]).on_conflict_do_nothing()
    )
    workload = (
        select(func.count())
        .select_from(Ticket)
        .where(Ticket.assignee_id == StaffMember.id, Ticket.status.in_(HANDOFF_STATUSES))
        .scalar_subquery()
    )
    staff = await session.scalar(
        select(StaffMember)
        .where(StaffMember.id.in_(workers), StaffMember.available.is_(True))
        .order_by(workload, StaffMember.last_assigned_at.asc().nulls_first(), StaffMember.id)
        .limit(1)
    )
    if staff:
        await set_assignee(session, ticket, staff, actor="system")
