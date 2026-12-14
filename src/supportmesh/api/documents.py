"""Private document lifecycle. Extract first, then atomically publish the full index."""

import asyncio
import json
import subprocess
import sys
import textwrap
from pathlib import Path
from urllib.parse import unquote
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import delete, func, select

from supportmesh.api.deps import DbSession
from supportmesh.api.visitors import Account, browser_request, limit
from supportmesh.db.models import AgentDraft, PolicyDocument, PolicyPassage, Visitor

router = APIRouter(prefix="/drafts/current/documents", dependencies=[Depends(browser_request)])
MAX_BYTES = 2 * 1024**2
PDF_READER = Path(__file__).parents[1] / "kb" / "pdf_reader.py"


class Document(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    title: str
    passages: int


class Contents(Document):
    body: str


def pdf_pages(data: bytes) -> list[str]:
    try:
        job = subprocess.run(
            [sys.executable, "-I", str(PDF_READER)],
            input=data,
            env={},
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=7,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise HTTPException(422, "PDF too complex. Paste the policy text instead.") from None
    if job.returncode == 2:
        raise HTTPException(422, "Limit the policy to 100,000 characters.")
    if job.returncode != 0:
        raise HTTPException(422, "Use a valid, unlocked text PDF with at most 200 pages.")
    return list(json.loads(job.stdout))


async def extract(request: Request) -> tuple[str, list[str], bool]:
    title = unquote(request.headers.get("X-Document-Title", "")).strip()
    if not 1 <= len(title) <= 120 or not title.isprintable():
        raise HTTPException(422, "Enter a document title of up to 120 characters.")
    media = request.headers.get("Content-Type", "").partition(";")[0].lower()
    is_pdf = media == "application/pdf"
    if not is_pdf and media not in {"text/plain", "text/markdown"}:
        raise HTTPException(415, "Upload TXT, Markdown or a text-based PDF.")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BYTES:
            raise HTTPException(413, "Files must be at most 2 MB.")
        data.extend(chunk)
    if is_pdf:
        async with request.app.state.pdf_slot:
            pages = await asyncio.to_thread(pdf_pages, bytes(data))
    else:
        try:
            pages = [data.decode("utf-8-sig").strip()]
        except UnicodeDecodeError:
            raise HTTPException(422, "Save the text file as UTF-8 and try again.") from None
    body = "\n\n".join(pages)
    if not body.strip() or "\x00" in body or body.startswith("%PDF-"):
        raise HTTPException(422, "No readable text. Use a text-based PDF or paste the policy.")
    if len(body) > 100000:
        raise HTTPException(422, "Limit the policy to 100,000 characters.")
    return title, pages, is_pdf


async def get_document(session: DbSession, account: Account, document_id: str) -> PolicyDocument:
    doc = await session.scalar(
        select(PolicyDocument).where(
            PolicyDocument.draft_id == account.draft_id, PolicyDocument.id == document_id
        )
    )
    if not doc:
        raise HTTPException(404, "Document not found.")
    return doc


@router.get("")
async def documents(account: Account, session: DbSession) -> list[Document]:
    rows = await session.scalars(
        select(PolicyDocument)
        .where(PolicyDocument.draft_id == account.draft_id)
        .order_by(PolicyDocument.title)
    )
    return [Document.model_validate(row) for row in rows]


@router.get("/{document_id}")
async def view(document_id: str, account: Account, session: DbSession) -> Contents:
    return Contents.model_validate(await get_document(session, account, document_id))


async def lock_workspace(session: DbSession, account: Account) -> AgentDraft:
    # Serialize claims and document edits, including simultaneous uploads of the tenth file.
    current = await session.scalar(
        select(Visitor.draft_id).where(Visitor.id == account.id).with_for_update()
    )
    if current != account.draft_id:
        raise HTTPException(409, "Workspace changed. Reload the page.")
    row = await session.get(AgentDraft, current, with_for_update=True)
    if row is None:
        raise HTTPException(404, "Workspace not found.")
    return row


async def count_documents(session: DbSession, account: Account) -> int:
    return (
        await session.scalar(
            select(func.count())
            .select_from(PolicyDocument)
            .where(PolicyDocument.draft_id == account.draft_id)
        )
        or 0
    )


async def index_document(
    request: Request, account: Account, session: DbSession, document_id: str | None
) -> Document:
    await limit(request, "upload:" + account.id, 12)
    await session.commit()
    title, pages, pdf = await extract(request)
    passages = [
        (n if pdf else None, part)
        for n, page in enumerate(pages, 1)
        for part in textwrap.wrap(page, width=900, break_on_hyphens=False)
    ]
    if not passages:
        raise HTTPException(422, "Paste readable policy text.")
    await lock_workspace(session, account)
    if document_id:
        doc = await get_document(session, account, document_id)
        await session.execute(delete(PolicyPassage).where(PolicyPassage.document_id == doc.id))
    else:
        if await count_documents(session, account) >= 10:
            raise HTTPException(409, "You can keep up to 10 documents. Replace or delete one.")
        doc = PolicyDocument(id=uuid4().hex, draft_id=account.draft_id)
        session.add(doc)
    doc.title, doc.body, doc.passages = title, "\n\n".join(pages), len(passages)
    await session.flush()
    session.add_all(
        PolicyPassage(document_id=doc.id, page=n, heading=title, body=part) for n, part in passages
    )
    await session.commit()
    return Document.model_validate(doc)


@router.post("", status_code=201)
async def upload(request: Request, account: Account, session: DbSession) -> Document:
    return await index_document(request, account, session, None)


@router.put("/{document_id}")
async def replace(
    document_id: str, request: Request, account: Account, session: DbSession
) -> Document:
    return await index_document(request, account, session, document_id)


@router.delete("/{document_id}")
async def remove(document_id: str, account: Account, session: DbSession) -> dict[str, bool]:
    await lock_workspace(session, account)
    await session.delete(await get_document(session, account, document_id))
    await session.commit()
    return {"deleted": True}
