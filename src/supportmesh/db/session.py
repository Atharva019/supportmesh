"""Async database engine and session factory.

Usage::

    from supportmesh.db.session import async_session

    async with async_session() as session:
        result = await session.execute(...)
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from supportmesh.config import get_settings

_settings = get_settings()

engine = create_async_engine(
    _settings.database_url.get_secret_value(),
    echo=(_settings.app_env == "local"),
    pool_pre_ping=True,
)

async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
