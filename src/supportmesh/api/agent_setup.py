"""Private draft workspace signup, persistence, and preview limits."""

from __future__ import annotations

import re
import secrets
from hashlib import sha256
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import update

from supportmesh.agents.preview import DraftContent, Name, PreviewResult, answer_preview
from supportmesh.api.deps import AppSettings, DbSession
from supportmesh.db.models import AgentDraft
from supportmesh.observability import get_logger

router = APIRouter(prefix="/drafts", tags=["agent setup"])
logger = get_logger(__name__)
_BEARER = re.compile(r"Bearer (sm_[A-Za-z0-9_-]{43})", re.IGNORECASE)


class Signup(BaseModel):
    workspace_name: Name


class Revision(DraftContent):
    revision: int = Field(ge=0)


class Workspace(BaseModel):
    workspace_name: str
    draft: Revision
    tests_per_minute: int


class CreatedWorkspace(Workspace):
    access_key: str


class TestQuestion(BaseModel):
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)
    ]


async def _limit(request: Request, bucket: str, limit: int) -> None:
    if not await request.app.state.rate_limiter.allow(bucket, limit):
        raise HTTPException(
            status_code=429,
            detail="Too many requests. Try again in a minute.",
            headers={"Retry-After": "60"},
        )


async def _current_workspace(
    request: Request,
    session: DbSession,
    authorization: Annotated[str, Header()] = "",
) -> AgentDraft:
    match = _BEARER.fullmatch(authorization)
    if match:
        digest = sha256(match[1].encode()).hexdigest()
        row = await session.get(AgentDraft, digest)
        if row is not None:
            await _limit(request, f"draft:{digest}", 45)
            return row
    raise HTTPException(
        status_code=401,
        detail="Enter a valid workspace key.",
        headers={"WWW-Authenticate": "Bearer"},
    )


CurrentWorkspace = Annotated[AgentDraft, Depends(_current_workspace)]


def _workspace(row: AgentDraft, tests_per_minute: int) -> Workspace:
    return Workspace(
        workspace_name=row.workspace_name,
        draft=Revision.model_validate({**row.content, "revision": row.revision}),
        tests_per_minute=tests_per_minute,
    )


@router.post("", status_code=201)
async def signup(
    body: Signup, request: Request, response: Response, session: DbSession, settings: AppSettings
) -> CreatedWorkspace:
    await _limit(request, "draft-signup", 10)
    key = "sm_" + secrets.token_urlsafe(32)
    row = AgentDraft(
        key_digest=sha256(key.encode()).hexdigest(),
        workspace_name=body.workspace_name,
        revision=0,
        content=DraftContent().model_dump(mode="json"),
    )
    session.add(row)
    await session.commit()
    response.headers["Cache-Control"] = "no-store"
    return CreatedWorkspace(
        **_workspace(row, settings.agent_test_rate_per_min).model_dump(), access_key=key
    )


@router.get("/current")
async def get_draft(row: CurrentWorkspace, response: Response, settings: AppSettings) -> Workspace:
    response.headers["Cache-Control"] = "no-store"
    return _workspace(row, settings.agent_test_rate_per_min)


@router.put("/current")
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


@router.post("/current/test")
async def test_preview(
    body: TestQuestion,
    row: CurrentWorkspace,
    request: Request,
    response: Response,
    session: DbSession,
    settings: AppSettings,
) -> PreviewResult:
    draft = DraftContent.model_validate(row.content)
    if not draft.resources:
        raise HTTPException(409, "Add a knowledge resource before running a test.")
    await _limit(request, f"draft-test:{row.key_digest}", settings.agent_test_rate_per_min)
    await _limit(request, "draft-test-global", 30)
    await session.rollback()

    slots = request.app.state.preview_slots
    if slots.locked():
        raise HTTPException(503, "The test playground is busy. Try again shortly.")
    try:
        async with slots:
            result = await answer_preview(draft, body.question, settings)
    except Exception as exc:
        logger.warning("Agent preview failed", extra={"error_type": type(exc).__name__})
        raise HTTPException(503, "The test agent is unavailable. Try again shortly.") from None
    response.headers["Cache-Control"] = "no-store"
    return result
