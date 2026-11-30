"""Tests for the /v1/health endpoint."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from supportmesh.api.main import app


@pytest.mark.asyncio
async def test_health_returns_ok() -> None:
    """GET /v1/health returns 200 with status ok."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/v1/health")

    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}
