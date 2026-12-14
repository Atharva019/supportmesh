"""Visitor-only browser sessions and durable demo usage limits."""

import asyncio
import math
import secrets
from datetime import UTC, datetime, time, timedelta
from hashlib import sha256
from typing import Annotated
from uuid import uuid4
from zoneinfo import ZoneInfo

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field, SecretStr
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError

from supportmesh.agents.preview import DraftContent
from supportmesh.api.deps import AppSettings, DbSession
from supportmesh.db.models import AgentDraft, Visitor, VisitorSession, VisitorUsage

COOKIE = "sm_session"
IST = ZoneInfo("Asia/Kolkata")
HASHER = PasswordHasher(memory_cost=19456, time_cost=2, parallelism=1)
LIFETIME = timedelta(days=7)


def browser_request(request: Request, response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"
    if not request.url.path.startswith("/v1/auth/") and not request.cookies.get(COOKIE):
        raise HTTPException(401, "Sign in to continue.")
    # Cross-origin forms cannot add this header. Do not enable credentialed CORS.
    if request.method != "GET" and (
        request.headers.get("X-SupportMesh") != "1"
        or request.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin"
    ):
        raise HTTPException(403, "Use the SupportMesh website for this request.")


router = APIRouter(tags=["visitor"], dependencies=[Depends(browser_request)])


class Credentials(BaseModel):
    email: EmailStr
    password: SecretStr = Field(min_length=10, max_length=128)


class Usage(BaseModel):
    remaining: int
    limit: int
    shared_remaining: int
    resets_at: datetime


async def limit(request: Request, bucket: str, maximum: int) -> None:
    if not await request.app.state.rate_limiter.allow(bucket, maximum):
        raise HTTPException(
            429, "Too many requests. Try again in a minute.", headers={"Retry-After": "60"}
        )


def digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


async def current_visitor(request: Request, session: DbSession) -> Visitor:
    token = request.cookies.get(COOKIE)
    if token:
        account = await session.scalar(
            select(Visitor)
            .join(VisitorSession)
            .where(
                VisitorSession.digest == digest(token), VisitorSession.expires > datetime.now(UTC)
            )
        )
        if account:
            return account
    raise HTTPException(401, "Sign in to continue.")


Account = Annotated[Visitor, Depends(current_visitor)]


async def _open_session(
    account: Visitor, session: DbSession, response: Response, settings: AppSettings
) -> dict[str, bool]:
    now = datetime.now(UTC)
    token = secrets.token_urlsafe(32)
    await session.execute(delete(VisitorSession).where(VisitorSession.expires <= now))
    session.add(
        VisitorSession(digest=digest(token), visitor_id=account.id, expires=now + LIFETIME)
    )
    await session.commit()
    response.set_cookie(
        COOKIE,
        token,
        httponly=True,
        secure=settings.app_env != "local",
        samesite="lax",
        max_age=int(LIFETIME.total_seconds()),
        path="/v1",
    )
    return {"signed_in": True}


@router.post("/auth/signup", status_code=201)
async def signup(
    body: Credentials,
    request: Request,
    session: DbSession,
    response: Response,
    settings: AppSettings,
) -> dict[str, bool]:
    await limit(request, "visitor-signup", 10)
    async with request.app.state.password_slots:
        hashed = await asyncio.to_thread(HASHER.hash, body.password.get_secret_value())
    draft = AgentDraft(
        key_digest=secrets.token_hex(32),
        workspace_name="My workspace",
        revision=0,
        content=DraftContent().model_dump(mode="json"),
    )
    session.add(draft)
    await session.flush()
    account = Visitor(
        id=uuid4().hex,
        email=body.email.casefold(),
        password_hash=hashed,
        draft_id=draft.key_digest,
    )
    session.add(account)
    try:
        await session.flush()
    except IntegrityError:
        raise HTTPException(409, "Unable to register this email. Try signing in.") from None
    return await _open_session(account, session, response, settings)


@router.post("/auth/login")
async def login(
    body: Credentials,
    request: Request,
    session: DbSession,
    response: Response,
    settings: AppSettings,
) -> dict[str, bool]:
    email = body.email.casefold()
    await limit(request, "visitor-login", 30)
    await limit(request, "login:" + digest(email), 5)
    account = await session.scalar(select(Visitor).where(Visitor.email == email))
    password = body.password.get_secret_value()
    async with request.app.state.password_slots:
        if account is None:
            await asyncio.to_thread(HASHER.hash, password)
        else:
            try:
                await asyncio.to_thread(HASHER.verify, account.password_hash, password)
            except VerifyMismatchError:
                pass
            else:
                return await _open_session(account, session, response, settings)
    raise HTTPException(401, "Invalid email or password.")


@router.post("/auth/logout")
async def logout(session: DbSession, request: Request, response: Response) -> dict[str, bool]:
    await session.execute(
        delete(VisitorSession).where(
            VisitorSession.digest == digest(request.cookies.get(COOKIE, ""))
        )
    )
    await session.commit()
    response.delete_cookie(COOKIE, path="/v1")
    return {"signed_in": False}


def usage_now() -> datetime:
    return datetime.now(IST)


def next_reset(now: datetime) -> datetime:
    return datetime.combine(now.astimezone(IST).date() + timedelta(days=1), time.min, IST)


@router.get("/usage")
async def usage(account: Account, session: DbSession, settings: AppSettings) -> Usage:
    now = usage_now()
    rows = (
        await session.scalars(
            select(VisitorUsage).where(
                VisitorUsage.day == now.date(), VisitorUsage.bucket.in_([account.id, "global"])
            )
        )
    ).all()
    used = {row.bucket: row.used for row in rows}
    return Usage(
        limit=settings.visitor_daily_limit,
        remaining=max(0, settings.visitor_daily_limit - used.get(account.id, 0)),
        shared_remaining=max(0, settings.visitor_global_daily_limit - used.get("global", 0)),
        resets_at=next_reset(now),
    )


async def reserve_question(
    account: Account, request: Request, session: DbSession, settings: AppSettings
) -> None:
    await limit(request, "preview:" + account.id, settings.agent_test_rate_per_min)
    await limit(request, "draft-test-global", 30)
    now = usage_now()
    # Always take the shared row first. Both increments commit or roll back together.
    for bucket, cap in (
        ("global", settings.visitor_global_daily_limit),
        (account.id, settings.visitor_daily_limit),
    ):
        statement = insert(VisitorUsage).values(day=now.date(), bucket=bucket, used=1)
        result = await session.scalar(
            statement.on_conflict_do_update(
                index_elements=["day", "bucket"],
                set_={"used": VisitorUsage.used + 1},
                where=VisitorUsage.used < cap,
            ).returning(VisitorUsage.used)
        )
        if result is None:
            seconds = math.ceil((next_reset(now) - now).total_seconds())
            detail = "The shared demo" if bucket == "global" else "Your account"
            raise HTTPException(
                429,
                detail + " has reached its daily limit. Resets at midnight IST.",
                headers={"Retry-After": str(seconds)},
            )
    await session.commit()
