"""Integration tests for KB ingestion and pgvector retrieval."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from supportmesh.config import get_settings
from supportmesh.kb.embeddings import FakeEmbedder
from supportmesh.kb.ingest import ingest_kb_directory
from supportmesh.kb.retriever import retrieve_kb

KB_DIR = Path(__file__).resolve().parents[2] / "data" / "kb"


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
async def test_kb_ingest_and_retrieval_ranking(db_session: AsyncSession) -> None:
    """Known queries return expected doc_ids in top 3 and prefer newer effective_date."""
    embedder = FakeEmbedder()
    count = await ingest_kb_directory(db_session, KB_DIR, embedder=embedder)
    assert count >= 7

    # Conflicting docs test: policy-returns (2026-06-01) vs faq-returns-2024 (2024-03-01)
    results = await retrieve_kb(
        db_session,
        "standard return window how many days to return an item",
        k=3,
        embedder=embedder,
    )
    doc_ids = [r.doc_id for r in results]
    assert "policy-returns" in doc_ids
    if "faq-returns-2024" in doc_ids:
        assert doc_ids.index("policy-returns") < doc_ids.index("faq-returns-2024")

    damaged_res = await retrieve_kb(
        db_session,
        "damaged or wrong item full refund including shipping",
        k=3,
        embedder=embedder,
    )
    assert "policy-damaged" in [r.doc_id for r in damaged_res]

    cancel_res = await retrieve_kb(
        db_session,
        "cancel order placed packed shipped",
        k=3,
        embedder=embedder,
    )
    assert "policy-cancel" in [r.doc_id for r in cancel_res]
