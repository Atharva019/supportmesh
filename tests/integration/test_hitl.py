"""Integration tests for Phase 4: Postgres HITL, restart-then-approve, replay, and audit."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langgraph.types import Command
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from supportmesh.agents.resolver import default_resolver_fake_responder
from supportmesh.api.main import create_app
from supportmesh.config import Settings, get_settings
from supportmesh.db.models import Credit, Order, Refund, Ticket
from supportmesh.graph import build_support_graph, open_postgres_checkpointer
from supportmesh.llm import FakeToolCallingChatModel
from supportmesh.seed import seed_database
from supportmesh.state import (
    CriticLLMOutput,
    Intent,
    ProposedAction,
    Resolution,
    TriageOutput,
)


def _make_hitl_llm_overrides() -> dict[str, Any]:
    """Build deterministic fake LLMs that propose a ₹6,400 refund for O-5002."""

    def _triage(_msgs: list[BaseMessage], _tools: list[dict[str, Any]]) -> AIMessage:
        return AIMessage(
            content=TriageOutput(
                intent=Intent.REFUND_REQUEST,
                urgency="medium",
                sentiment="neutral",
            ).model_dump_json()
        )

    def _resolver(_msgs: list[BaseMessage], _tools: list[dict[str, Any]]) -> AIMessage:
        return AIMessage(
            content=Resolution(
                proposed_actions=[
                    ProposedAction(
                        type="issue_refund",
                        order_id="O-5002",
                        amount_paise=640_000,
                        reason="Customer requested refund within 14-day return window.",
                    )
                ],
                draft_reply="Your refund of ₹6400 for order O-5002 has been queued for approval.",
                cited_doc_ids=[],
            ).model_dump_json()
        )

    def _critic(_msgs: list[BaseMessage], _tools: list[dict[str, Any]]) -> AIMessage:
        return AIMessage(
            content=CriticLLMOutput(
                passed=True,
                reasons=[],
                grounded_facts=True,
                policy_citations=True,
                polite_and_scoped=True,
            ).model_dump_json()
        )

    return {
        "triage_llm": FakeToolCallingChatModel(responder=_triage),
        "resolver_llm": FakeToolCallingChatModel(responder=_resolver),
        "critic_llm": FakeToolCallingChatModel(responder=_critic),
    }


def _make_settings(*, daily_ticket_cap: int = 200) -> Settings:
    base = get_settings()
    return Settings(
        app_env="ci",
        database_url=base.database_url,
        llm_provider="fake",
        llm_model="fake",
        embedding_provider="fake",
        embedding_model="fake",
        api_keys="test-api-key-1",
        approver_token=SecretStr("test-approver-token-1"),
        rate_limit_per_min=100,
        daily_ticket_cap=daily_ticket_cap,
    )


@pytest_asyncio.fixture
async def clean_seeded_db() -> AsyncIterator[None]:
    """Reset and deterministically seed Postgres before each HITL integration test."""
    base = get_settings()
    engine = create_async_engine(base.database_url.get_secret_value())
    async with engine.begin() as conn, AsyncSession(bind=conn, expire_on_commit=False) as session:
        await seed_database(session, commit=False)
    await engine.dispose()
    yield


@pytest.mark.asyncio
async def test_model_setup_failure_reaches_staff_on_the_same_ticket(clean_seeded_db: None) -> None:
    settings = _make_settings()
    settings.llm_provider = "unavailable"
    settings.llm_model = "broken-model"
    settings.customer_access_keys = {"C-1001": SecretStr("customer-fixture-key")}
    settings.staff_access_keys = {"worker": SecretStr("worker-fixture-key")}
    app = create_app(settings=settings)
    customer = {"X-Customer-Key": "customer-fixture-key"}
    worker = {"X-Staff-Token": "worker-fixture-key"}

    async with (
        app.router.lifespan_context(app),
        AsyncClient(
            transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
        ) as client,
    ):
        response = await client.post(
            "/v1/customer/tickets", headers=customer, json={"message": "Where is my order?"}
        )
        assert response.status_code == 202
        ticket_id = response.json()["ticket_id"]
        path = f"/v1/customer/tickets/{ticket_id}"
        ticket = (await client.get(path, headers=customer)).json()
        assert ticket["status"] == "failed"

        response = await client.post(
            f"{path}/conversation",
            headers=customer,
            json={
                "message": "The order number is O-5001.",
                "reply_to": ticket["conversation"]["reply_to"],
            },
        )
        assert response.status_code == 202
        queue = (await client.get("/v1/staff/tickets", headers=worker)).json()["tickets"]
        assert [entry["ticket_id"] for entry in queue] == [ticket_id]
        detail = (await client.get(f"/v1/staff/tickets/{ticket_id}", headers=worker)).json()
        assert detail["conversation"]["messages"][-1]["text"] == "The order number is O-5001."
        assert any(record["event"] == "ticket_failed" for record in detail["records"])


@pytest.mark.asyncio
async def test_customer_follow_up_continues_ticket_and_preserves_approval(
    clean_seeded_db: None,
) -> None:
    settings = _make_settings()
    api_headers = {"X-API-Key": "test-api-key-1"}
    app1 = create_app(settings=settings)
    async with (
        app1.router.lifespan_context(app1),
        AsyncClient(transport=ASGITransport(app=app1), base_url="http://test") as client,
    ):
        created = await client.post(
            "/v1/tickets",
            json={
                "customer_id": "C-1001",
                "message": "My order arrived damaged. Could you refund it?",
            },
            headers=api_headers,
        )
        assert created.status_code == 202
        path = f"/v1/tickets/{created.json()['ticket_id']}"
        first = await client.get(f"{path}/conversation", headers=api_headers)
        assert first.status_code == 200
        question = first.json()
        assert question["reply_to"]
        assert "share your order ID" in question["messages"][-1]["text"]

    def wrong_units(messages: list[BaseMessage], tools: list[dict[str, Any]]) -> AIMessage:
        message = default_resolver_fake_responder(messages, tools)
        if message.tool_calls:
            return message
        resolution = Resolution.model_validate_json(str(message.content))
        for action in resolution.proposed_actions:
            action.amount_paise //= 100
            action.is_damaged = False
        return AIMessage(content=resolution.model_dump_json())

    app2 = create_app(
        settings=settings,
        llm_overrides={"resolver_llm": FakeToolCallingChatModel(responder=wrong_units)},
    )
    async with (
        app2.router.lifespan_context(app2),
        AsyncClient(transport=ASGITransport(app=app2), base_url="http://test") as client,
    ):
        wrong_order = await client.post(
            f"{path}/conversation",
            headers=api_headers,
            json={"reply_to": question["reply_to"], "message": "O-5003"},
        )
        assert wrong_order.status_code == 202
        second = (await client.get(f"{path}/conversation", headers=api_headers)).json()
        assert second["reply_to"] and second["reply_to"] != question["reply_to"]
        assert "couldn't find that order on your account" in second["messages"][-1]["text"]
        stale = await client.post(
            f"{path}/conversation",
            headers=api_headers,
            json={"reply_to": question["reply_to"], "message": "O-5002"},
        )
        assert stale.status_code == 409
        reply = {"reply_to": second["reply_to"], "message": "O-5002"}
        accepted, duplicate = await asyncio.gather(
            client.post(f"{path}/conversation", headers=api_headers, json=reply),
            client.post(f"{path}/conversation", headers=api_headers, json=reply),
        )
        assert sorted([accepted.status_code, duplicate.status_code]) == [202, 409]
        ticket = (await client.get(path, headers=api_headers)).json()
        assert ticket["status"] == "pending_approval"
        proposed = ticket["pending_action"]["proposed_actions"][0]
        assert proposed["order_id"] == "O-5002"
        assert proposed["amount_paise"] == 640_000
        assert proposed["is_damaged"] is True
        approval = await client.post(
            f"{path}/approval",
            headers={"X-Approver-Token": "test-approver-token-1"},
            json={"decision": "approve"},
        )
        assert approval.status_code == 200
        assert approval.json()["status"] == "resolved"
        final = (await client.get(f"{path}/conversation", headers=api_headers)).json()
        assert final["reply_to"] is None
        assert [message["role"] for message in final["messages"]] == ["customer", "assistant"] * 3
        assert final["messages"][-2]["text"] == "O-5002"
        final_reply = final["messages"][-1]["text"]
        assert final_reply == approval.json()["reply"]
        assert "issued a refund of ₹6,400.00 for order O-5002" in final_reply


@pytest.mark.asyncio
async def test_first_message_with_explicit_damaged_order_refund_reaches_approval(
    clean_seeded_db: None,
) -> None:
    calls: list[list[str | None]] = []

    def resolve(messages: list[BaseMessage], tools: list[dict[str, Any]]) -> AIMessage:
        calls.append([message.name for message in messages if isinstance(message, ToolMessage)])
        return default_resolver_fake_responder(messages, tools)

    app = create_app(
        settings=_make_settings(),
        llm_overrides={"resolver_llm": FakeToolCallingChatModel(responder=resolve)},
    )
    async with (
        app.router.lifespan_context(app),
        AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-API-Key": "test-api-key-1"},
        ) as client,
    ):
        created = await client.post(
            "/v1/tickets",
            json={
                "customer_id": "C-1001",
                "message": "My item from order O-5002 arrived damaged. Please issue a refund.",
            },
        )
        assert created.status_code == 202
        ticket = (await client.get(f"/v1/tickets/{created.json()['ticket_id']}")).json()
        assert ticket["status"] == "pending_approval"
        assert ticket["pending_action"]["proposed_actions"][0]["amount_paise"] == 640_000
    assert calls == []


@pytest.mark.asyncio
async def test_damaged_ticket_handles_missing_order_id_without_repeating_itself(
    clean_seeded_db: None,
) -> None:
    app = create_app(settings=_make_settings())
    async with (
        app.router.lifespan_context(app),
        AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-API-Key": "test-api-key-1"},
        ) as client,
    ):
        created = await client.post(
            "/v1/tickets",
            json={"customer_id": "C-1001", "message": "My item arrived damaged."},
        )
        assert created.status_code == 202
        path = f"/v1/tickets/{created.json()['ticket_id']}"
        conversation = (await client.get(f"{path}/conversation")).json()

        for message, expected in (
            ("I lost my order ID", "Wireless Headphones"),
            ("order ID: C-0001", "different item name"),
        ):
            response = await client.post(
                f"{path}/conversation",
                json={"reply_to": conversation["reply_to"], "message": message},
            )
            assert response.status_code == 202
            conversation = (await client.get(f"{path}/conversation")).json()
            assert expected in conversation["messages"][-1]["text"]
            assert conversation["reply_to"]

        response = await client.post(
            f"{path}/conversation",
            json={"reply_to": conversation["reply_to"], "message": "I still can't find it."},
        )
        assert response.status_code == 202
        conversation = (await client.get(f"{path}/conversation")).json()
        assert conversation["reply_to"] is None
        assert "human support specialist" in conversation["messages"][-1]["text"]
        assert (await client.get(path)).json()["status"] == "escalated"


@pytest.mark.asyncio
async def test_hitl_restart_then_approve_executes_refund_once(clean_seeded_db: None) -> None:
    """Submit high-value refund, restart API app, approve, and verify single refund + audit."""
    settings = _make_settings()
    api_headers = {"X-API-Key": "test-api-key-1"}
    approver_headers = {"X-Approver-Token": "test-approver-token-1"}

    # --- Process 1: submit ticket and pause at human_approval ---
    app1 = create_app(settings=settings, llm_overrides=_make_hitl_llm_overrides())
    async with (
        app1.router.lifespan_context(app1),
        AsyncClient(transport=ASGITransport(app=app1), base_url="http://test") as client,
    ):
        create_resp = await client.post(
            "/v1/tickets",
            json={
                "customer_id": "C-1001",
                "message": "Please refund order O-5002 for ₹6400, delivered 5 days ago.",
            },
            headers=api_headers,
        )
        assert create_resp.status_code == 202
        created = create_resp.json()
        assert created["status"] == "queued"
        ticket_id = created["ticket_id"]

        status_resp = await client.get(f"/v1/tickets/{ticket_id}", headers=api_headers)
        assert status_resp.status_code == 200
        status_body = status_resp.json()
        assert status_body["status"] == "pending_approval"
        assert status_body["pending_action"] is not None
        proposed = status_body["pending_action"]["proposed_actions"]
        assert len(proposed) == 1
        assert proposed[0]["order_id"] == "O-5002"
        assert proposed[0]["amount_paise"] == 640_000

    # app1 is now completely shut down (pool, checkpointer, engine closed).
    # --- Process 2: brand new app instance resumes from Postgres checkpointer ---
    app2 = create_app(settings=settings, llm_overrides=_make_hitl_llm_overrides())
    async with (
        app2.router.lifespan_context(app2),
        AsyncClient(transport=ASGITransport(app=app2), base_url="http://test") as client,
    ):
        approve_resp = await client.post(
            f"/v1/tickets/{ticket_id}/approval",
            json={"decision": "approve", "note": "Verified by support lead"},
            headers=approver_headers,
        )
        assert approve_resp.status_code == 200
        approved_body = approve_resp.json()
        assert approved_body["status"] == "resolved"
        assert approved_body["outcome"] == "resolved"
        assert approved_body["reply"]

        # Verify audit trail is complete
        events_resp = await client.get(f"/v1/tickets/{ticket_id}/events", headers=api_headers)
        assert events_resp.status_code == 200
        events = events_resp.json()
        event_names = [e["event"] for e in events]
        for required in (
            "ticket_submitted",
            "triage_completed",
            "retrieve_completed",
            "resolver_completed",
            "critic_completed",
            "approval_gate_completed",
            "approval_requested",
            "approval_decision",
            "human_approval_completed",
            "executor_completed",
            "respond_completed",
            "ticket_completed",
        ):
            assert required in event_names

    # Verify DB has exactly one refund for O-5002 with this ticket's idempotency key
    engine = create_async_engine(settings.database_url.get_secret_value())
    async with AsyncSession(engine) as session:
        refund_count = (
            await session.execute(
                select(func.count(Refund.id)).where(
                    Refund.order_id == "O-5002",
                    Refund.idempotency_key == f"{ticket_id}:0:issue_refund",
                )
            )
        ).scalar_one()
        assert refund_count == 1
    await engine.dispose()


@pytest.mark.asyncio
async def test_hitl_double_approve_does_not_create_second_refund(clean_seeded_db: None) -> None:
    """Replaying approve via HTTP or resuming executor twice never creates a second refund."""
    settings = _make_settings()
    api_headers = {"X-API-Key": "test-api-key-1"}
    approver_headers = {"X-Approver-Token": "test-approver-token-1"}

    app = create_app(settings=settings, llm_overrides=_make_hitl_llm_overrides())
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        r_create = await client.post(
            "/v1/tickets",
            json={"customer_id": "C-1001", "message": "Refund my order O-5002 please."},
            headers=api_headers,
        )
        assert r_create.status_code == 202
        ticket_id = r_create.json()["ticket_id"]

        review_path = f"/v1/staff/tickets/{ticket_id}"
        review = (await client.get(review_path, headers=approver_headers)).json()
        approval = review["approval_request"]
        assert review["status"] == "pending_approval"
        assert approval["payload"]["pending_action"]

        approval_path = f"/v1/tickets/{ticket_id}/approval"
        stale = await client.post(
            approval_path,
            json={"decision": "approve", "request_id": "old-request"},
            headers=approver_headers,
        )
        assert stale.status_code == 409
        approvals = await asyncio.gather(
            *[
                client.post(
                    approval_path,
                    json={"decision": "approve", "request_id": approval["id"], "note": "Verified"},
                    headers=approver_headers,
                )
                for _ in range(2)
            ]
        )
        assert sorted(response.status_code for response in approvals) == [200, 409]
        review = (await client.get(review_path, headers=approver_headers)).json()
        assert review["status"] == "resolved"
        decisions = [
            record for record in review["records"] if record["event"] == "approval_decision"
        ]
        assert len(decisions) == 1
        assert decisions[0]["payload"] == {"decision": "approved", "note": "Verified"}
        receipt = next(
            record for record in review["records"] if record["event"] == "executor_completed"
        )
        assert receipt["payload"]["executed"][0]["success"]

    # Even if graph.ainvoke(Command(resume="approved")) is replayed directly against Postgres,
    # idempotency_key prevents a second refund row.
    engine = create_async_engine(settings.database_url.get_secret_value())
    async with (
        open_postgres_checkpointer(settings.database_url.get_secret_value()) as cp,
        AsyncSession(engine) as session,
    ):
        graph = build_support_graph(session, auto_approve_over_limit=False, checkpointer=cp)
        await graph.ainvoke(
            Command(resume="approved"),
            config={"configurable": {"thread_id": ticket_id}},
        )
        refund_count = (
            await session.execute(
                select(func.count(Refund.id)).where(
                    Refund.idempotency_key == f"{ticket_id}:0:issue_refund"
                )
            )
        ).scalar_one()
        assert refund_count == 1
    await engine.dispose()


@pytest.mark.asyncio
async def test_hitl_reject_escalates_and_writes_no_refund(clean_seeded_db: None) -> None:
    """Rejecting an approval escalates the ticket, adds a note, and writes no refund."""
    settings = _make_settings()
    api_headers = {"X-API-Key": "test-api-key-1"}
    approver_headers = {"X-Approver-Token": "test-approver-token-1"}

    app = create_app(settings=settings, llm_overrides=_make_hitl_llm_overrides())
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        r_create = await client.post(
            "/v1/tickets",
            json={"customer_id": "C-1001", "message": "I want a refund for order O-5002."},
            headers=api_headers,
        )
        ticket_id = r_create.json()["ticket_id"]

        review_path = f"/v1/staff/tickets/{ticket_id}"
        request_id = (await client.get(review_path, headers=approver_headers)).json()[
            "approval_request"
        ]["id"]
        r_rej = await client.post(
            f"/v1/tickets/{ticket_id}/approval",
            json={
                "decision": "reject",
                "note": "Need manual inspection",
                "request_id": request_id,
            },
            headers=approver_headers,
        )
        assert r_rej.status_code == 200
        body = r_rej.json()
        assert body["status"] == "escalated"
        assert body["outcome"] == "escalated"

        events_resp = await client.get(f"/v1/tickets/{ticket_id}/events", headers=api_headers)
        event_names = [e["event"] for e in events_resp.json()]
        assert "approval_decision" in event_names
        assert "escalate_completed" in event_names
        assert "executor_completed" not in event_names
        review = (await client.get(review_path, headers=approver_headers)).json()
        assert review["approval_request"] is None
        assert any(
            record["event"] == "approval_decision" and record["payload"]["decision"] == "rejected"
            for record in review["records"]
        )

    engine = create_async_engine(settings.database_url.get_secret_value())
    async with AsyncSession(engine) as session:
        refund_count = (
            await session.execute(select(func.count(Refund.id)).where(Refund.order_id == "O-5002"))
        ).scalar_one()
        assert refund_count == 0
    await engine.dispose()


@pytest.mark.asyncio
async def test_audit_trail_redacts_pii(clean_seeded_db: None) -> None:
    """Ticket events returned by GET /v1/tickets/{id}/events must redact all PII."""
    settings = _make_settings()
    api_headers = {"X-API-Key": "test-api-key-1"}
    raw_email = "leak.check@example.test"
    raw_phone = "+91-9876543210"
    raw_card = "4111-2222-3333-4444"
    raw_addr = "12 MG Road, Bengaluru 560001"

    app = create_app(settings=settings)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        resp = await client.post(
            "/v1/tickets",
            json={
                "customer_id": "C-1001",
                "message": (
                    f"Status for O-5001? Email {raw_email}, phone {raw_phone}, "
                    f"card {raw_card}, address {raw_addr}."
                ),
            },
            headers=api_headers,
        )
        assert resp.status_code == 202
        ticket_id = resp.json()["ticket_id"]

        events_resp = await client.get(f"/v1/tickets/{ticket_id}/events", headers=api_headers)
        assert events_resp.status_code == 200
        event_times = [event["created_at"] for event in events_resp.json()]
        assert event_times == sorted(event_times)
        raw_json = events_resp.text
        for secret in (raw_email, raw_phone, raw_card, "12 MG Road"):
            assert secret not in raw_json
        assert "[REDACTED_EMAIL]" in raw_json
        assert "[REDACTED_PHONE]" in raw_json
        assert "[REDACTED_CARD]" in raw_json
        assert "[REDACTED_ADDRESS]" in raw_json


@pytest.mark.asyncio
async def test_readiness_and_daily_ticket_cap(clean_seeded_db: None) -> None:
    """GET /v1/ready succeeds with Postgres and daily_ticket_cap returns 429."""
    settings = _make_settings(daily_ticket_cap=1)
    api_headers = {"X-API-Key": "test-api-key-1"}

    app = create_app(settings=settings)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        ready_resp = await client.get("/v1/ready")
        assert ready_resp.status_code == 200
        assert ready_resp.json() == {"status": "ready"}

        r1 = await client.post(
            "/v1/tickets",
            json={"customer_id": "C-1001", "message": "What is the return window?"},
            headers=api_headers,
        )
        assert r1.status_code == 202

        r2 = await client.post(
            "/v1/tickets",
            json={"customer_id": "C-1001", "message": "Another question"},
            headers=api_headers,
        )
        assert r2.status_code == 429


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("customer", "message", "expected_status", "reply_text"),
    [
        ("C-1001", "What is the delivery status?", "resolved", "Please share your order ID"),
        ("C-1001", "What is the status of order O-5003?", "resolved", "on your account"),
        ("C-1001", "What is the status of order O-5001?", "resolved", "DLV-5001-IN"),
        ("C-1003", "Please cancel my order O-5007 before it ships.", "resolved", "cancelled"),
        ("C-1003", "Please cancel my order O-5008.", "resolved", "couldn't cancel"),
        (
            "C-1003",
            "Order O-5008 is late. Can I get the late-delivery goodwill credit?",
            "resolved",
            "₹100.00",
        ),
        (
            "C-1003",
            "Order O-5007 is late. Can I get the late-delivery goodwill credit?",
            "resolved",
            "doesn't qualify",
        ),
        (
            "C-1002",
            "Order O-5005 arrived damaged. Please issue a refund.",
            "resolved",
            "non-refundable",
        ),
        (
            "C-1004",
            "Order O-5009 arrived damaged. Please issue a refund.",
            "escalated",
            "human support specialist",
        ),
    ],
)
async def test_routine_order_workflows_use_verified_records(
    clean_seeded_db: None,
    customer: str,
    message: str,
    expected_status: str,
    reply_text: str,
) -> None:
    def unexpected_resolver(
        _messages: list[BaseMessage], _tools: list[dict[str, Any]]
    ) -> AIMessage:
        raise AssertionError("The routine path should use only read tools and verified data")

    app = create_app(
        settings=_make_settings(),
        llm_overrides={"resolver_llm": FakeToolCallingChatModel(responder=unexpected_resolver)},
    )
    async with (
        app.router.lifespan_context(app),
        AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-API-Key": "test-api-key-1"},
        ) as client,
    ):
        response = await client.post(
            "/v1/tickets", json={"customer_id": customer, "message": message}
        )
        assert response.status_code == 202
        path = f"/v1/tickets/{response.json()['ticket_id']}"
        assert (await client.get(path)).json()["status"] == expected_status
        conversation = (await client.get(f"{path}/conversation")).json()
        assert reply_text in conversation["messages"][-1]["text"]
        assert bool(conversation["reply_to"]) == (
            reply_text in {"Please share your order ID", "on your account"}
        )
        events = (await client.get(f"{path}/events")).json()
        if expected_status == "escalated":
            assert any(
                event["payload"].get("escalation_reason") == "VELOCITY_LIMIT_EXCEEDED"
                for event in events
            )
        elif reply_text in {"cancelled", "₹100.00"}:
            critic = next(
                event["payload"]["critic"]
                for event in events
                if event["node"] == "critic" and event["event"] == "critic_completed"
            )
            assert critic["passed"] and all(critic["language_checks"].values())
            assert any(event["event"] == "executor_completed" for event in events)
            staff = {"X-Approver-Token": "test-approver-token-1"}
            history = await client.get(
                f"/v1/staff/tickets/{response.json()['ticket_id']}", headers=staff
            )
            records = history.json()["records"]
            assert not any(record["event"] == "approval_decision" for record in records)
            assert any(
                record["event"] == "executor_completed"
                and record["payload"]["executed"][0]["success"]
                for record in records
            )

        else:
            assert not any(event["event"] == "executor_completed" for event in events)
        if reply_text == "₹100.00":
            repeated = await client.post(
                "/v1/tickets", json={"customer_id": customer, "message": message}
            )
            assert repeated.status_code == 202

    engine = create_async_engine(get_settings().database_url.get_secret_value())
    try:
        async with AsyncSession(engine) as session:
            if reply_text == "cancelled":
                order = await session.get(Order, "O-5007")
                assert order is not None and order.status == "cancelled"
            if reply_text == "₹100.00":
                amounts = list(await session.scalars(select(Credit.amount_paise)))
                assert amounts == [10_000]
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_policy_reply_survives_conversation_redaction(clean_seeded_db: None) -> None:
    reply = (
        "Returns submitted on day 15 or later are outside the standard window "
        "and not eligible for a refund."
    )

    def model_reply(_messages: list[BaseMessage], _tools: list[dict[str, Any]]) -> AIMessage:
        return AIMessage(content=Resolution(draft_reply=reply).model_dump_json())

    app = create_app(
        settings=_make_settings(),
        llm_overrides={"resolver_llm": FakeToolCallingChatModel(responder=model_reply)},
    )
    async with (
        app.router.lifespan_context(app),
        AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-API-Key": "test-api-key-1"},
        ) as client,
    ):
        result = await client.post(
            "/v1/tickets",
            json={"customer_id": "C-1001", "message": "How many days is the standard window?"},
        )
        assert result.status_code == 202
        conversation = await client.get(f"/v1/tickets/{result.json()['ticket_id']}/conversation")
        assert conversation.json()["messages"][-1]["text"] == reply


@pytest.mark.asyncio
async def test_support_workspaces_handoff(clean_seeded_db: None) -> None:
    settings = _make_settings().model_copy(
        update={
            "customer_access_keys": {
                "C-1001": SecretStr("sandbox-one"),
                "C-1002": SecretStr("sandbox-two"),
            }
        }
    )
    customer = {"X-Customer-Key": "sandbox-one"}
    other_customer = {"X-Customer-Key": "sandbox-two"}
    staff = {"X-Approver-Token": "test-approver-token-1"}
    engine = create_async_engine(settings.database_url.get_secret_value())
    async with AsyncSession(engine) as db:
        db.add(
            Ticket(
                id="T-old",
                customer_id="C-1001",
                message="My previous ticket.",
                status="failed",
                outcome="escalated",
                final_reply="This needs human review.",
            )
        )
        await db.commit()
    await engine.dispose()
    app = create_app(settings=settings)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        customers = "/v1/customer/tickets"
        workspace = "/v1/staff/tickets"
        assert (await client.get(workspace, headers=customer)).status_code == 401
        assert (await client.get(customers, headers=staff)).status_code == 401
        created = await client.post(
            customers,
            headers=customer,
            json={"message": "My ShopNest account was taken over."},
        )
        assert created.status_code == 202
        ticket_id = created.json()["ticket_id"]
        ticket_path = f"{customers}/{ticket_id}"
        staff_path = f"{workspace}/{ticket_id}"
        assert (await client.get(ticket_path, headers=other_customer)).status_code == 404
        assert (await client.get(customers, headers=other_customer)).json()["tickets"] == []
        assert (
            await client.post(
                f"{ticket_path}/conversation",
                headers=other_customer,
                json={"message": "Other person's ticket", "reply_to": ticket_id},
            )
        ).status_code == 404
        assert (
            await client.post(
                f"/v1/tickets/{ticket_id}/approval",
                headers=customer,
                json={"decision": "approve"},
            )
        ).status_code in (401, 403)
        queue = (await client.get(workspace, headers=staff)).json()["tickets"]
        assert ticket_id in [ticket["ticket_id"] for ticket in queue]

        assert "T-old" in [ticket["ticket_id"] for ticket in queue]
        old = (await client.get(f"{workspace}/T-old", headers=staff)).json()
        assert old["conversation"]["messages"][-1]["text"] == "This needs human review."
        assert old["escalation_reason"] is None
        reply = await client.post(
            f"{workspace}/T-old/conversation",
            headers=staff,
            json={
                "message": "We reviewed the old ticket.",
                "reply_to": old["conversation"]["reply_to"],
            },
        )
        assert reply.status_code == 202
        old_customer = (await client.get(f"{customers}/T-old", headers=customer)).json()
        assert [msg["role"] for msg in old_customer["conversation"]["messages"]] == [
            "customer",
            "assistant",
            "staff",
        ]

        handoff = (await client.get(ticket_path, headers=customer)).json()
        assert handoff["status"] == "escalated"
        assert "pending_action" not in handoff
        assert "records" not in handoff
        customer_reply = {
            "message": "I can still access my recovery email.",
            "reply_to": handoff["conversation"]["reply_to"],
        }
        sent = await client.post(
            f"{ticket_path}/conversation", headers=customer, json=customer_reply
        )
        duplicate = await client.post(
            f"{ticket_path}/conversation", headers=customer, json=customer_reply
        )
        assert (sent.status_code, duplicate.status_code) == (202, 409)
        reviewed = (await client.get(staff_path, headers=staff)).json()
        assert reviewed["escalation_reason"]
        assert reviewed["conversation"]["messages"][-1]["text"] == customer_reply["message"]

        resolution = {
            "message": "Your account access was restored.",
            "reply_to": reviewed["conversation"]["reply_to"],
            "resolve": True,
        }
        results = await asyncio.gather(
            *[
                client.post(f"{staff_path}/conversation", headers=staff, json=resolution)
                for _ in range(2)
            ]
        )
        assert sorted(response.status_code for response in results) == [202, 409]
        resolved = (await client.get(ticket_path, headers=customer)).json()
        assert resolved["status"] == "resolved"
        assert resolved["conversation"]["reply_to"] is None
        assert resolved["conversation"]["messages"][-1] == {
            "role": "staff",
            "text": resolution["message"],
        }
        history = (await client.get(f"{workspace}?view=resolved", headers=staff)).json()
        assert ticket_id in [ticket["ticket_id"] for ticket in history["tickets"]]


@pytest.mark.asyncio
async def test_lost_headphones_order_reaches_approval_and_rechecks_current_state(
    clean_seeded_db: None,
) -> None:
    settings = _make_settings()
    app = create_app(settings=settings)
    engine = create_async_engine(settings.database_url.get_secret_value())
    try:
        async with (
            app.router.lifespan_context(app),
            AsyncClient(
                transport=ASGITransport(app=app),
                base_url="http://test",
                headers={"X-API-Key": settings.api_key_set.pop()},
            ) as client,
        ):
            started = await client.post(
                "/v1/tickets",
                json={
                    "customer_id": "C-1001",
                    "message": "My Wireless Headphones arrived damaged. I lost my order ID.",
                },
            )
            assert started.status_code == 202
            ticket = f"/v1/tickets/{started.json()['ticket_id']}"
            conversation = (await client.get(f"{ticket}/conversation")).json()
            options = conversation["messages"][-1]["text"]
            assert "Wireless Headphones" in options and "O-5002" in options
            assert "O-5003" not in options and "O-5001" not in options
            selected = await client.post(
                f"{ticket}/conversation",
                json={
                    "message": "The headphones",
                    "reply_to": conversation["reply_to"],
                },
            )
            assert selected.status_code == 202
            conversation = (await client.get(f"{ticket}/conversation")).json()
            assert "Would you like me to request a refund" in conversation["messages"][-1]["text"]
            assert (await client.get(ticket)).json()["status"] != "pending_approval"
            confirmed = await client.post(
                f"{ticket}/conversation",
                json={
                    "message": "Yes",
                    "reply_to": conversation["reply_to"],
                },
            )
            assert confirmed.status_code == 202
            pending = (await client.get(ticket)).json()
            assert pending["status"] == "pending_approval"
            assert pending["pending_action"]["proposed_actions"][0]["amount_paise"] == 640_000

            async with AsyncSession(engine) as session:
                assert not await session.scalar(
                    select(func.count(Refund.id)).where(Refund.order_id == "O-5002")
                )
                order = await session.get(Order, "O-5002")
                assert order is not None
                order.status = "cancelled"
                order.delivered_at = None
                await session.commit()

            decision = await client.post(
                f"{ticket}/approval",
                json={"decision": "approve"},
                headers={"X-Approver-Token": settings.approver_token.get_secret_value()},
            )
            assert decision.status_code == 200
            assert decision.json()["status"] == "escalated"
            async with AsyncSession(engine) as session:
                assert not await session.scalar(
                    select(func.count(Refund.id)).where(Refund.order_id == "O-5002")
                )
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_two_approved_tickets_cannot_refund_same_remaining_balance(
    clean_seeded_db: None,
) -> None:
    settings = _make_settings()
    app = create_app(settings=settings, llm_overrides=_make_hitl_llm_overrides())
    async with (
        app.router.lifespan_context(app),
        AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-API-Key": settings.api_key_set.pop()},
        ) as client,
    ):
        paths = []
        for _ in range(2):
            response = await client.post(
                "/v1/tickets",
                json={
                    "customer_id": "C-1001",
                    "message": "Refund my order O-5002 please.",
                },
            )
            assert response.status_code == 202
            path = f"/v1/tickets/{response.json()['ticket_id']}"
            assert (await client.get(path)).json()["status"] == "pending_approval"
            paths.append(path)
        decisions = await asyncio.gather(
            *(
                client.post(
                    f"{path}/approval",
                    json={"decision": "approve"},
                    headers={"X-Approver-Token": settings.approver_token.get_secret_value()},
                )
                for path in paths
            )
        )
        assert all(response.status_code == 200 for response in decisions)
        assert sorted(response.json()["status"] for response in decisions) == [
            "escalated",
            "resolved",
        ]
    engine = create_async_engine(settings.database_url.get_secret_value())
    try:
        async with AsyncSession(engine) as session:
            amounts = await session.scalars(
                select(Refund.amount_paise).where(Refund.order_id == "O-5002")
            )
            assert list(amounts) == [640_000]
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_named_staff_balance_handoffs_and_lead_permissions(clean_seeded_db: None) -> None:
    settings = _make_settings()
    settings.staff_access_keys = {
        "worker-a": SecretStr("worker-a-key"),
        "worker-b": SecretStr("worker-b-key"),
    }
    settings.lead_access_keys = {"lead": SecretStr("lead-key")}
    app = create_app(settings=settings)
    api = {"X-API-Key": "test-api-key-1"}
    worker_a = {"X-Staff-Token": "worker-a-key"}
    worker_b = {"X-Staff-Token": "worker-b-key"}
    lead = {"X-Staff-Token": "lead-key"}
    queue = "/v1/staff/tickets"
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):

        async def handoff() -> str:
            result = await client.post(
                "/v1/tickets",
                headers=api,
                json={"customer_id": "C-1001", "message": "My ShopNest account was taken over."},
            )
            assert result.status_code == 202
            return result.json()["ticket_id"]

        for worker in (worker_a, worker_b):
            response = await client.put(
                "/v1/staff/availability", headers=worker, json={"available": True}
            )
            assert response.status_code == 200
        ids = await asyncio.gather(*(handoff() for _ in range(4)))
        a = (await client.get(queue, headers=worker_a)).json()["tickets"]
        b = (await client.get(queue, headers=worker_b)).json()["tickets"]
        assert len(a) == len(b) == 2
        assert {row["ticket_id"] for row in a + b} == set(ids)
        ticket = a[0]["ticket_id"]
        assert (await client.get(f"{queue}/{ticket}", headers=worker_b)).status_code == 404
        assert (
            await client.post(
                f"/v1/tickets/{ticket}/approval", headers=worker_a, json={"decision": "approve"}
            )
        ).status_code == 403
        assert (
            await client.put(
                f"{queue}/{ticket}/assignment", headers=lead, json={"assignee_id": "worker-b"}
            )
        ).status_code == 200
        assert (await client.get(f"{queue}/{ticket}", headers=worker_a)).status_code == 404
        assert (await client.get(f"{queue}/{ticket}", headers=worker_b)).status_code == 200
        for worker in (worker_a, worker_b):
            response = await client.put(
                "/v1/staff/availability", headers=worker, json={"available": False}
            )
            assert response.status_code == 200
        unassigned = await handoff()
        assert (await client.get(f"{queue}/{unassigned}", headers=lead)).json()[
            "assignee_id"
        ] is None
        dashboard = (await client.get("/v1/staff/dashboard", headers=lead)).json()
        assert dashboard["unassigned"] == 1
