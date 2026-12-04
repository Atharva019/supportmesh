"""Recover a missing order or action on the same customer ticket."""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from supportmesh.agents.request_kind import (
    ActionType,
    eligibility_question,
    eligibility_question_intent,
    requested_action,
    tracking_question,
)
from supportmesh.db.models import Order
from supportmesh.state import Intent, OrderChoice, OrderClarification, Resolution, TicketState

_MONEY = re.compile(r"(?:₹|\b(?:inr|rs\.?)\s*)(\d+(?:,\d{3})*(?:\.\d{1,2})?)(?!\d|[.,]\d)", re.I)
_PARTIAL = re.compile(r"\b(?:partial|half|quarter|portion|percent|paise|rupees?)\b|[%₹]", re.I)


def refund_amount(text: str) -> int | None:
    amounts = _MONEY.findall(text)
    if len(amounts) != 1:
        return None
    return int(Decimal(amounts[0].replace(",", "")) * 100)


ORDER_ID = re.compile(r"\bO-\d+\b", re.I)
_ORDER_INTENTS = {
    Intent.ORDER_STATUS,
    Intent.CANCEL_ORDER,
    Intent.SHIPPING_DELAY,
    Intent.REFUND_REQUEST,
    Intent.DAMAGED_ITEM,
}
_ACTION_LABEL = {
    "issue_refund": "request a refund for",
    "cancel_order": "cancel",
    "issue_credit": "request a delivery-delay credit for",
}
_ACTION_INTENT = {
    "issue_refund": Intent.REFUND_REQUEST,
    "cancel_order": Intent.CANCEL_ORDER,
    "issue_credit": Intent.SHIPPING_DELAY,
}
_INTENT_ACTION: dict[Intent, ActionType] = {
    Intent.REFUND_REQUEST: "issue_refund",
    Intent.DAMAGED_ITEM: "issue_refund",
    Intent.CANCEL_ORDER: "cancel_order",
    Intent.SHIPPING_DELAY: "issue_credit",
}
_LOST = re.compile(
    r"\b(?:lost|misplaced|forgot|can't find|cannot find|don't (?:know|have))\b", re.I
)
_DECLINE = re.compile(
    r"(?:no(?: thanks| thank you)?|never ?mind|forget it|leave it|i changed my mind"
    r"|(?:don't|do not) (?:refund|cancel)(?: it| my order)?)"
)
_YES = re.compile(r"(?:yes(?: please|, please)?|please do|go ahead|yes,? go ahead|confirm)")
_NONE = re.compile(r"\b(?:none|neither|different order|another order|something else)\b", re.I)
_ORDINALS = (
    ("first", "1", "1st", "one"),
    ("second", "2", "2nd", "two"),
    ("third", "3", "3rd", "three"),
)
_FILLERS = frozenset(
    [
        "the",
        "a",
        "an",
        "my",
        "it",
        "its",
        "s",
        "was",
        "is",
        "i",
        "meant",
        "mean",
        "one",
        "ones",
        "order",
        "id",
        "option",
        "number",
        "please",
        "with",
        "that",
        "of",
        "on",
        "from",
        "placed",
        "bought",
        "purchased",
        "in",
        "yes",
    ]
)
_DATE_SELECTION = re.compile(
    r"\d-\d|\b(?:on|jan\w*|feb\w*|mar\w*|apr\w*|may|jun\w*|jul\w*|aug\w*"
    r"|sep\w*|oct\w*|nov\w*|dec\w*)\b",
    re.I,
)


@dataclass(frozen=True)
class CustomerRequest:
    intent: Intent
    text: str
    order_ids: set[str]
    action: ActionType | None


def _words(text: str) -> set[str]:
    return set(re.findall(r"[\w]+", text.casefold()))


def _order_words(choice: OrderChoice) -> set[str]:
    day = choice.placed_on
    return _words(
        " ".join(choice.items) + " " + day.isoformat() + day.strftime(" %B %b %d %Y")
    ) | {str(day.day)}


def selected_order(text: str, choices: list[OrderChoice]) -> str | None:
    """Match complete selections against the exact list that the customer saw."""
    explicit = {m.upper() for m in ORDER_ID.findall(text)}
    tokens = _words(ORDER_ID.sub("", text)) - _FILLERS
    if explicit:
        if len(explicit) != 1:
            return None
        order_id = next(iter(explicit))
        if not tokens:
            return order_id
        for index, choice in enumerate(choices):
            if choice.order_id == order_id:
                descriptors = _order_words(choice) | set(_ORDINALS[index])
                # A singular item description may follow the order number.
                descriptors |= {word.removesuffix("s") for word in descriptors}
                return order_id if tokens <= descriptors else None
        return None
    date_like = bool(_DATE_SELECTION.search(text))
    if not tokens and text.strip().casefold() == "one":
        tokens = {"one"}
    # Strip ordinal endings on calendar days ("November 23rd").
    if date_like:
        tokens = {re.sub(r"^(\d+)(?:st|nd|rd|th)$", r"\1", word) for word in tokens}
    matches = []
    for i, choice in enumerate(choices):
        words = _order_words(choice)
        if not date_like:
            words = {word for word in words if not word.isdigit()} | set(_ORDINALS[i])
        if tokens and tokens <= words:
            matches.append(choice.order_id)
    return matches[0] if len(matches) == 1 else None


def answers_order_question(pending: OrderClarification, text: str) -> bool:
    """Recognize clear replies to a server-authored question before running triage."""
    if pending.stage == "issue":
        return False
    normalized = " ".join(text.casefold().split()).strip(".!?, ")
    if _DECLINE.fullmatch(normalized):
        return True
    if pending.stage == "consent":
        return _YES.fullmatch(normalized) is not None
    return selected_order(text, pending.choices) is not None or bool(
        re.fullmatch(
            r"i (?:lost|forgot|misplaced|can't find) (?:my |the )?order (?:id|number)", normalized
        )
    )


async def recent_orders(session: AsyncSession, customer_id: str) -> list[OrderChoice]:
    result = await session.scalars(
        select(Order)
        .options(selectinload(Order.items))
        .where(
            Order.customer_id == customer_id,
            Order.placed_at >= datetime.now(UTC) - timedelta(days=90),
        )
        .order_by(Order.placed_at.desc(), Order.id)
    )
    return [
        OrderChoice(
            order_id=o.id, placed_on=o.placed_at.date(), items=[item.name for item in o.items]
        )
        for o in result
    ]


def plausible_orders(
    orders: list[OrderChoice], text: str, *, allow_recent: bool = True
) -> list[OrderChoice]:
    tokens = _words(text)
    matches = [
        order
        for order in orders
        if any(_words(item) and _words(item) <= tokens for item in order.items)
    ]
    return (matches or (orders if allow_recent else []))[:3]


def _choices_message(choices: list[OrderChoice]) -> str:
    if not choices:
        return "I couldn't match a recent purchase. What item did you buy, or when did you buy it?"
    lines = [
        f"{n}. {', '.join(o.items) or 'Order'} — {o.placed_on:%d %B %Y} ({o.order_id})"
        for n, o in enumerate(choices, 1)
    ]
    return (
        "Which of these purchases did you mean?\n\n"
        + "\n".join(lines)
        + "\n\nReply with the item, date or choice number. If none match, tell me another detail."
    )


def _ask(pending: OrderClarification, question: str) -> dict[str, Any]:
    if pending.attempts >= 2:
        detail = (
            f"Verified order {pending.order_id}."
            if pending.order_id
            else f"{len(pending.choices)} recent account orders offered."
        )
        return {
            "escalation_reason": (
                f"Two replies did not resolve the {pending.stage} question for "
                f"{pending.intent.value}. {detail} Staff should confirm the intended order "
                "and what the customer would like to do."
            )
        }
    return {
        "resolution": Resolution(draft_reply=question, needs_customer_reply=True),
        "outcome": "resolved",
        "awaiting_customer": True,
        "final_reply": question,
        "clarification": pending,
    }


def confirm_action(
    intent: Intent, request: str, order_id: str, *, attempts: int = 0
) -> dict[str, Any]:
    action = _INTENT_ACTION.get(intent)
    if action is None:
        return {"error": "action_does_not_match_intent"}
    amount = refund_amount(request) if action == "issue_refund" else None
    if action == "issue_refund" and amount is None and _PARTIAL.search(request):
        return {"escalation_reason": "Staff should confirm the exact requested refund amount."}
    label = _ACTION_LABEL[action]
    if amount is not None:
        rupees, paise = divmod(amount, 100)
        label = f"request a refund of ₹{rupees:,}.{paise:02d} for"
    return _ask(
        OrderClarification(
            stage="consent", intent=intent, request=request, order_id=order_id, attempts=attempts
        ),
        f"Would you like me to {label} order {order_id}? Please reply yes or no.",
    )


def _closed_reply() -> dict[str, Any]:
    reply = "Understood. I'll close this request without taking action on your order."
    return {
        "resolution": Resolution(draft_reply=reply),
        "outcome": "resolved",
        "final_reply": reply,
    }


async def prepare_request(
    state: TicketState, session: AsyncSession, lock: asyncio.Lock
) -> CustomerRequest | dict[str, Any]:
    intent = state.get("intent") or Intent.OTHER
    pending = state.get("clarification")
    latest = original = state["message"]
    if state.get("is_follow_up"):
        envelope = json.loads(latest)
        latest = envelope["latest_customer_reply"]
        original = envelope["original_customer_message"]
        if pending is None:  # Older question events have no structured context.
            pending = OrderClarification(stage="order_id", intent=intent, request=original)

    normalized = " ".join(latest.casefold().replace("\u2019", "'").split()).strip(".!?, ")
    if pending and _DECLINE.fullmatch(normalized):
        return _closed_reply()

    text = latest
    order_ids = {oid.upper() for oid in ORDER_ID.findall(latest)}
    action = requested_action(latest)
    inquiry = eligibility_question_intent(latest)
    if pending is not None:
        if pending.stage == "order_choice" and not action:
            selection, separator, instruction = latest.partition(". ")
            combined_action = requested_action(instruction) if separator else None
            if combined_action and len(order_ids) <= 1:
                selected = selected_order(selection, pending.choices)
                if selected and (not order_ids or selected in order_ids):
                    latest = instruction
                    text = instruction
                    order_ids = {selected}
                    action = combined_action
        old_intent = pending.intent
        changed_to = inquiry or (_ACTION_INTENT[action] if action else None)
        if tracking_question(latest):
            changed_to = Intent.ORDER_STATUS
        if changed_to is not None:
            intent = (
                Intent.DAMAGED_ITEM
                if changed_to == Intent.REFUND_REQUEST and old_intent == Intent.DAMAGED_ITEM
                else changed_to
            )
            if not order_ids and pending.order_id:
                order_ids = {pending.order_id}
        elif pending.stage == "issue":
            if intent == Intent.OTHER:
                return _ask(
                    pending.model_copy(update={"attempts": pending.attempts + 1}),
                    "What happened with your purchase, and what would you like help with?",
                )
        elif pending.stage == "consent":
            if _YES.fullmatch(normalized) and pending.order_id:
                return CustomerRequest(
                    old_intent, pending.request, {pending.order_id}, _INTENT_ACTION.get(old_intent)
                )
            if pending.order_id:
                return confirm_action(
                    old_intent, pending.request, pending.order_id, attempts=pending.attempts + 1
                )
            return {"error": "missing_confirmation_order"}
        else:
            selected = selected_order(latest, pending.choices)
            if selected:
                text = pending.request
                intent = old_intent
                order_ids = {selected}
                action = requested_action(text)
            else:
                # Switching to a menu after a lost ID gives the customer a new way to identify it.
                attempts = pending.attempts + int(pending.stage == "order_choice")
                async with lock:
                    recent = await recent_orders(session, state["customer_id"])
                clue = _words(latest) - _FILLERS
                if pending.stage == "order_choice" and not _NONE.search(latest):
                    matches = [o for o in recent if clue and clue <= _order_words(o)]
                    if matches and any(o not in pending.choices for o in matches):
                        options = matches[:3]
                        attempts = 0
                    else:
                        options = pending.choices
                else:
                    options = (
                        plausible_orders(recent, pending.request)
                        if pending.stage != "order_choice"
                        else pending.choices
                    )
                if pending.stage == "order_choice" and options == pending.choices:
                    prompt = "Do you remember a different item name or the date you bought it?"
                else:
                    prompt = _choices_message(options)
                # Unrecognized prose can withdraw an earlier instruction. Ask for consent again.
                request = pending.request
                if re.search(
                    r"\b(?:not|don't|instead|actually|only|rather|no longer)\b", normalized
                ):
                    request = latest
                return _ask(
                    pending.model_copy(
                        update={
                            "stage": "order_choice",
                            "choices": options,
                            "request": request,
                            "attempts": attempts,
                        }
                    ),
                    prompt,
                )

    if intent == Intent.OTHER:
        return _ask(
            OrderClarification(stage="issue", intent=intent, request=text),
            "Can I help you track an order, make a return, cancel a purchase, or something else?",
        )
    if not order_ids and intent in _ORDER_INTENTS:
        next_question = OrderClarification(stage="order_id", intent=intent, request=text)
        lost_id = _LOST.search(latest) is not None
        async with lock:
            options = plausible_orders(
                await recent_orders(session, state["customer_id"]), text, allow_recent=lost_id
            )
        if options or lost_id:
            return _ask(
                next_question.model_copy(update={"stage": "order_choice", "choices": options}),
                _choices_message(options),
            )
        return _ask(
            next_question,
            "Please share your order ID. If you can't find it, I can help identify the purchase.",
        )
    return CustomerRequest(intent, text, order_ids, action)


async def unknown_order(
    state: TicketState, session: AsyncSession, lock: asyncio.Lock, request: CustomerRequest
) -> dict[str, Any]:
    previous = state.get("clarification")
    attempts = previous.attempts + 1 if previous else 0
    async with lock:
        options = (await recent_orders(session, state["customer_id"]))[:3]
    return _ask(
        OrderClarification(
            stage="order_choice",
            intent=request.intent,
            request=request.text,
            choices=options,
            attempts=attempts,
        ),
        "I couldn't find that order on your account. " + _choices_message(options),
    )


def checked_proposal(
    resolution: Resolution, request: CustomerRequest, customer_id: str
) -> dict[str, Any] | None:
    actions = resolution.proposed_actions
    if not actions:
        return None
    if (
        len(actions) != 1
        or len(request.order_ids) != 1
        or actions[0].order_id not in request.order_ids
        or actions[0].customer_id not in (None, customer_id)
    ):
        return {"error": "proposed_action_target_mismatch"}
    if request.action is None:
        if eligibility_question(request.text):
            return {"error": "write_proposed_for_question"}
        return confirm_action(request.intent, request.text, next(iter(request.order_ids)))
    if request.action != actions[0].type:
        return {"error": "proposed_action_type_mismatch"}
    if request.action == "issue_refund":
        amount = refund_amount(request.text)
        if amount is not None and amount != actions[0].amount_paise:
            return {"error": "proposed_refund_amount_mismatch"}
        if amount is None and _PARTIAL.search(request.text):
            return {"escalation_reason": "Staff should confirm the exact requested refund amount."}
    return None
