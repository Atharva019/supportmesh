"""Idempotent write tools.

Architecture invariant: LLM agents must NEVER import or call these directly.
Only the deterministic executor (and escalate for add_ticket_note) uses them.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from supportmesh.db.models import Credit, Order, Refund, Ticket, TicketEvent
from supportmesh.redact import redact_text
from supportmesh.tools.schemas import WriteActionResult


def _payment_reference(prefix: str) -> str:
    random_hex = uuid.uuid4().hex
    # Break long digit runs so the phone redactor preserves customer-facing references.
    separator = "abcdef"[int(random_hex[6], 16) % 6]
    return f"{prefix}-{random_hex[:6]}{separator}{random_hex[7:12]}"


async def issue_refund(
    session: AsyncSession,
    *,
    order_id: str,
    amount_paise: int,
    reason: str,
    idempotency_key: str,
) -> WriteActionResult:
    """Create a refund row idempotently using ``idempotency_key``."""
    existing = (
        await session.execute(select(Refund).where(Refund.idempotency_key == idempotency_key))
    ).scalar_one_or_none()
    if existing is not None:
        return WriteActionResult(
            success=True,
            idempotent_replay=True,
            action_type="issue_refund",
            reference_id=existing.id,
            message=f"Refund {existing.id} already recorded for idempotency key.",
        )

    order = (await session.execute(select(Order).where(Order.id == order_id))).scalar_one_or_none()
    if order is None:
        return WriteActionResult(
            success=False,
            action_type="issue_refund",
            message=f"Order {order_id} not found.",
        )

    refund = Refund(
        id=_payment_reference("R"),
        order_id=order_id,
        amount_paise=amount_paise,
        reason=redact_text(reason),
        idempotency_key=idempotency_key,
    )
    session.add(refund)
    await session.flush()

    return WriteActionResult(
        success=True,
        idempotent_replay=False,
        action_type="issue_refund",
        reference_id=refund.id,
        message=f"Issued refund {refund.id} for {amount_paise} paise.",
    )


async def issue_credit(
    session: AsyncSession,
    *,
    customer_id: str,
    amount_paise: int,
    reason: str,
    idempotency_key: str,
) -> WriteActionResult:
    """Create a goodwill credit row idempotently using ``idempotency_key``."""
    existing = (
        await session.execute(select(Credit).where(Credit.idempotency_key == idempotency_key))
    ).scalar_one_or_none()
    if existing is not None:
        return WriteActionResult(
            success=True,
            idempotent_replay=True,
            action_type="issue_credit",
            reference_id=existing.id,
            message=f"Credit {existing.id} already recorded for idempotency key.",
        )

    credit = Credit(
        id=_payment_reference("CR"),
        customer_id=customer_id,
        amount_paise=amount_paise,
        reason=redact_text(reason),
        idempotency_key=idempotency_key,
    )
    session.add(credit)
    await session.flush()

    return WriteActionResult(
        success=True,
        idempotent_replay=False,
        action_type="issue_credit",
        reference_id=credit.id,
        message=f"Issued credit {credit.id} for {amount_paise} paise.",
    )


async def cancel_order(
    session: AsyncSession,
    *,
    order_id: str,
    idempotency_key: str,
) -> WriteActionResult:
    """Cancel an order if not yet shipped; idempotent if already cancelled."""
    order = (await session.execute(select(Order).where(Order.id == order_id))).scalar_one_or_none()
    if order is None:
        return WriteActionResult(
            success=False,
            action_type="cancel_order",
            message=f"Order {order_id} not found.",
        )

    if order.status == "cancelled":
        return WriteActionResult(
            success=True,
            idempotent_replay=True,
            action_type="cancel_order",
            reference_id=order.id,
            message=f"Order {order.id} is already cancelled.",
        )

    if order.status not in {"placed", "packed"}:
        return WriteActionResult(
            success=False,
            action_type="cancel_order",
            reference_id=order.id,
            message=f"Cannot cancel order {order.id} in status '{order.status}'.",
        )

    order.status = "cancelled"
    await session.flush()

    return WriteActionResult(
        success=True,
        idempotent_replay=False,
        action_type="cancel_order",
        reference_id=order.id,
        message=f"Cancelled order {order.id} (key={idempotency_key}).",
    )


async def add_ticket_note(
    session: AsyncSession,
    *,
    ticket_id: str,
    note: str,
    node: str = "escalate",
) -> WriteActionResult:
    """Append a redacted internal note event to ``ticket_events``."""
    ticket = (
        await session.execute(select(Ticket).where(Ticket.id == ticket_id))
    ).scalar_one_or_none()
    if ticket is None:
        return WriteActionResult(
            success=False,
            action_type="add_ticket_note",
            message=f"Ticket {ticket_id} not found.",
        )

    event = TicketEvent(
        id=f"EV-{uuid.uuid4().hex[:12]}",
        ticket_id=ticket_id,
        node=node,
        event="ticket_note",
        payload_json={"note": redact_text(note)},
    )
    session.add(event)
    await session.flush()

    return WriteActionResult(
        success=True,
        action_type="add_ticket_note",
        reference_id=event.id,
        message=f"Added note {event.id} to ticket {ticket_id}.",
    )
