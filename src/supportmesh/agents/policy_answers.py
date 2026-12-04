"""Exact, single-topic FAQ answers from the reviewed ShopNest KB release."""

from datetime import UTC, date, datetime
from hashlib import sha256

from sqlalchemy.ext.asyncio import AsyncSession

from supportmesh.agents.request_kind import standard_window_question
from supportmesh.db.models import KBChunk
from supportmesh.state import Resolution

# The chunk and section are pinned together so a new KB release falls back to retrieval
# until its answer boundaries have been reviewed.
_REVIEWED_CHUNKS = {
    "policy-returns#c0": (
        "2026-06-01",
        "9a819b109c2153dea1665aad048e75757db60377c0eb05585a4e2ad715a71a7e",
    ),
    "policy-damaged#c0": (
        "2026-06-01",
        "37c66de4a71114b5ab3a4e4582350a1dba9b4aa51ffeaa3b09fd0325ddc481e1",
    ),
    "policy-shipping#c0": (
        "2026-06-01",
        "c8acfd33a4bc88cfc2cd6fee4b98da9bdbbb4f7ff144f9e35d997be5893ff6fa",
    ),
    "policy-festival-2025#c0": (
        "2025-10-15",
        "79b9b37d03631233da0faf97c9fbcdc45c13d28aed5e88d408aaa6f8de3faa15",
    ),
}
_OTHER_QUESTIONS = {
    "how long do i have to report a damaged item": (
        "policy-damaged#c0",
        "Damaged or Wrong Item Claims",
    ),
    "what was the return window for standard apparel bought during the 2025 diwali sale": (
        "policy-festival-2025#c0",
        "Festival Sale Exception (2025)",
    ),
    "what is the shipping delay credit policy": (
        "policy-shipping#c0",
        "Shipping Delay Goodwill Credit",
    ),
}


def reviewed_section(text: str) -> tuple[str, str] | None:
    if standard_window_question(text):
        return ("policy-returns#c0", "Standard Return Window")
    return _OTHER_QUESTIONS.get(" ".join(text.casefold().split()).rstrip(".?!"))


async def lookup_policy_answer(
    session: AsyncSession, section: tuple[str, str]
) -> Resolution | None:
    chunk_id, heading = section
    chunk = await session.get(KBChunk, chunk_id)
    effective, digest = _REVIEWED_CHUNKS[chunk_id]
    if (
        not isinstance(chunk, KBChunk)
        or chunk.effective_date != date.fromisoformat(effective)
        or sha256(chunk.chunk_text.encode()).hexdigest() != digest
        or chunk.effective_date > datetime.now(UTC).date()
    ):
        return None
    marker = f"# {heading}\n\n"
    body = chunk.chunk_text.removeprefix(f"{chunk.title}\n")
    if not body.startswith(marker):
        return None
    paragraph = body[len(marker) :].split("\n\n#", 1)[0].strip()
    if not paragraph:
        return None
    citation = f"{chunk.title} · effective {chunk.effective_date.isoformat()}."
    answer = f"{paragraph.replace('**', '')}\n\n{citation}"
    return Resolution(draft_reply=answer, cited_doc_ids=[chunk.doc_id])
