"""Build ticket conversations from the redacted audit trail."""

import json
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from supportmesh.db.models import Ticket, TicketEvent
from supportmesh.redact import redact_text

CUSTOMER_FOLLOW_UP = "customer_follow_up"
CUSTOMER_REPLY_REQUESTED = "customer_reply_requested"
TICKET_SUBMITTED = "ticket_submitted"
TICKET_COMPLETED = "ticket_completed"
HANDOFF_CUSTOMER_REPLY = "handoff_customer_reply"
STAFF_REPLY = "staff_reply"
STAFF_RESOLVED = "staff_resolved"
HANDOFF_STATUSES = ("escalated", "failed")
_HANDOFF_EVENTS = (HANDOFF_CUSTOMER_REPLY, STAFF_REPLY, STAFF_RESOLVED)
_MESSAGE_EVENTS = (
    TICKET_SUBMITTED,
    CUSTOMER_FOLLOW_UP,
    CUSTOMER_REPLY_REQUESTED,
    TICKET_COMPLETED,
    *_HANDOFF_EVENTS,
)


class FollowUpRequest(BaseModel):
    message: str = Field(min_length=1)
    reply_to: str = Field(min_length=1, max_length=64)


class ConversationMessage(BaseModel):
    role: Literal["customer", "assistant", "staff"]
    text: str


class TicketConversation(BaseModel):
    messages: list[ConversationMessage]
    reply_to: str | None = None


async def conversation_events(session: AsyncSession, ticket_id: str) -> list[TicketEvent]:
    result = await session.scalars(
        select(TicketEvent)
        .where(TicketEvent.ticket_id == ticket_id, TicketEvent.event.in_(_MESSAGE_EVENTS))
        .order_by(TicketEvent.created_at, TicketEvent.id)
    )
    return list(result)


def pending_question(ticket: Ticket, events: list[TicketEvent]) -> str | None:
    if ticket.status == "resolved" and events and events[-1].event == CUSTOMER_REPLY_REQUESTED:
        return events[-1].id
    return None


def build_conversation(ticket: Ticket, events: list[TicketEvent]) -> TicketConversation:
    messages = [ConversationMessage(role="customer", text=redact_text(ticket.message))]
    for event in events:
        value = event.payload_json.get("message")
        if not isinstance(value, str) or event.event == TICKET_SUBMITTED:
            continue
        role: Literal["customer", "assistant", "staff"] = "assistant"
        if event.event in (CUSTOMER_FOLLOW_UP, HANDOFF_CUSTOMER_REPLY):
            role = "customer"
        elif event.event in (STAFF_REPLY, STAFF_RESOLVED):
            role = "staff"
        messages.append(ConversationMessage(role=role, text=redact_text(value)))

    # Tickets created before conversation support only have the final reply on the row.
    if (
        ticket.final_reply
        and not any(event.event in _HANDOFF_EVENTS for event in events)
        and (len(messages) == 1 or messages[-1].role == "customer")
    ):
        messages.append(
            ConversationMessage(role="assistant", text=redact_text(ticket.final_reply))
        )
    return TicketConversation(messages=messages, reply_to=pending_question(ticket, events))


def follow_up_context(
    ticket: Ticket, events: list[TicketEvent], reply: str, history_chars: int
) -> str:
    prior = build_conversation(ticket, events).messages[1:]
    history: list[dict[str, str]] = []
    for message in reversed(prior):
        if len(message.text) > history_chars:
            break
        history.append({"role": message.role, "text": message.text})
        history_chars -= len(message.text)
    # Keep tags from customer text inside the graph's untrusted data block.
    return (
        json.dumps(
            {
                "original_customer_message": redact_text(ticket.message),
                "previous_messages": list(reversed(history)),
                "latest_customer_reply": redact_text(reply),
            },
            ensure_ascii=False,
        )
        .replace("<", r"\u003c")
        .replace(">", r"\u003e")
    )
