"""FastAPI application factory and lifespan management."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from supportmesh.api.agent_setup import router as agent_setup_router
from supportmesh.api.deps import SlidingWindowRateLimiter
from supportmesh.api.documents import router as document_router
from supportmesh.api.routes import router
from supportmesh.api.visitors import router as visitor_router
from supportmesh.api.workspaces import router as workspace_router
from supportmesh.config import Settings, get_settings
from supportmesh.graph import open_postgres_pool_checkpointer
from supportmesh.observability import get_logger, setup_logging

setup_logging()
logger = get_logger(__name__)
_WEB = Path(__file__).with_name("workspace")


def create_app(
    *,
    settings: Settings | None = None,
    llm_overrides: dict[str, Any] | None = None,
) -> FastAPI:
    """Create a FastAPI app with Postgres DB and LangGraph checkpointer lifespan."""

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        cfg = settings if settings is not None else get_settings()
        logger.info(
            "SupportMesh runtime configuration",
            extra={
                "llm_provider": cfg.llm_provider,
                "llm_model": cfg.llm_model,
                "graph_node_timeout_seconds": cfg.graph_node_timeout_seconds,
            },
        )
        engine = create_async_engine(
            cfg.database_url.get_secret_value(),
            # SQL echo includes bound values, which can contain raw ticket text.
            echo=False,
            pool_pre_ping=True,
        )
        session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

        application.state.settings = cfg
        application.state.engine = engine
        application.state.session_maker = session_maker
        application.state.rate_limiter = SlidingWindowRateLimiter()
        application.state.password_slots = asyncio.Semaphore(2)
        application.state.pdf_slot = asyncio.Semaphore(1)
        application.state.preview_slots = asyncio.Semaphore(2)
        application.state.llm_overrides = llm_overrides or {}

        async with open_postgres_pool_checkpointer(
            cfg.database_url.get_secret_value()
        ) as checkpointer:
            application.state.checkpointer = checkpointer
            try:
                yield
            finally:
                application.state.checkpointer = None
        await engine.dispose()

    application = FastAPI(
        title="SupportMesh",
        description="Multi-agent customer-support resolver",
        version="0.1.0",
        lifespan=lifespan,
    )

    @application.exception_handler(RequestValidationError)
    async def safe_validation_error(request: Request, exc: RequestValidationError) -> Response:
        if request.url.path.startswith("/v1/auth/"):
            return JSONResponse(
                {"detail": "Use a valid email and a password of 10 to 128 characters."},
                status_code=422,
                headers={"Cache-Control": "no-store"},
            )
        return await request_validation_exception_handler(request, exc)

    application.include_router(router, prefix="/v1")
    application.include_router(workspace_router, prefix="/v1")
    application.include_router(visitor_router, prefix="/v1")
    application.include_router(document_router, prefix="/v1")
    application.include_router(agent_setup_router, prefix="/v1")

    @application.get("/", include_in_schema=False)
    async def home(view: str = "") -> Response:
        if view == "chat":
            return RedirectResponse("/demo")
        return FileResponse(_WEB / "index.html")

    @application.get("/demo", include_in_schema=False)
    @application.get("/setup", include_in_schema=False)
    async def setup() -> FileResponse:
        return FileResponse(_WEB / "setup.html")

    @application.get("/workspace/", include_in_schema=False)
    async def workspace_home() -> FileResponse:
        return FileResponse(_WEB / "app.html")

    application.mount(
        "/workspace",
        StaticFiles(directory=_WEB),
        name="workspace",
    )
    return application


app = create_app()
