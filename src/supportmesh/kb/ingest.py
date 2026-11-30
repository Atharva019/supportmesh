"""Knowledge-base markdown ingestion into ``kb_chunks``."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from supportmesh.db.models import KBChunk
from supportmesh.kb.embeddings import Embedder, get_embedder


@dataclass(frozen=True)
class ParsedKBDoc:
    """Parsed KB markdown document with front matter."""

    doc_id: str
    title: str
    effective_date: date
    body: str


def parse_kb_markdown(path: Path) -> ParsedKBDoc:
    """Parse YAML front matter and markdown body from a KB file."""
    raw = path.read_text(encoding="utf-8")
    if not raw.startswith("---"):
        raise ValueError(f"KB file {path} is missing YAML front matter")

    parts = raw.split("---", maxsplit=2)
    if len(parts) < 3:
        raise ValueError(f"KB file {path} has malformed YAML front matter")

    meta: dict[str, str] = {}
    for line in parts[1].strip().splitlines():
        if ":" in line:
            key, val = line.split(":", maxsplit=1)
            meta[key.strip()] = val.strip().strip("'\"")

    return ParsedKBDoc(
        doc_id=meta["doc_id"],
        title=meta["title"],
        effective_date=date.fromisoformat(meta["effective_date"]),
        body=parts[2].strip(),
    )


def chunk_markdown(body: str, *, max_chars: int = 600) -> list[str]:
    """Split markdown body into paragraph-aligned chunks up to ``max_chars``."""
    paragraphs = [p.strip() for p in body.split("\n\n") if p.strip()]
    chunks: list[str] = []
    current = ""
    for para in paragraphs:
        candidate = f"{current}\n\n{para}".strip() if current else para
        if len(candidate) <= max_chars:
            current = candidate
        else:
            if current:
                chunks.append(current)
            current = para
    if current:
        chunks.append(current)
    return chunks


async def ingest_kb_directory(
    session: AsyncSession,
    kb_dir: Path,
    *,
    embedder: Embedder | None = None,
) -> int:
    """Ingest all ``*.md`` files in ``kb_dir`` into ``kb_chunks`` idempotently.

    Clears existing rows in ``kb_chunks`` and inserts fresh chunks so re-running
    is repeatable and deterministic.
    """
    active_embedder = embedder or get_embedder()
    md_files = sorted(kb_dir.glob("*.md"))

    await session.execute(delete(KBChunk))

    rows_to_embed: list[tuple[str, ParsedKBDoc, str]] = []
    for path in md_files:
        doc = parse_kb_markdown(path)
        for idx, chunk_text in enumerate(chunk_markdown(doc.body)):
            chunk_id = f"{doc.doc_id}#c{idx}"
            text_for_embedding = f"{doc.title}\n{chunk_text}"
            rows_to_embed.append((chunk_id, doc, text_for_embedding))

    if not rows_to_embed:
        await session.flush()
        return 0

    vectors = await active_embedder.embed_texts([r[2] for r in rows_to_embed])
    for (chunk_id, doc, chunk_text), vec in zip(rows_to_embed, vectors, strict=True):
        session.add(
            KBChunk(
                id=chunk_id,
                doc_id=doc.doc_id,
                title=doc.title,
                effective_date=doc.effective_date,
                chunk_text=chunk_text,
                embedding=vec,
            )
        )

    await session.flush()
    return len(rows_to_embed)
