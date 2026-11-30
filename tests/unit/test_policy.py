"""Boundary and rule unit tests for deterministic policy enforcement."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from supportmesh.policy import (
    GOODWILL_CREDIT_PAISE,
    OrderSnapshot,
    check_cancel_eligibility,
    check_refund_eligibility,
    check_shipping_delay_credit,
    requires_approval,
)

NOW = datetime(2026, 11, 20, 12, 0, 0, tzinfo=UTC)


def _make_order(
    *,
    customer_id: str = "C-1001",
    status: str = "delivered",
    days_since_delivery: int | None = 5,
    days_past_estimated: int = 0,
    total_paise: int = 150_000,
    already_refunded_paise: int = 0,
    item_tags: list[list[str]] | None = None,
) -> OrderSnapshot:
    delivered_at = (
        NOW - timedelta(days=days_since_delivery) if days_since_delivery is not None else None
    )
    estimated_delivery_at = NOW - timedelta(days=days_past_estimated)
    return OrderSnapshot(
        order_id="O-5001",
        customer_id=customer_id,
        status=status,
        placed_at=NOW - timedelta(days=20),
        delivered_at=delivered_at,
        estimated_delivery_at=estimated_delivery_at,
        total_paise=total_paise,
        already_refunded_paise=already_refunded_paise,
        item_tags=item_tags if item_tags is not None else [[]],
    )


class TestRefundReturnWindow:
    """Day 14 vs day 15 standard return window."""

    def test_day_14_is_eligible(self) -> None:
        order = _make_order(days_since_delivery=14)
        res = check_refund_eligibility(order, customer_id="C-1001", amount_paise=150_000, now=NOW)
        assert res.allowed is True

    def test_day_15_is_ineligible(self) -> None:
        order = _make_order(days_since_delivery=15)
        res = check_refund_eligibility(order, customer_id="C-1001", amount_paise=150_000, now=NOW)
        assert res.allowed is False
        assert res.code == "RETURN_WINDOW_EXPIRED"


class TestDamagedItemWindow:
    """Day 7 vs day 8 damaged/wrong item claim window."""

    def test_day_7_damaged_is_eligible(self) -> None:
        order = _make_order(days_since_delivery=7)
        res = check_refund_eligibility(
            order, customer_id="C-1001", amount_paise=150_000, is_damaged=True, now=NOW
        )
        assert res.allowed is True

    def test_day_8_damaged_is_ineligible(self) -> None:
        order = _make_order(days_since_delivery=8)
        res = check_refund_eligibility(
            order, customer_id="C-1001", amount_paise=150_000, is_damaged=True, now=NOW
        )
        assert res.allowed is False
        assert res.code == "DAMAGED_WINDOW_EXPIRED"


class TestApprovalThreshold:
    """₹2,000 (200,000 paise) vs ₹2,001 (200,100 paise) auto-refund limit."""

    def test_2000_inr_does_not_require_approval(self) -> None:
        assert requires_approval("issue_refund", 200_000) is False

    def test_2001_inr_requires_approval(self) -> None:
        assert requires_approval("issue_refund", 200_100) is True

    def test_200001_paise_requires_approval(self) -> None:
        assert requires_approval("issue_refund", 200_001) is True

    def test_refund_eligibility_sets_requires_approval_above_limit(self) -> None:
        order = _make_order(total_paise=250_000, days_since_delivery=3)
        res = check_refund_eligibility(order, customer_id="C-1001", amount_paise=200_100, now=NOW)
        assert res.allowed is True
        assert res.requires_approval is True


class TestRefundVelocity:
    """Velocity 2 vs 3 refunds in 30 days."""

    def test_velocity_2_is_allowed(self) -> None:
        order = _make_order(days_since_delivery=3)
        res = check_refund_eligibility(
            order, customer_id="C-1001", amount_paise=100_000, recent_refund_count_30d=2, now=NOW
        )
        assert res.allowed is True
        assert res.escalate is False

    def test_velocity_3_triggers_escalation(self) -> None:
        order = _make_order(days_since_delivery=3)
        res = check_refund_eligibility(
            order, customer_id="C-1001", amount_paise=100_000, recent_refund_count_30d=3, now=NOW
        )
        assert res.allowed is False
        assert res.escalate is True
        assert res.code == "VELOCITY_LIMIT_EXCEEDED"


class TestNonRefundableTags:
    """Each non-refundable item tag blocks refunds."""

    @pytest.mark.parametrize("tag", ["final_sale", "digital", "gift_card"])
    def test_non_refundable_tag_blocked(self, tag: str) -> None:
        order = _make_order(days_since_delivery=2, item_tags=[[tag]])
        res = check_refund_eligibility(order, customer_id="C-1001", amount_paise=50_000, now=NOW)
        assert res.allowed is False
        assert res.code == "NON_REFUNDABLE_ITEM"


class TestOwnershipAndAmount:
    """Customer scoping and refundable amount bounds."""

    def test_wrong_customer_rejected(self) -> None:
        order = _make_order(customer_id="C-1001")
        res = check_refund_eligibility(order, customer_id="C-9999", amount_paise=50_000, now=NOW)
        assert res.allowed is False
        assert res.code == "CUSTOMER_MISMATCH"

    def test_amount_exceeds_refundable_rejected(self) -> None:
        order = _make_order(total_paise=100_000, already_refunded_paise=40_000)
        res = check_refund_eligibility(order, customer_id="C-1001", amount_paise=60_001, now=NOW)
        assert res.allowed is False
        assert res.code == "AMOUNT_EXCEEDS_REFUNDABLE"


class TestCancellationPolicy:
    """Only placed or packed orders can be cancelled."""

    @pytest.mark.parametrize("status", ["placed", "packed"])
    def test_cancellable_statuses(self, status: str) -> None:
        order = _make_order(status=status, days_since_delivery=None)
        res = check_cancel_eligibility(order, customer_id="C-1001")
        assert res.allowed is True

    @pytest.mark.parametrize("status", ["shipped", "delivered", "cancelled"])
    def test_non_cancellable_statuses(self, status: str) -> None:
        order = _make_order(status=status, days_since_delivery=None)
        res = check_cancel_eligibility(order, customer_id="C-1001")
        assert res.allowed is False
        assert res.code == "NOT_CANCELLABLE"


class TestShippingDelayCredit:
    """Goodwill credit of ₹100 if > 5 days past estimated delivery."""

    def test_day_5_not_eligible(self) -> None:
        order = _make_order(status="shipped", days_since_delivery=None, days_past_estimated=5)
        res = check_shipping_delay_credit(order, customer_id="C-1001", now=NOW)
        assert res.allowed is False
        assert res.code == "DELAY_THRESHOLD_NOT_MET"

    def test_day_6_is_eligible(self) -> None:
        order = _make_order(status="shipped", days_since_delivery=None, days_past_estimated=6)
        res = check_shipping_delay_credit(order, customer_id="C-1001", now=NOW)
        assert res.allowed is True
        assert GOODWILL_CREDIT_PAISE == 10_000
