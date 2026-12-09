"""API authentication dependencies using constant-time secret comparison."""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from typing import Literal

from fastapi import HTTPException, Request, status
from pydantic import SecretStr

from supportmesh.config import Settings, get_settings


def _get_settings(request: Request) -> Settings:
    settings: Settings | None = getattr(request.app.state, "settings", None)
    return settings if settings is not None else get_settings()


def _matches_any(candidate: str, allowed: set[str]) -> bool:
    """Compare candidate against all allowed secrets in constant time."""
    if not candidate or not allowed:
        return False
    matched = False
    for expected in allowed:
        if secrets.compare_digest(candidate.encode(), expected.encode()):
            matched = True
    return matched


async def verify_api_key(request: Request) -> str:
    """Validate the ``X-API-Key`` header and return a hashed key identifier."""
    settings = _get_settings(request)
    api_key = request.headers.get("X-API-Key", "")
    if not _matches_any(api_key, settings.api_key_set):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-API-Key",
        )
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class StaffIdentity:
    id: str
    role: Literal["worker", "lead"]


def _named_staff(request: Request) -> StaffIdentity:
    settings = _get_settings(request)
    token = request.headers.get("X-Staff-Token", "")
    groups: tuple[tuple[dict[str, SecretStr], Literal["worker", "lead"]], ...] = (
        (settings.staff_access_keys, "worker"),
        (settings.lead_access_keys, "lead"),
    )
    identities = [
        StaffIdentity(staff_id, role)
        for people, role in groups
        for staff_id, secret in people.items()
        if token and secrets.compare_digest(token.encode(), secret.get_secret_value().encode())
    ]
    incompatible_keys = settings.api_key_set | {
        secret.get_secret_value() for secret in settings.customer_access_keys.values()
    }
    if len(identities) != 1 or _matches_any(token, incompatible_keys):
        raise HTTPException(status_code=401, detail="Invalid or missing X-Staff-Token")
    return identities[0]


async def verify_staff_token(request: Request) -> StaffIdentity:
    settings = _get_settings(request)
    if (
        settings.staff_access_keys
        or settings.lead_access_keys
        or "X-Staff-Token" in request.headers
    ):
        return _named_staff(request)
    return StaffIdentity(await verify_approver_token(request), "lead")


async def verify_approver_token(request: Request) -> str:
    """Authorize a named lead or the single-user legacy sandbox approver."""
    settings = _get_settings(request)
    if (
        settings.staff_access_keys
        or settings.lead_access_keys
        or "X-Staff-Token" in request.headers
    ):
        identity = _named_staff(request)
        if identity.role != "lead":
            raise HTTPException(status_code=403, detail="Only leads can approve actions")
        return identity.id
    token = request.headers.get("X-Approver-Token", "")
    api_key = request.headers.get("X-API-Key", "")
    expected = settings.approver_token.get_secret_value()

    if not token:
        if api_key:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="API key cannot approve actions; X-Approver-Token required",
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-Approver-Token",
        )

    if not expected:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Approver token not configured",
        )

    is_approver = secrets.compare_digest(token.encode(), expected.encode())
    if not is_approver:
        if _matches_any(token, settings.api_key_set):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="API key cannot approve actions; X-Approver-Token required",
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid X-Approver-Token",
        )

    return "approver"


async def verify_customer_key(request: Request) -> str:
    """Resolve a sandbox customer key to exactly one server-configured identity."""
    settings = _get_settings(request)
    key = request.headers.get("X-Customer-Key", "")
    matches = [
        customer_id
        for customer_id, secret in settings.customer_access_keys.items()
        if key and secrets.compare_digest(key.encode(), secret.get_secret_value().encode())
    ]
    privileged = settings.api_key_set | {settings.approver_token.get_secret_value()}
    privileged.update(
        secret.get_secret_value()
        for people in (settings.staff_access_keys, settings.lead_access_keys)
        for secret in people.values()
    )
    if len(matches) != 1 or _matches_any(key, privileged):
        raise HTTPException(status_code=401, detail="Invalid or missing customer access key")
    return matches[0]
