import pytest

from supportmesh.agents.policy_answers import reviewed_section
from supportmesh.agents.request_kind import eligibility_question_intent, requested_action
from supportmesh.state import Intent


@pytest.mark.parametrize(
    "text",
    [
        "If I cancel order O-5007, would I get my money back? I have not decided yet.",
        "Can I still cancel my order?",
        "Am I eligible to cancel order O-5007?",
    ],
)
def test_cancel_question_does_not_authorize_a_write(text: str) -> None:
    assert requested_action(text) is None
    assert eligibility_question_intent(text) == Intent.CANCEL_ORDER


def test_direct_action_and_single_topic_policy_routing() -> None:
    assert requested_action("Could you please call off my order O-5007?") == "cancel_order"
    assert requested_action("If my order arrived damaged. Please refund it.") is None
    assert requested_action("Don't cancel my order O-5007.") is None
    assert reviewed_section("How many days do I have to return a regular delivered item?")
    assert reviewed_section("What is the return window for a Diwali sale item?") is None


def test_explicit_late_credit_for_one_order_has_deterministic_triage() -> None:
    from supportmesh.agents.triage import _deterministic_triage

    result = _deterministic_triage(
        "My Electric Kettle from order O-5008 is a week late. "
        "Can I get the late-delivery goodwill credit?"
    )
    assert result is not None
    assert result.intent == Intent.SHIPPING_DELAY and result.request_kind == "action"
    assert _deterministic_triage("Can I get a goodwill credit?") is None
    assert _deterministic_triage("My order O-5008 is late. Don't issue a credit.") is None


def test_delivery_credit_draft_cites_policy_without_claiming_the_order_delay() -> None:
    from datetime import UTC, datetime, timedelta

    from supportmesh.agents.order_resolution import order_action
    from supportmesh.tools.schemas import OrderInfo

    now = datetime.now(UTC)
    order = OrderInfo(
        order_id="O-5008",
        customer_id="C-1003",
        status="shipped",
        placed_at=now - timedelta(days=10),
        estimated_delivery_at=now - timedelta(days=7),
        total_paise=150_000,
    )
    resolution = order_action(
        Intent.SHIPPING_DELAY, order, "C-1003", policy_document="policy-shipping"
    )
    expected_reply = (
        "ShopNest's shipping policy (policy-shipping) offers a goodwill credit for eligible "
        "late deliveries. I can submit your request for order O-5008."
    )
    assert resolution.draft_reply == expected_reply
    assert resolution.proposed_actions[0].amount_paise == 10_000
    assert resolution.cited_doc_ids == ["policy-shipping"]
    without_policy = order_action(Intent.SHIPPING_DELAY, order, "C-1003")
    assert without_policy.cited_doc_ids == []


@pytest.mark.asyncio
async def test_only_reviewed_policy_text_can_skip_model_verification() -> None:
    from datetime import date
    from pathlib import Path
    from unittest.mock import AsyncMock

    from supportmesh.agents.policy_answers import lookup_policy_answer
    from supportmesh.db.models import KBChunk
    from supportmesh.kb.ingest import chunk_markdown, parse_kb_markdown

    doc = parse_kb_markdown(Path("data/kb/returns_policy.md"))
    chunk = KBChunk(
        id="policy-returns#c0",
        doc_id=doc.doc_id,
        title=doc.title,
        effective_date=doc.effective_date,
        chunk_text=f"{doc.title}\n{chunk_markdown(doc.body)[0]}",
    )
    session = AsyncMock()
    session.get.return_value = chunk
    section = ("policy-returns#c0", "Standard Return Window")
    answer = await lookup_policy_answer(session, section)
    assert answer is not None and "14 days" in answer.draft_reply
    assert answer.cited_doc_ids == ["policy-returns"]
    chunk.effective_date = date(2025, 1, 1)
    assert await lookup_policy_answer(session, section) is None
    chunk.effective_date = doc.effective_date
    chunk.chunk_text = chunk.chunk_text.replace("14 days", "30 days")
    assert await lookup_policy_answer(session, section) is None


def test_order_id_with_description_requires_consistent_selection() -> None:
    from datetime import date

    from supportmesh.agents.clarification import selected_order
    from supportmesh.state import OrderChoice

    choices = [
        OrderChoice(order_id="O-1", placed_on=date(2026, 12, 1), items=["Coffee Mug"]),
        OrderChoice(order_id="O-2", placed_on=date(2026, 12, 2), items=["Headphones"]),
    ]
    assert selected_order("It was O-1, the mug", choices) == "O-1"
    assert selected_order("The second one", choices) == "O-2"
    assert selected_order("Not O-1", choices) is None
    assert selected_order("O-1, the headphones", choices) is None


def test_requested_partial_refund_must_match_proposal_amount() -> None:
    from supportmesh.agents.clarification import CustomerRequest, checked_proposal
    from supportmesh.state import ProposedAction, Resolution

    request = CustomerRequest(
        Intent.REFUND_REQUEST, "Please refund order O-1 for ₹640.50", {"O-1"}, "issue_refund"
    )
    action = ProposedAction(type="issue_refund", order_id="O-1", amount_paise=64_050)
    resolution = Resolution(draft_reply="Refund requested", proposed_actions=[action])
    assert checked_proposal(resolution, request, "C-1") is None
    action.amount_paise = 64_000
    assert checked_proposal(resolution, request, "C-1") == {
        "error": "proposed_refund_amount_mismatch"
    }
