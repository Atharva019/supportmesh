"""Session-bound private agent setup and read-only ShopNest demo."""

from __future__ import annotations

from time import perf_counter
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select, update

from supportmesh.agents.preview import DraftContent, PreviewResult, answer_preview
from supportmesh.agents.visitor_context import Exchange, Question, conversation
from supportmesh.api.deps import AppSettings, DbSession
from supportmesh.api.documents import count_documents, lock_workspace
from supportmesh.api.visitors import Account, browser_request, digest, limit, reserve_question
from supportmesh.db.models import AgentDraft, Visitor
from supportmesh.kb.visitor_search import search
from supportmesh.observability import get_logger

logger = get_logger(__name__)
router = APIRouter(tags=["agent setup"], dependencies=[Depends(browser_request)])


class Claim(BaseModel):
    key: str = Field(pattern=r"^sm_[A-Za-z0-9_-]{43}$")


class Revision(DraftContent):
    revision: int = Field(ge=0)


class Workspace(BaseModel):
    workspace_name: str
    draft: Revision
    tests_per_minute: int


class TestQuestion(BaseModel):
    question: Question


class ChatQuestion(TestQuestion):
    history: list[Exchange] = Field(default_factory=list, max_length=4)


async def current_workspace(request: Request, account: Account, session: DbSession) -> AgentDraft:
    await limit(request, "draft:" + account.id, 45)
    row = await session.get(AgentDraft, account.draft_id)
    if not row:
        raise HTTPException(404, "Workspace not found.")
    return row


CurrentWorkspace = Annotated[AgentDraft, Depends(current_workspace)]


def _workspace(row: AgentDraft, tests_per_minute: int) -> Workspace:
    return Workspace(
        workspace_name=row.workspace_name,
        draft=Revision.model_validate({**row.content, "revision": row.revision}),
        tests_per_minute=tests_per_minute,
    )


@router.get("/drafts/current")
async def get_draft(row: CurrentWorkspace, response: Response, settings: AppSettings) -> Workspace:
    response.headers["Cache-Control"] = "no-store"
    return _workspace(row, settings.agent_test_rate_per_min)


@router.put("/drafts/current")
async def save_draft(
    body: Revision,
    row: CurrentWorkspace,
    session: DbSession,
    response: Response,
    settings: AppSettings,
) -> Workspace:
    if body.revision != row.revision:
        raise HTTPException(409, "This draft changed in another tab. Reload it before saving.")
    saved = await session.scalar(
        update(AgentDraft)
        .where(AgentDraft.key_digest == row.key_digest, AgentDraft.revision == body.revision)
        .values(
            content=body.model_dump(exclude={"revision"}, mode="json"), revision=row.revision + 1
        )
        .returning(AgentDraft)
        .execution_options(populate_existing=True)
    )
    if saved is None:
        raise HTTPException(409, "This draft changed in another tab. Reload it before saving.")
    await session.commit()
    response.headers["Cache-Control"] = "no-store"
    return _workspace(saved, settings.agent_test_rate_per_min)


@router.post("/drafts/claim")
async def claim(
    body: Claim, account: Account, request: Request, session: DbSession, settings: AppSettings
) -> Workspace:
    await limit(request, "claim:" + account.id, 5)
    current = await lock_workspace(session, account)
    if account.imported or current.revision or await count_documents(session, account):
        raise HTTPException(409, "Import is only available in a new, empty workspace.")
    legacy = await session.get(AgentDraft, digest(body.key), with_for_update=True)
    if not legacy or await session.scalar(
        select(Visitor.id).where(Visitor.draft_id == legacy.key_digest)
    ):
        raise HTTPException(404, "Draft not found or already imported.")
    account.imported = True
    account.draft_id = legacy.key_digest
    result = _workspace(legacy, settings.agent_test_rate_per_min)
    await session.commit()
    return result


async def preview(
    question: str,
    draft: DraftContent,
    account: Account,
    request: Request,
    session: DbSession,
    settings: AppSettings,
    *,
    history: list[Exchange] | None = None,
) -> PreviewResult:
    slots = request.app.state.preview_slots
    if slots.locked():
        raise HTTPException(503, "The demo is busy. Try again shortly.")
    async with slots:
        await reserve_question(account, request, session, settings)
        start = perf_counter()
        context = conversation(question, history) if history is not None else None
        evidence = await search(
            session,
            question,
            draft=None if context else account.draft_id,
            documents=context.documents if context else None,
        )
        await session.commit()
        result = await answer_preview(draft, question, settings, evidence, context=context)
        logger.info(
            "visitor_preview",
            extra={
                "categories": sorted(context.documents) if context else ["private"],
                "delivery": bool(context and context.delivery),
                "retrieved": len(evidence),
                "mode": result.mode,
                "latency_ms": round((perf_counter() - start) * 1000, 2),
            },
        )
        return result


@router.post("/demo/chat")
async def demo(
    body: ChatQuestion,
    account: Account,
    request: Request,
    session: DbSession,
    settings: AppSettings,
) -> PreviewResult:
    shop = DraftContent(agent_name="ShopNest", tools={"lookup_order", "get_shipment_status"})
    return await preview(
        body.question, shop, account, request, session, settings, history=body.history
    )


@router.post("/drafts/current/test")
async def test_preview(
    body: TestQuestion,
    row: CurrentWorkspace,
    account: Account,
    request: Request,
    session: DbSession,
    settings: AppSettings,
) -> PreviewResult:
    draft = DraftContent.model_validate(row.content)
    if not draft.resources and not draft.tools and not await count_documents(session, account):
        raise HTTPException(409, "Add a document, FAQ or tool before running a test.")
    return await preview(body.question, draft, account, request, session, settings)
