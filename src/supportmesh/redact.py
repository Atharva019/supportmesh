"""PII redaction for logs, ticket_events payloads, and LangSmith traces."""

from __future__ import annotations

import re
from typing import Any

# Emails (including fake @example.test)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

# Card-like numbers (13-19 digits, optionally grouped with spaces or hyphens)
_CARD_RE = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")

# Indian / international phone numbers (+91-9876543210, +91 98765 43210, 9876543210, etc.)
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+?\d{1,3}[-.\s]?)?(?:\(?\d{3,5}\)?[-.\s]?)?\d{3,5}[-.\s]?\d{4,5}(?!\d)"
)

# Street addresses and Indian 6-digit PIN codes preceded by address markers
_ADDRESS_RE = re.compile(
    r"\b\d{1,5}[A-Za-z]?(?:/\d+)?\s+[A-Za-z0-9\s.,'-]{2,40}?"
    r"\b(?:Street|St|Road|Rd|Avenue|Ave|Lane|Ln|Marg|Nagar|Colony|Sector|Block|Apt|Flat|Floor)\b"
    r"(?:[,\s]+[A-Za-z\s]{2,30})?(?:[,\s-]+\d{6})?",
    re.IGNORECASE,
)


def redact_text(text: str) -> str:
    """Redact emails, card-like numbers, phone numbers, and street addresses."""
    result = _EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    result = _CARD_RE.sub("[REDACTED_CARD]", result)
    result = _ADDRESS_RE.sub("[REDACTED_ADDRESS]", result)
    result = _PHONE_RE.sub("[REDACTED_PHONE]", result)
    return result


def redact_payload(value: Any) -> Any:
    """Recursively redact strings inside dicts, lists, and tuples."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {k: redact_payload(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_payload(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_payload(item) for item in value)
    return value
