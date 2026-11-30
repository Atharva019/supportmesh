"""Read-only tools for investigating customer orders and shipments.

Every order/shipment lookup is strictly scoped by ``customer_id`` so an agent
can never read another customer's data.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from supportmesh.db.models import Order, Refund, Shipment, Ticket
from supportmesh.policy import OrderSnapshot
from supportmesh.policy import check_refund_eligibility as evaluate_refund_policy
from supportmesh.tools.schemas import (
    CustomerHistoryResult,
    LookupOrderResult,
    OrderInfo,
    OrderItemInfo,
    RefundEligibilityResult,
    RefundSummary,
    ShipmentStatusResult,
    TicketSummary,
)


def _to_order_info(order: Order) -> OrderInfo:
    refunded = sum(r.amount_paise for r in order.refunds)
    return OrderInfo(
        order_id=order.id,
        customer_id=order.customer_id,
        status=order.status,
        placed_at=order.placed_at,
        delivered_at=order.delivered_at,
        estimated_delivery_at=order.estimated_delivery_at,
        total_paise=order.total_paise,
        already_refunded_paise=refunded,
        items=[
            OrderItemInfo(
                id=item.id,
                sku=item.sku,
                name=item.name,
                price_paise=item.price_paise,
                tags=list(item.tags),
            )
            for item in order.items
        ],
    )


async def lookup_order(
    session: AsyncSession,
    *,
    order_id: str,
    customer_id: str,
) -> LookupOrderResult:
    """Look up an order scoped to ``customer_id``. Returns found=False if missing or mismatched."""
    stmt = (
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.refunds))
        .where(Order.id == order_id, Order.customer_id == customer_id)
    )
    order = (await session.execute(stmt)).scalar_one_or_none()
    if order is None:
        return LookupOrderResult(found=False, order=None)
    return LookupOrderResult(found=True, order=_to_order_info(order))


async def get_customer_history(
    session: AsyncSession,
    *,
    customer_id: str,
    now: datetime | None = None,
) -> CustomerHistoryResult:
    """Return last 90 days of orders, refunds, and tickets for ``customer_id``."""
    current_time = now or datetime.now(UTC)
    cutoff_90d = current_time - timedelta(days=90)
    cutoff_30d = current_time - timedelta(days=30)

    orders_stmt = (
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.refunds))
        .where(Order.customer_id == customer_id, Order.placed_at >= cutoff_90d)
        .order_by(Order.placed_at.desc())
    )
    orders = list((await session.execute(orders_stmt)).scalars().all())

    refunds_stmt = (
        select(Refund)
        .join(Order, Refund.order_id == Order.id)
        .where(Order.customer_id == customer_id, Refund.created_at >= cutoff_90d)
        .order_by(Refund.created_at.desc())
    )
    refunds = list((await session.execute(refunds_stmt)).scalars().all())

    tickets_stmt = (
        select(Ticket)
        .where(Ticket.customer_id == customer_id, Ticket.created_at >= cutoff_90d)
        .order_by(Ticket.created_at.desc())
    )
    tickets = list((await session.execute(tickets_stmt)).scalars().all())

    recent_30d_stmt = (
        select(func.count(Refund.id))
        .join(Order, Refund.order_id == Order.id)
        .where(Order.customer_id == customer_id, Refund.created_at >= cutoff_30d)
    )
    recent_refund_count_30d = int((await session.execute(recent_30d_stmt)).scalar_one() or 0)

    return CustomerHistoryResult(
        customer_id=customer_id,
        orders=[_to_order_info(o) for o in orders],
        refunds=[
            RefundSummary(
                refund_id=r.id,
                order_id=r.order_id,
                amount_paise=r.amount_paise,
                reason=r.reason,
                created_at=r.created_at,
            )
            for r in refunds
        ],
        tickets=[
            TicketSummary(
                ticket_id=t.id,
                status=t.status,
                intent=t.intent,
                outcome=t.outcome,
                created_at=t.created_at,
            )
            for t in tickets
        ],
        recent_refund_count_30d=recent_refund_count_30d,
    )


async def get_shipment_status(
    session: AsyncSession,
    *,
    order_id: str,
    customer_id: str,
) -> ShipmentStatusResult:
    """Return mocked carrier shipment status for an order owned by ``customer_id``."""
    stmt = (
        select(Shipment)
        .join(Order, Shipment.order_id == Order.id)
        .where(Order.id == order_id, Order.customer_id == customer_id)
    )
    shipment = (await session.execute(stmt)).scalar_one_or_none()
    if shipment is None:
        return ShipmentStatusResult(found=False, order_id=order_id)

    return ShipmentStatusResult(
        found=True,
        order_id=order_id,
        carrier=shipment.carrier,
        tracking_number=shipment.tracking_number,
        status=shipment.status,
        last_location=shipment.last_location,
        updated_at=shipment.updated_at,
    )


async def check_refund_eligibility(
    session: AsyncSession,
    *,
    order_id: str,
    customer_id: str,
    amount_paise: int | None = None,
    is_damaged: bool = False,
    now: datetime | None = None,
) -> RefundEligibilityResult:
    """Advisory wrapper over ``policy.check_refund_eligibility`` scoped to ``customer_id``."""
    current_time = now or datetime.now(UTC)
    stmt = (
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.refunds))
        .where(Order.id == order_id, Order.customer_id == customer_id)
    )
    order = (await session.execute(stmt)).scalar_one_or_none()
    if order is None:
        return RefundEligibilityResult(
            found=False,
            eligible=False,
            code="ORDER_NOT_FOUND",
            reason="Order not found for this customer.",
        )

    cutoff_30d = current_time - timedelta(days=30)
    vel_stmt = (
        select(func.count(Refund.id))
        .join(Order, Refund.order_id == Order.id)
        .where(Order.customer_id == customer_id, Refund.created_at >= cutoff_30d)
    )
    recent_refunds = int((await session.execute(vel_stmt)).scalar_one() or 0)

    refunded = sum(r.amount_paise for r in order.refunds)
    snapshot = OrderSnapshot(
        order_id=order.id,
        customer_id=order.customer_id,
        status=order.status,
        placed_at=order.placed_at,
        delivered_at=order.delivered_at,
        estimated_delivery_at=order.estimated_delivery_at,
        total_paise=order.total_paise,
        already_refunded_paise=refunded,
        item_tags=[list(item.tags) for item in order.items],
    )
    requested = amount_paise if amount_paise is not None else snapshot.refundable_remaining_paise
    decision = evaluate_refund_policy(
        snapshot,
        customer_id=customer_id,
        amount_paise=requested,
        is_damaged=is_damaged,
        recent_refund_count_30d=recent_refunds,
        now=current_time,
    )
    return RefundEligibilityResult(
        found=True,
        eligible=decision.allowed,
        requires_approval=decision.requires_approval,
        escalate=decision.escalate,
        code=decision.code,
        reason=decision.reason,
    )
