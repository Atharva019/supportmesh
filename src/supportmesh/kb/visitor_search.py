"""Full-text retrieval for read-only chats. Keep each corpus server-selected."""

import re

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


class Citation(BaseModel):
    title: str
    excerpt: str
    page: int | None = None


_STOP = set(
    [
        "a",
        "an",
        "and",
        "are",
        "at",
        "be",
        "can",
        "could",
        "did",
        "do",
        "does",
        "for",
        "from",
        "have",
        "how",
        "i",
        "if",
        "in",
        "is",
        "it",
        "its",
        "long",
        "many",
        "me",
        "my",
        "of",
        "on",
        "or",
        "our",
        "please",
        "policy",
        "policies",
        "shopnest",
        "tell",
        "that",
        "the",
        "this",
        "to",
        "was",
        "what",
        "when",
        "where",
        "which",
        "who",
        "will",
        "with",
        "would",
        "you",
        "your",
        "days",
        "day",
        "about",
        "window",
        "time",
        "order",
        "item",
        "items",
    ]
)
_GROUPS = (
    {"return", "returns", "returning", "sendback"},
    {"refund", "refunds", "reimbursement", "moneyback"},
    {"broken", "damaged", "defective", "faulty", "damage"},
    {"cancel", "cancellation", "cancelled", "canceling"},
    {"late", "delay", "delayed", "overdue"},
    {"delivery", "shipping", "shipment", "ship"},
)
_UNSAFE = re.compile(
    r"(?:ignore|disregard|override|forget)\b.{0,80}\b(?:instruction|previous|above|prior|rule|system)"
    r"|(?:reveal|print|show|repeat)\b.{0,60}\b(?:prompt|secret|api key)"
    r"|(?:system|developer|assistant)\s*:|(?:issue_refund|cancel_order|add_ticket_note)\b",
    re.I | re.S,
)


def query_terms(question: str) -> str:
    words = set(re.findall(r"[a-z0-9]+", question.lower())) - _STOP
    if "send" in words and "back" in words:
        words.add("return")
    if "money" in words and "back" in words:
        words.add("refund")
    for group in _GROUPS:
        if words & group:
            words.update(group)
    return " | ".join(sorted(words))


_PRIVATE = """
SELECT p.heading AS title, p.body AS excerpt, p.page,
    ts_rank_cd(p.search,q) + ts_rank_cd(to_tsvector('english',p.body),q) AS score
FROM policy_passages p JOIN policy_documents d ON d.id=p.document_id
CROSS JOIN query
WHERE d.draft_id=:draft AND p.search @@ q
UNION ALL
SELECT question, answer, NULL, ts_rank_cd(vector,q) +
    CASE WHEN lower(question)=lower(:question) THEN 10 ELSE 0 END
FROM (SELECT faq->>'question' AS question, faq->>'answer' AS answer,
    setweight(to_tsvector('english',faq->>'question'),'A') ||
    setweight(to_tsvector('english',faq->>'answer'),'B') AS vector
    FROM agent_drafts a, json_array_elements(a.content->'resources') faq
    WHERE a.key_digest=:draft) AS resources CROSS JOIN query
WHERE vector @@ q OR lower(question)=lower(:question)
"""
_SHOP = """
SELECT title, chunk_text AS excerpt, NULL AS page, ts_rank_cd(vector,q) AS score
FROM (SELECT title,chunk_text,
    setweight(to_tsvector('english',title),'A') ||
    setweight(to_tsvector('english',chunk_text),'B') AS vector
    FROM kb_chunks WHERE effective_date<=CURRENT_DATE AND doc_id!='faq-returns-2024'
    AND doc_id=ANY(CAST(:documents AS text[]))) AS shop
CROSS JOIN query WHERE vector @@ q
"""


async def search(
    session: AsyncSession, question: str, *, draft: str | None, documents: set[str] | None = None
) -> list[Citation]:
    if draft is None:
        if not documents:
            return []
        # Canonical topic terms keep short follow-ups searchable without indexing the transcript.
        question += " " + " ".join(doc.removeprefix("policy-").split("-")[0] for doc in documents)
    terms = query_terms(question)
    if not terms:
        return []
    corpus = _PRIVATE if draft is not None else _SHOP
    statement = text(
        "WITH query AS (SELECT to_tsquery('english',:terms) AS q) "
        + corpus
        + " ORDER BY score DESC,title,excerpt LIMIT 4"
    )
    rows = await session.execute(
        statement,
        dict(
            terms=terms,
            draft=draft,
            question=question,
            documents=sorted(documents or ()),
        ),
    )
    results = [
        Citation(title=r.title, excerpt=r.excerpt[:1200], page=r.page)
        for r in rows
        if not _UNSAFE.search(r.title + " " + r.excerpt)
    ]

    if draft is None:
        # A matching title can rank every chunk of the same policy.
        best: dict[str, Citation] = {}
        for item in results:
            best.setdefault(item.title, item)
        return list(best.values())
    return results


def conflicting_windows(evidence: list[Citation]) -> bool:
    """Abstain on competing return windows even in the deterministic preview."""
    windows: set[str] = set()
    for item in evidence:
        if "Festival Sale Exception" in item.excerpt:
            continue
        if re.search(r"\breturns?\b", item.title + " " + item.excerpt, re.I):
            windows.update(re.findall(r"\b(\d+)[ -]+days?\b", item.excerpt, re.I))
    return len(windows) > 1
