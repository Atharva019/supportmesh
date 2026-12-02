"""Unit tests for PII redaction."""

from __future__ import annotations

from supportmesh.redact import redact_payload, redact_text


def test_redacts_emails() -> None:
    text = "Contact me at aarav.sharma@example.test or support@shopnest.in."
    redacted = redact_text(text)
    assert "aarav.sharma@example.test" not in redacted
    assert "support@shopnest.in" not in redacted
    assert redacted.count("[REDACTED_EMAIL]") == 2


def test_redacts_phones() -> None:
    text = "Call +91-9876543210 or 98765 43210 for delivery."
    redacted = redact_text(text)
    assert "9876543210" not in redacted
    assert "98765 43210" not in redacted
    assert "[REDACTED_PHONE]" in redacted


def test_redacts_card_numbers() -> None:
    text = "Charged on card 4111-1111-1111-1234 and 5500000000000004."
    redacted = redact_text(text)
    assert "4111-1111-1111-1234" not in redacted
    assert "5500000000000004" not in redacted
    assert redacted.count("[REDACTED_CARD]") == 2


def test_redacts_addresses() -> None:
    text = "Ship to 42 MG Road, Bengaluru, 560001 please."
    redacted = redact_text(text)
    assert "42 MG Road" not in redacted
    assert "[REDACTED_ADDRESS]" in redacted


def test_preserves_order_and_customer_ids() -> None:
    text = "Order O-5001 for customer C-1001 amount ₹1,500."
    assert redact_text(text) == text


def test_redact_payload_nested() -> None:
    payload = {
        "customer_id": "C-1001",
        "message": "Email me at test@example.test or +91 9876543210",
        "nested": [{"note": "Card 4111 2222 3333 4444"}],
    }
    redacted = redact_payload(payload)
    assert redacted["customer_id"] == "C-1001"
    assert "[REDACTED_EMAIL]" in redacted["message"]
    assert "[REDACTED_PHONE]" in redacted["message"]
    assert redacted["nested"][0]["note"] == "Card [REDACTED_CARD]"


def test_redaction_preserves_return_policy_sentence() -> None:
    reply = (
        "Returns submitted on day 15 or later are outside the standard window "
        "and not eligible for a refund."
    )
    assert redact_text(reply) == reply
