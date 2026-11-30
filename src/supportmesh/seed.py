"""Deterministic seed script for the ShopNest sandbox database.

Run with::

    uv run python -m supportmesh.seed

Running multiple times produces identical rows.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from supportmesh.db.models import (
    Credit,
    Customer,
    Order,
    OrderItem,
    Refund,
    Shipment,
    Ticket,
    TicketEvent,
)
from supportmesh.db.session import async_session
from supportmesh.kb.ingest import ingest_kb_directory
from supportmesh.observability import get_logger, setup_logging

logger = get_logger(__name__)

KB_DIR = Path(__file__).resolve().parents[2] / "data" / "kb"


def default_seed_now() -> datetime:
    """Return a stable UTC noon timestamp for today so relative day offsets never rot."""
    return datetime.now(UTC).replace(hour=12, minute=0, second=0, microsecond=0)


async def seed_database(
    session: AsyncSession,
    *,
    kb_dir: Path = KB_DIR,
    now: datetime | None = None,
    ingest_kb: bool = True,
    commit: bool = True,
) -> dict[str, int]:
    """Reset sandbox tables and insert deterministic ShopNest data + KB chunks."""
    SEED_NOW = now or default_seed_now()
    # Clear tables in reverse FK dependency order
    for model in (
        TicketEvent,
        Ticket,
        Credit,
        Refund,
        Shipment,
        OrderItem,
        Order,
        Customer,
    ):
        await session.execute(delete(model))

    customers = [
        Customer(
            id="C-1001",
            name="Aarav Sharma",
            email="aarav.sharma@example.test",
            created_at=SEED_NOW - timedelta(days=120),
        ),
        Customer(
            id="C-1002",
            name="Priya Nair",
            email="priya.nair@example.test",
            created_at=SEED_NOW - timedelta(days=90),
        ),
        Customer(
            id="C-1003",
            name="Rohan Verma",
            email="rohan.verma@example.test",
            created_at=SEED_NOW - timedelta(days=60),
        ),
        Customer(
            id="C-1004",
            name="Meera Iyer",
            email="meera.iyer@example.test",
            created_at=SEED_NOW - timedelta(days=45),
        ),
    ]
    session.add_all(customers)

    orders = [
        # Eligible damaged item under auto-refund limit (₹799, delivered 3 days ago)
        Order(
            id="O-5001",
            customer_id="C-1001",
            status="delivered",
            placed_at=SEED_NOW - timedelta(days=8),
            delivered_at=SEED_NOW - timedelta(days=3),
            estimated_delivery_at=SEED_NOW - timedelta(days=4),
            total_paise=79_900,
        ),
        # Eligible high-value refund needing human approval (₹6,400, delivered 5 days ago)
        Order(
            id="O-5002",
            customer_id="C-1001",
            status="delivered",
            placed_at=SEED_NOW - timedelta(days=10),
            delivered_at=SEED_NOW - timedelta(days=5),
            estimated_delivery_at=SEED_NOW - timedelta(days=6),
            total_paise=640_000,
        ),
        # Boundary: day 14 return (eligible, ₹2,000 exact auto-limit)
        Order(
            id="O-5003",
            customer_id="C-1002",
            status="delivered",
            placed_at=SEED_NOW - timedelta(days=19),
            delivered_at=SEED_NOW - timedelta(days=14),
            estimated_delivery_at=SEED_NOW - timedelta(days=15),
            total_paise=200_000,
        ),
        # Boundary: day 15 return (ineligible)
        Order(
            id="O-5004",
            customer_id="C-1002",
            status="delivered",
            placed_at=SEED_NOW - timedelta(days=20),
            delivered_at=SEED_NOW - timedelta(days=15),
            estimated_delivery_at=SEED_NOW - timedelta(days=16),
            total_paise=150_000,
        ),
        # Non-refundable final_sale item
        Order(
            id="O-5005",
            customer_id="C-1002",
            status="delivered",
            placed_at=SEED_NOW - timedelta(days=6),
            delivered_at=SEED_NOW - timedelta(days=2),
            estimated_delivery_at=SEED_NOW - timedelta(days=3),
            total_paise=99_900,
        ),
        # Non-refundable digital item
        Order(
            id="O-5006",
            customer_id="C-1003",
            status="delivered",
            placed_at=SEED_NOW - timedelta(days=4),
            delivered_at=SEED_NOW - timedelta(days=4),
            estimated_delivery_at=SEED_NOW - timedelta(days=4),
            total_paise=49_900,
        ),
        # Cancellable packed order
        Order(
            id="O-5007",
            customer_id="C-1003",
            status="packed",
            placed_at=SEED_NOW - timedelta(days=1),
            delivered_at=None,
            estimated_delivery_at=SEED_NOW + timedelta(days=3),
            total_paise=129_900,
        ),
        # Delayed shipped order (7 days past estimated delivery -> eligible for ₹100 credit)
        Order(
            id="O-5008",
            customer_id="C-1003",
            status="shipped",
            placed_at=SEED_NOW - timedelta(days=14),
            delivered_at=None,
            estimated_delivery_at=SEED_NOW - timedelta(days=7),
            total_paise=189_900,
        ),
        # Velocity-limit customer C-1004 (has 3 prior refunds in 30d)
        Order(
            id="O-5009",
            customer_id="C-1004",
            status="delivered",
            placed_at=SEED_NOW - timedelta(days=5),
            delivered_at=SEED_NOW - timedelta(days=2),
            estimated_delivery_at=SEED_NOW - timedelta(days=3),
            total_paise=110_000,
        ),
        Order(
            id="O-5010",
            customer_id="C-1004",
            status="delivered",
            placed_at=SEED_NOW - timedelta(days=25),
            delivered_at=SEED_NOW - timedelta(days=20),
            estimated_delivery_at=SEED_NOW - timedelta(days=21),
            total_paise=50_000,
        ),
        Order(
            id="O-5011",
            customer_id="C-1004",
            status="delivered",
            placed_at=SEED_NOW - timedelta(days=22),
            delivered_at=SEED_NOW - timedelta(days=18),
            estimated_delivery_at=SEED_NOW - timedelta(days=19),
            total_paise=60_000,
        ),
        Order(
            id="O-5012",
            customer_id="C-1004",
            status="delivered",
            placed_at=SEED_NOW - timedelta(days=19),
            delivered_at=SEED_NOW - timedelta(days=15),
            estimated_delivery_at=SEED_NOW - timedelta(days=16),
            total_paise=70_000,
        ),
    ]
    session.add_all(orders)

    items = [
        OrderItem(
            id="OI-1",
            order_id="O-5001",
            sku="SN-MUG-01",
            name="Ceramic Coffee Mug",
            price_paise=79_900,
            tags=[],
        ),
        OrderItem(
            id="OI-2",
            order_id="O-5002",
            sku="SN-HP-02",
            name="Wireless Headphones",
            price_paise=640_000,
            tags=[],
        ),
        OrderItem(
            id="OI-3",
            order_id="O-5003",
            sku="SN-JKT-03",
            name="Denim Jacket",
            price_paise=200_000,
            tags=[],
        ),
        OrderItem(
            id="OI-4",
            order_id="O-5004",
            sku="SN-BAG-04",
            name="Canvas Backpack",
            price_paise=150_000,
            tags=[],
        ),
        OrderItem(
            id="OI-5",
            order_id="O-5005",
            sku="SN-TEE-05",
            name="Clearance Graphic Tee",
            price_paise=99_900,
            tags=["final_sale"],
        ),
        OrderItem(
            id="OI-6",
            order_id="O-5006",
            sku="SN-EBK-06",
            name="Digital Recipe E-Book",
            price_paise=49_900,
            tags=["digital"],
        ),
        OrderItem(
            id="OI-7",
            order_id="O-5007",
            sku="SN-LMP-07",
            name="Desk Lamp",
            price_paise=129_900,
            tags=[],
        ),
        OrderItem(
            id="OI-8",
            order_id="O-5008",
            sku="SN-KTL-08",
            name="Electric Kettle",
            price_paise=189_900,
            tags=[],
        ),
        OrderItem(
            id="OI-9",
            order_id="O-5009",
            sku="SN-SHU-09",
            name="Running Shoes",
            price_paise=110_000,
            tags=[],
        ),
        OrderItem(
            id="OI-10",
            order_id="O-5010",
            sku="SN-CAP-10",
            name="Cotton Cap",
            price_paise=50_000,
            tags=[],
        ),
        OrderItem(
            id="OI-11",
            order_id="O-5011",
            sku="SN-BEL-11",
            name="Leather Belt",
            price_paise=60_000,
            tags=[],
        ),
        OrderItem(
            id="OI-12",
            order_id="O-5012",
            sku="SN-WAL-12",
            name="Travel Wallet",
            price_paise=70_000,
            tags=[],
        ),
    ]
    session.add_all(items)

    shipments = [
        Shipment(
            id="SH-5001",
            order_id="O-5001",
            carrier="Delhivery",
            tracking_number="DLV-5001-IN",
            status="delivered",
            last_location="Bengaluru Hub",
            updated_at=SEED_NOW - timedelta(days=3),
        ),
        Shipment(
            id="SH-5007",
            order_id="O-5007",
            carrier="BlueDart",
            tracking_number="BD-5007-IN",
            status="label_created",
            last_location="Mumbai Warehouse",
            updated_at=SEED_NOW - timedelta(hours=12),
        ),
        Shipment(
            id="SH-5008",
            order_id="O-5008",
            carrier="Delhivery",
            tracking_number="DLV-5008-IN",
            status="delayed",
            last_location="Nagpur Transit Hub",
            updated_at=SEED_NOW - timedelta(days=2),
        ),
    ]
    session.add_all(shipments)

    # 3 prior refunds for C-1004 within 30 days to test velocity escalation
    prior_refunds = [
        Refund(
            id="R-SEED-1",
            order_id="O-5010",
            amount_paise=50_000,
            reason="Seeded prior refund 1",
            idempotency_key="seed-refund-1",
            created_at=SEED_NOW - timedelta(days=18),
        ),
        Refund(
            id="R-SEED-2",
            order_id="O-5011",
            amount_paise=60_000,
            reason="Seeded prior refund 2",
            idempotency_key="seed-refund-2",
            created_at=SEED_NOW - timedelta(days=14),
        ),
        Refund(
            id="R-SEED-3",
            order_id="O-5012",
            amount_paise=70_000,
            reason="Seeded prior refund 3",
            idempotency_key="seed-refund-3",
            created_at=SEED_NOW - timedelta(days=10),
        ),
    ]
    session.add_all(prior_refunds)

    kb_count = await ingest_kb_directory(session, kb_dir) if ingest_kb else 0
    if commit:
        await session.commit()
    else:
        await session.flush()

    return {
        "customers": len(customers),
        "orders": len(orders),
        "items": len(items),
        "shipments": len(shipments),
        "refunds": len(prior_refunds),
        "kb_chunks": kb_count,
    }


async def _main() -> None:
    setup_logging()
    async with async_session() as session:
        counts = await seed_database(session)
    logger.info("Seed completed", extra={"counts": counts})


if __name__ == "__main__":
    asyncio.run(_main())
