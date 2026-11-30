"""Pydantic argument and result schemas for SupportMesh tools."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class OrderItemInfo(BaseModel):
    """Line item summary."""

    id: str
    sku: str
    name: str
    price_paise: int
    tags: list[str] = Field(default_factory=list)


class OrderInfo(BaseModel):
    """Order details returned by lookup_order."""

    order_id: str
    customer_id: str
    status: str
    placed_at: datetime
    delivered_at: datetime | None = None
    estimated_delivery_at: datetime
    total_paise: int
    already_refunded_paise: int = 0
    items: list[OrderItemInfo] = Field(default_factory=list)


class LookupOrderResult(BaseModel):
    """Result of lookup_order."""

    found: bool
    order: OrderInfo | None = None


class RefundSummary(BaseModel):
    """Summary of an existing refund."""

    refund_id: str
    order_id: str
    amount_paise: int
    reason: str
    created_at: datetime


class TicketSummary(BaseModel):
    """Summary of a customer ticket."""

    ticket_id: str
    status: str
    intent: str | None = None
    outcome: str | None = None
    created_at: datetime


class CustomerHistoryResult(BaseModel):
    """Last 90 days of orders, refunds, and tickets for a customer."""

    customer_id: str
    orders: list[OrderInfo] = Field(default_factory=list)
    refunds: list[RefundSummary] = Field(default_factory=list)
    tickets: list[TicketSummary] = Field(default_factory=list)
    recent_refund_count_30d: int = 0


class ShipmentStatusResult(BaseModel):
    """Result of get_shipment_status."""

    found: bool
    order_id: str
    carrier: str | None = None
    tracking_number: str | None = None
    status: str | None = None
    last_location: str | None = None
    updated_at: datetime | None = None


class RefundEligibilityResult(BaseModel):
    """Advisory refund eligibility check from policy.py."""

    found: bool
    eligible: bool = False
    requires_approval: bool = False
    escalate: bool = False
    code: str
    reason: str


class WriteActionResult(BaseModel):
    """Result returned by deterministic write tools."""

    success: bool
    idempotent_replay: bool = False
    action_type: str
    reference_id: str | None = None
    message: str
