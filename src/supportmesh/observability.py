"""JSON-structured logging and optional LangSmith setup.

Usage::

    from supportmesh.observability import setup_logging, get_logger

    setup_logging()
    logger = get_logger(__name__)
    logger.info("starting up", extra={"ticket_id": "T-001"})
"""

from __future__ import annotations

import logging
import sys
import uuid
from datetime import UTC, date, datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel
from pythonjsonlogger.json import JsonFormatter
from sqlalchemy.ext.asyncio import AsyncSession

from supportmesh.db.models import TicketEvent
from supportmesh.redact import redact_payload


def setup_logging(*, level: int = logging.INFO) -> None:
    """Configure the root logger to emit JSON to stderr."""
    handler = logging.StreamHandler(stream=sys.stderr)
    formatter = JsonFormatter(
        fmt="%(asctime)s %(levelname)s %(name)s %(message)s",
        rename_fields={"asctime": "timestamp", "levelname": "level"},
    )
    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)


def get_logger(name: str) -> logging.Logger:
    """Return a named logger.  Always use this instead of ``print``."""
    return logging.getLogger(name)


def log_node_trace(
    logger: logging.Logger,
    *,
    ticket_id: str,
    node: str,
    inputs: dict[str, Any],
    outputs: dict[str, Any],
    latency_ms: float,
    tokens: int = 0,
) -> dict[str, Any]:
    """Emit a redacted JSON node trace log and return the redacted trace dict."""
    trace = {
        "ticket_id": ticket_id,
        "node": node,
        "latency_ms": round(latency_ms, 2),
        "tokens": tokens,
        "inputs": redact_payload(inputs),
        "outputs": redact_payload(outputs),
    }
    logger.info("node_trace", extra=trace)
    return trace


def to_json_safe(value: Any) -> Any:
    """Convert Pydantic models, enums, and dates into JSON-serializable primitives."""
    if isinstance(value, BaseModel):
        return to_json_safe(value.model_dump(mode="json"))
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): to_json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_json_safe(item) for item in value]
    return value


async def record_ticket_event(
    session: AsyncSession,
    *,
    ticket_id: str,
    node: str,
    event: str,
    payload: dict[str, Any] | None = None,
) -> TicketEvent:
    """Insert a redacted audit trail event row into ``ticket_events``."""
    safe_payload = redact_payload(to_json_safe(payload or {}))
    row = TicketEvent(
        id=f"EV-{uuid.uuid4().hex[:12]}",
        ticket_id=ticket_id,
        node=node,
        event=event,
        payload_json=safe_payload,
        created_at=datetime.now(UTC),
    )
    session.add(row)
    await session.flush()
    return row
