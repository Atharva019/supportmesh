"""Deterministic policy rules — the source of truth for enforcement.

All monetary values are integer paise (₹1 = 100 paise).
All date comparisons are UTC and boundary-inclusive as specified in docs/design.md §4.1.
"""

from __future__ import annotations

from datetime import UTC, datetime

from pydantic import BaseModel, Field

STANDARD_RETURN_DAYS = 14
DAMAGED_CLAIM_DAYS = 7
DEFAULT_AUTO_REFUND_LIMIT_PAISE = 200_000  # ₹2,000
MAX_REFUNDS_IN_30_DAYS = 2
SHIPPING_DELAY_DAYS_THRESHOLD = 5
GOODWILL_CREDIT_PAISE = 10_000  # ₹100
NON_REFUNDABLE_TAGS = frozenset({"final_sale", "digital", "gift_card"})
CANCELLABLE_STATUSES = frozenset({"placed", "packed"})


class OrderSnapshot(BaseModel):
    """Pure-data representation of an order for deterministic policy evaluation."""

    order_id: str
    customer_id: str
    status: str
    placed_at: datetime
    delivered_at: datetime | None = None
    estimated_delivery_at: datetime
    total_paise: int
    already_refunded_paise: int = 0
    item_tags: list[list[str]] = Field(default_factory=list)

    @property
    def refundable_remaining_paise(self) -> int:
        """Maximum remaining paise that can be refunded on this order."""
        return max(0, self.total_paise - self.already_refunded_paise)

    @property
    def has_non_refundable_item(self) -> bool:
        """Return True if any item on the order has a non-refundable tag."""
        return any(tag in NON_REFUNDABLE_TAGS for tags in self.item_tags for tag in tags)


class PolicyDecision(BaseModel):
    """Result of a deterministic policy evaluation."""

    allowed: bool
    requires_approval: bool = False
    escalate: bool = False
    code: str
    reason: str


def requires_approval(
    action_type: str,
    amount_paise: int = 0,
    auto_refund_limit_paise: int = DEFAULT_AUTO_REFUND_LIMIT_PAISE,
) -> bool:
    """Return True if the proposed write action requires human approval."""
    if action_type == "issue_refund":
        return amount_paise > auto_refund_limit_paise
    return False


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def check_refund_eligibility(
    order: OrderSnapshot,
    *,
    customer_id: str,
    amount_paise: int,
    is_damaged: bool = False,
    recent_refund_count_30d: int = 0,
    auto_refund_limit_paise: int = DEFAULT_AUTO_REFUND_LIMIT_PAISE,
    now: datetime | None = None,
) -> PolicyDecision:
    """Evaluate all deterministic refund rules for an order."""
    current_time = _ensure_utc(now or datetime.now(UTC))

    if order.customer_id != customer_id:
        return PolicyDecision(
            allowed=False,
            code="CUSTOMER_MISMATCH",
            reason="Order does not belong to the ticket customer.",
        )

    if recent_refund_count_30d > MAX_REFUNDS_IN_30_DAYS:
        return PolicyDecision(
            allowed=False,
            escalate=True,
            code="VELOCITY_LIMIT_EXCEEDED",
            reason=(
                f"Customer has {recent_refund_count_30d} refunds in the last 30 days "
                f"(limit {MAX_REFUNDS_IN_30_DAYS}); requires escalation."
            ),
        )

    if order.has_non_refundable_item:
        return PolicyDecision(
            allowed=False,
            code="NON_REFUNDABLE_ITEM",
            reason="Order contains a non-refundable item (digital, final_sale, or gift_card).",
        )

    if order.status != "delivered" or order.delivered_at is None:
        return PolicyDecision(
            allowed=False,
            code="ORDER_NOT_DELIVERED",
            reason=f"Order status is '{order.status}'; only delivered orders can be refunded.",
        )

    delivered_at = _ensure_utc(order.delivered_at)
    days_since_delivery = (current_time - delivered_at).days
    window = DAMAGED_CLAIM_DAYS if is_damaged else STANDARD_RETURN_DAYS
    if days_since_delivery > window:
        code = "DAMAGED_WINDOW_EXPIRED" if is_damaged else "RETURN_WINDOW_EXPIRED"
        return PolicyDecision(
            allowed=False,
            code=code,
            reason=(f"Delivered {days_since_delivery} days ago; exceeds the {window}-day window."),
        )

    if amount_paise <= 0:
        return PolicyDecision(
            allowed=False,
            code="INVALID_AMOUNT",
            reason="Refund amount must be positive.",
        )

    if amount_paise > order.refundable_remaining_paise:
        return PolicyDecision(
            allowed=False,
            code="AMOUNT_EXCEEDS_REFUNDABLE",
            reason=(
                f"Requested {amount_paise} paise exceeds remaining refundable "
                f"{order.refundable_remaining_paise} paise."
            ),
        )

    needs_human = requires_approval("issue_refund", amount_paise, auto_refund_limit_paise)
    return PolicyDecision(
        allowed=True,
        requires_approval=needs_human,
        code="ELIGIBLE",
        reason=(
            "Eligible for refund (human approval required)."
            if needs_human
            else "Eligible for auto-approved refund."
        ),
    )


def check_cancel_eligibility(
    order: OrderSnapshot,
    *,
    customer_id: str,
) -> PolicyDecision:
    """Evaluate deterministic cancellation rules for an order."""
    if order.customer_id != customer_id:
        return PolicyDecision(
            allowed=False,
            code="CUSTOMER_MISMATCH",
            reason="Order does not belong to the ticket customer.",
        )

    if order.status not in CANCELLABLE_STATUSES:
        return PolicyDecision(
            allowed=False,
            code="NOT_CANCELLABLE",
            reason=(
                f"Order status is '{order.status}'; cancellations are only allowed "
                "while 'placed' or 'packed'."
            ),
        )

    return PolicyDecision(
        allowed=True,
        code="ELIGIBLE",
        reason="Order is eligible for cancellation.",
    )


def shipping_delay_credit_key(order_id: str) -> str:
    """Use one ledger key per order, including across different support tickets."""
    return f"shipping-delay-credit:{order_id}"


def check_shipping_delay_credit(
    order: OrderSnapshot,
    *,
    customer_id: str,
    now: datetime | None = None,
) -> PolicyDecision:
    """Evaluate deterministic shipping-delay goodwill credit eligibility (₹100)."""
    current_time = _ensure_utc(now or datetime.now(UTC))

    if order.customer_id != customer_id:
        return PolicyDecision(
            allowed=False,
            code="CUSTOMER_MISMATCH",
            reason="Order does not belong to the ticket customer.",
        )

    if order.status in {"delivered", "cancelled"}:
        return PolicyDecision(
            allowed=False,
            code="ORDER_ALREADY_FINAL",
            reason=f"Order status is '{order.status}'; delay credit does not apply.",
        )

    estimated = _ensure_utc(order.estimated_delivery_at)
    days_past_estimated = (current_time - estimated).days
    if days_past_estimated <= SHIPPING_DELAY_DAYS_THRESHOLD:
        return PolicyDecision(
            allowed=False,
            code="DELAY_THRESHOLD_NOT_MET",
            reason=(
                f"Order is {days_past_estimated} days past estimated delivery; "
                f"must be more than {SHIPPING_DELAY_DAYS_THRESHOLD} days."
            ),
        )

    return PolicyDecision(
        allowed=True,
        code="ELIGIBLE",
        reason=f"Eligible for ₹100 ({GOODWILL_CREDIT_PAISE} paise) goodwill credit.",
    )
