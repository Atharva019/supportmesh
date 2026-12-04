"""Integration tests for scoped read tools and idempotent write tools."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from supportmesh.config import get_settings
from supportmesh.db.models import Customer, Order, OrderItem, Refund, Shipment
from supportmesh.redact import redact_text
from supportmesh.tools.read_tools import (
    check_refund_eligibility,
    get_customer_history,
    get_shipment_status,
    lookup_order,
)
from supportmesh.tools.write_tools import cancel_order, issue_credit, issue_refund


@pytest_asyncio.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    """Provide an isolated async session rolled back after each test."""
    settings = get_settings()
    engine = create_async_engine(settings.database_url.get_secret_value())
    async with engine.connect() as conn:
        trans = await conn.begin()
        session = AsyncSession(bind=conn, expire_on_commit=False)
        try:
            yield session
        finally:
            await session.close()
            await trans.rollback()
    await engine.dispose()


@pytest.mark.asyncio
async def test_cross_customer_tool_access_returns_nothing(db_session: AsyncSession) -> None:
    """Customer B cannot look up Customer A's order, shipment, or eligibility."""
    now = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
    db_session.add_all(
        [
            Customer(id="TEST-C1", name="Alice Test", email="alice.test@example.test"),
            Customer(id="TEST-C2", name="Bob Test", email="bob.test@example.test"),
            Order(
                id="TEST-O1",
                customer_id="TEST-C1",
                status="delivered",
                placed_at=now - timedelta(days=10),
                delivered_at=now - timedelta(days=3),
                estimated_delivery_at=now - timedelta(days=4),
                total_paise=120_000,
            ),
            OrderItem(
                id="TEST-OI1",
                order_id="TEST-O1",
                sku="SKU-1",
                name="Cotton Shirt",
                price_paise=120_000,
                tags=[],
            ),
            Shipment(
                id="TEST-S1",
                order_id="TEST-O1",
                carrier="Delhivery",
                tracking_number="TRK123",
                status="delivered",
                last_location="Bengaluru",
                updated_at=now - timedelta(days=3),
            ),
        ]
    )
    await db_session.flush()

    # Owner can access
    own_order = await lookup_order(db_session, order_id="TEST-O1", customer_id="TEST-C1")
    assert own_order.found is True
    assert own_order.order is not None

    # Other customer gets nothing
    other_order = await lookup_order(db_session, order_id="TEST-O1", customer_id="TEST-C2")
    assert other_order.found is False
    assert other_order.order is None

    other_ship = await get_shipment_status(db_session, order_id="TEST-O1", customer_id="TEST-C2")
    assert other_ship.found is False

    other_elig = await check_refund_eligibility(
        db_session, order_id="TEST-O1", customer_id="TEST-C2", now=now
    )
    assert other_elig.found is False
    assert other_elig.eligible is False

    bob_hist = await get_customer_history(db_session, customer_id="TEST-C2", now=now)
    assert bob_hist.orders == []


@pytest.mark.asyncio
async def test_issue_refund_idempotency_creates_one_row(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Calling issue_refund twice with the same idempotency_key creates exactly one row."""
    monkeypatch.setattr(
        "supportmesh.tools.write_tools.uuid",
        SimpleNamespace(uuid4=lambda: UUID("12345678-9012-4000-8000-000000000000")),
    )
    now = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
    db_session.add_all(
        [
            Customer(id="TEST-C3", name="Carol Test", email="carol.test@example.test"),
            Order(
                id="TEST-O3",
                customer_id="TEST-C3",
                status="delivered",
                placed_at=now - timedelta(days=8),
                delivered_at=now - timedelta(days=2),
                estimated_delivery_at=now - timedelta(days=3),
                total_paise=90_000,
            ),
        ]
    )
    await db_session.flush()

    key = "idem-refund-test-o3-1"
    r1 = await issue_refund(
        db_session,
        order_id="TEST-O3",
        amount_paise=90_000,
        reason="Damaged item",
        idempotency_key=key,
    )
    r2 = await issue_refund(
        db_session,
        order_id="TEST-O3",
        amount_paise=90_000,
        reason="Damaged item",
        idempotency_key=key,
    )

    assert r1.success is True
    assert r1.idempotent_replay is False
    assert r2.success is True
    assert r2.idempotent_replay is True
    assert r1.reference_id == r2.reference_id
    assert redact_text(r1.message) == r1.message

    count = (
        await db_session.execute(select(func.count(Refund.id)).where(Refund.order_id == "TEST-O3"))
    ).scalar_one()
    assert count == 1


@pytest.mark.asyncio
async def test_issue_credit_and_cancel_order_idempotency(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """issue_credit and cancel_order are idempotent on replay."""
    monkeypatch.setattr(
        "supportmesh.tools.write_tools.uuid",
        SimpleNamespace(uuid4=lambda: UUID("12345678-9012-4000-8000-000000000000")),
    )
    now = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
    db_session.add_all(
        [
            Customer(id="TEST-C4", name="Dev Test", email="dev.test@example.test"),
            Order(
                id="TEST-O4",
                customer_id="TEST-C4",
                status="packed",
                placed_at=now - timedelta(days=1),
                delivered_at=None,
                estimated_delivery_at=now + timedelta(days=3),
                total_paise=50_000,
            ),
        ]
    )
    await db_session.flush()

    c1 = await issue_credit(
        db_session,
        customer_id="TEST-C4",
        amount_paise=10_000,
        reason="Shipping delay",
        idempotency_key="idem-credit-c4-1",
    )
    c2 = await issue_credit(
        db_session,
        customer_id="TEST-C4",
        amount_paise=10_000,
        reason="Shipping delay",
        idempotency_key="idem-credit-c4-1",
    )
    assert c1.success is True and c1.idempotent_replay is False
    assert c2.success is True and c2.idempotent_replay is True
    assert c1.reference_id == c2.reference_id
    assert redact_text(c1.message) == c1.message

    x1 = await cancel_order(db_session, order_id="TEST-O4", idempotency_key="idem-cancel-o4")
    x2 = await cancel_order(db_session, order_id="TEST-O4", idempotency_key="idem-cancel-o4")
    assert x1.success is True and x1.idempotent_replay is False
    assert x2.success is True and x2.idempotent_replay is True
