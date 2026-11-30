"""Security and limit tests for API authentication, approver separation, 413, and 429."""

from __future__ import annotations

from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from supportmesh.api.deps import SlidingWindowRateLimiter, get_checkpointer, get_db_session
from supportmesh.api.main import create_app
from supportmesh.config import Settings


def _make_test_app(
    *,
    rate_limit_per_min: int = 20,
    max_message_chars: int = 200,
) -> tuple[object, AsyncMock]:
    settings = Settings(
        api_keys="client-key-1,client-key-2",
        approver_token=SecretStr("super-secret-approver-token"),
        rate_limit_per_min=rate_limit_per_min,
        max_message_chars=max_message_chars,
        llm_provider="fake",
        llm_model="fake",
        embedding_provider="fake",
        embedding_model="fake",
    )
    app = create_app(settings=settings)
    app.state.settings = settings
    app.state.rate_limiter = SlidingWindowRateLimiter()

    mock_session = AsyncMock()
    scalar_res = MagicMock()
    scalar_res.scalar_one.return_value = 0
    scalar_res.scalar_one_or_none.return_value = None
    mock_session.execute.return_value = scalar_res

    async def _override_session() -> AsyncIterator[AsyncMock]:
        yield mock_session

    app.dependency_overrides[get_db_session] = _override_session
    app.dependency_overrides[get_checkpointer] = lambda: MagicMock()
    return app, mock_session


@pytest.mark.asyncio
async def test_requests_without_or_invalid_api_key_get_401() -> None:
    app, _ = _make_test_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:  # type: ignore[arg-type]
        for method, path, body in [
            ("POST", "/v1/tickets", {"customer_id": "C-1001", "message": "Help"}),
            ("GET", "/v1/tickets/T-123", None),
            ("GET", "/v1/tickets/T-123/events", None),
        ]:
            resp_missing = await client.request(method, path, json=body)
            assert resp_missing.status_code == 401

            resp_bad = await client.request(
                method,
                path,
                json=body,
                headers={"X-API-Key": "wrong-key"},
            )
            assert resp_bad.status_code == 401


@pytest.mark.asyncio
async def test_api_key_cannot_approve_and_missing_approver_gets_401() -> None:
    app, _ = _make_test_app()
    payload = {"decision": "approve", "note": "Attempt"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:  # type: ignore[arg-type]
        # No headers at all -> 401
        r_none = await client.post("/v1/tickets/T-123/approval", json=payload)
        assert r_none.status_code == 401

        # Valid X-API-Key without X-Approver-Token -> 403
        r_api_key = await client.post(
            "/v1/tickets/T-123/approval",
            json=payload,
            headers={"X-API-Key": "client-key-1"},
        )
        assert r_api_key.status_code == 403

        # Client API key passed inside X-Approver-Token -> 403
        r_key_as_approver = await client.post(
            "/v1/tickets/T-123/approval",
            json=payload,
            headers={"X-Approver-Token": "client-key-1"},
        )
        assert r_key_as_approver.status_code == 403

        # Wrong arbitrary approver token -> 401
        r_wrong = await client.post(
            "/v1/tickets/T-123/approval",
            json=payload,
            headers={"X-Approver-Token": "wrong-approver-token"},
        )
        assert r_wrong.status_code == 401


@pytest.mark.asyncio
async def test_oversized_message_returns_413() -> None:
    app, _ = _make_test_app(max_message_chars=50)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:  # type: ignore[arg-type]
        resp = await client.post(
            "/v1/tickets",
            json={"customer_id": "C-1001", "message": "x" * 51},
            headers={"X-API-Key": "client-key-1"},
        )
    assert resp.status_code == 413


@pytest.mark.asyncio
async def test_rate_limit_exceeded_returns_429() -> None:
    app, _ = _make_test_app(rate_limit_per_min=2)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:  # type: ignore[arg-type]
        r1 = await client.get("/v1/tickets/T-MISSING", headers={"X-API-Key": "client-key-1"})
        r2 = await client.get("/v1/tickets/T-MISSING", headers={"X-API-Key": "client-key-1"})
        r3 = await client.get("/v1/tickets/T-MISSING", headers={"X-API-Key": "client-key-1"})
        # Different API key has its own bucket
        r_other = await client.get("/v1/tickets/T-MISSING", headers={"X-API-Key": "client-key-2"})

    assert r1.status_code == 404
    assert r2.status_code == 404
    assert r3.status_code == 429
    assert r_other.status_code == 404
