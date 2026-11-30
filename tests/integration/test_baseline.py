"""Integration tests for the single-agent baseline."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from supportmesh.baseline import run_baseline
from supportmesh.config import get_settings
from supportmesh.seed import seed_database


@pytest_asyncio.fixture
async def seeded_session() -> AsyncIterator[AsyncSession]:
    settings = get_settings()
    engine = create_async_engine(settings.database_url.get_secret_value())
    async with engine.connect() as conn:
        trans = await conn.begin()
        session = AsyncSession(bind=conn, expire_on_commit=False)
        try:
            await seed_database(session, commit=False)
            yield session
        finally:
            await session.close()
            await trans.rollback()
    await engine.dispose()


@pytest.mark.asyncio
async def test_baseline_resolves_eligible_damaged_item(seeded_session: AsyncSession) -> None:
    res = await run_baseline(
        seeded_session,
        ticket_id="T-BASE-1",
        customer_id="C-1001",
        message="My order O-5001 arrived damaged. Please refund ₹799.",
    )
    assert res.intent == "damaged_item"
    assert res.outcome == "resolved"
    assert res.executed_actions == [
        {"type": "issue_refund", "order_id": "O-5001", "amount_paise": 79_900}
    ]
    assert "O-5001" in res.final_reply
