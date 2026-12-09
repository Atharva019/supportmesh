"""FastAPI dependencies: settings, DB session, checkpointer, and rate limiting."""

from __future__ import annotations

import asyncio
import time
from collections import deque
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from supportmesh.api.auth import (
    StaffIdentity,
    verify_api_key,
    verify_approver_token,
    verify_customer_key,
    verify_staff_token,
)
from supportmesh.config import Settings, get_settings
from supportmesh.db.session import async_session


class SlidingWindowRateLimiter:
    """In-memory per-key sliding-window rate limiter (single-process)."""

    def __init__(self, window_seconds: float = 60.0) -> None:
        self._window_seconds = window_seconds
        self._buckets: dict[str, deque[float]] = {}
        self._lock = asyncio.Lock()

    async def allow(self, key_id: str, limit: int) -> bool:
        """Return True and record a request if under ``limit``; else False."""
        if limit <= 0:
            return False
        now = time.monotonic()
        cutoff = now - self._window_seconds
        async with self._lock:
            dq = self._buckets.setdefault(key_id, deque())
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= limit:
                return False
            dq.append(now)
            return True


def get_app_settings(request: Request) -> Settings:
    """Return app-scoped settings, falling back to ``get_settings()``."""
    settings: Settings | None = getattr(request.app.state, "settings", None)
    return settings if settings is not None else get_settings()


def get_session_maker(request: Request) -> async_sessionmaker[AsyncSession]:
    """Return app-scoped async session maker, falling back to module default."""
    maker: async_sessionmaker[AsyncSession] | None = getattr(
        request.app.state, "session_maker", None
    )
    return maker if maker is not None else async_session


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Yield an ``AsyncSession`` per request."""
    maker = get_session_maker(request)
    async with maker() as session:
        yield session


def get_checkpointer(request: Request) -> Any:
    """Return app-scoped LangGraph Postgres checkpointer (None if uninitialized)."""
    return getattr(request.app.state, "checkpointer", None)


async def enforce_rate_limit(
    request: Request,
    key_id: Annotated[str, Depends(verify_api_key)],
) -> str:
    """Enforce per-API-key sliding-window rate limit after authenticating the key."""
    await limit_requests(request, key_id)
    return key_id


async def limit_requests(request: Request, key_id: str) -> None:
    settings = get_app_settings(request)
    limiter: SlidingWindowRateLimiter | None = getattr(request.app.state, "rate_limiter", None)
    if limiter is None:
        limiter = SlidingWindowRateLimiter()
        request.app.state.rate_limiter = limiter

    allowed = await limiter.allow(key_id, settings.rate_limit_per_min)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded",
        )


async def rate_limited_customer(
    request: Request, customer_id: Annotated[str, Depends(verify_customer_key)]
) -> str:
    await limit_requests(request, f"customer:{customer_id}")
    return customer_id


async def rate_limited_staff(
    request: Request, identity: Annotated[StaffIdentity, Depends(verify_staff_token)]
) -> StaffIdentity:
    await limit_requests(request, f"staff:{identity.id}")
    return identity


CustomerDep = Annotated[str, Depends(rate_limited_customer)]
StaffDep = Annotated[StaffIdentity, Depends(rate_limited_staff)]
RateLimitedKey = Annotated[str, Depends(enforce_rate_limit)]
ApproverDep = Annotated[str, Depends(verify_approver_token)]
AppSettings = Annotated[Settings, Depends(get_app_settings)]
DbSession = Annotated[AsyncSession, Depends(get_db_session)]
DbSessionMaker = Annotated[async_sessionmaker[AsyncSession], Depends(get_session_maker)]
CheckpointerDep = Annotated[Any, Depends(get_checkpointer)]
