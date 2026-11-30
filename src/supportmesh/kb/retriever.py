"""pgvector similarity retriever for SupportMesh KB chunks."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from supportmesh.db.models import KBChunk
from supportmesh.kb.embeddings import Embedder, get_embedder


class RetrievedChunk(BaseModel):
    """A retrieved knowledge-base chunk with metadata and similarity score."""

    chunk_id: str
    doc_id: str
    title: str
    effective_date: date
    chunk_text: str
    score: float


async def retrieve_kb(
    session: AsyncSession,
    query: str,
    *,
    k: int = 3,
    embedder: Embedder | None = None,
) -> list[RetrievedChunk]:
    """Retrieve top-k KB chunks by cosine similarity, preferring newer effective_date.

    Fetches ``max(k * 3, 10)`` nearest chunks by pgvector cosine distance, then
    applies a small recency tie-breaker based on ``effective_date`` year/month so
    current policy documents rank ahead of superseded legacy FAQs.
    """
    active_embedder = embedder or get_embedder()
    [query_vec] = await active_embedder.embed_texts([query])

    distance_expr = KBChunk.embedding.cosine_distance(query_vec).label("distance")
    stmt = select(KBChunk, distance_expr).order_by(distance_expr).limit(max(k * 3, 10))
    rows = (await session.execute(stmt)).all()

    results: list[RetrievedChunk] = []
    for chunk, distance in rows:
        similarity = 1.0 - float(distance)
        results.append(
            RetrievedChunk(
                chunk_id=chunk.id,
                doc_id=chunk.doc_id,
                title=chunk.title,
                effective_date=chunk.effective_date,
                chunk_text=chunk.chunk_text,
                score=similarity,
            )
        )

    # Sort by similarity + small recency boost (up to +0.05 per year after 2024)
    # so newer authoritative policy docs outrank conflicting legacy FAQs.
    def _rank_key(item: RetrievedChunk) -> tuple[float, date]:
        years_since_2024 = max(0.0, (item.effective_date - date(2024, 1, 1)).days / 365.0)
        return (item.score + 0.05 * years_since_2024, item.effective_date)

    results.sort(key=_rank_key, reverse=True)
    return results[:k]
