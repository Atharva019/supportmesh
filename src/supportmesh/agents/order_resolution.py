"""Build routine order replies and proposals from verified records."""

from __future__ import annotations

import re

from supportmesh.policy import (
    GOODWILL_CREDIT_PAISE,
    OrderSnapshot,
    check_cancel_eligibility,
    check_shipping_delay_credit,
)
from supportmesh.state import Intent, ProposedAction, Resolution
from supportmesh.tools.schemas import OrderInfo, ShipmentStatusResult

_CANCEL_REQUEST = re.compile(
    r"(?:please )?cancel (?:my |this )?order O-\d+(?: before it ships)?[.!]?",
    re.IGNORECASE,
)
_CREDIT_REQUEST = re.compile(
    r"(?:^|[.!?]\s+)(?:can i get|please apply|i would like) "
    r"(?:the |a )?(?:late-delivery )?goodwill credit[.?!]?\s*$",
    re.IGNORECASE,
)


def is_routine_order_request(intent: Intent | None, customer_text: str) -> bool:
    if intent == Intent.ORDER_STATUS:
        return True
    if intent == Intent.CANCEL_ORDER:
        return _CANCEL_REQUEST.fullmatch(customer_text.strip()) is not None
    return intent == Intent.SHIPPING_DELAY and _CREDIT_REQUEST.search(customer_text) is not None


def shipment_reply(order: OrderInfo, shipment: ShipmentStatusResult) -> Resolution:
    status = ((shipment.status if shipment.found else None) or order.status).replace("_", " ")
    reply = f"The latest recorded status for order {order.order_id} is **{status}**."
    if shipment.carrier:
        reply += f" Carrier: {shipment.carrier}."
    if shipment.tracking_number:
        reply += f" Tracking number: {shipment.tracking_number}."
    return Resolution(draft_reply=reply)


def order_action(intent: Intent, order: OrderInfo, customer_id: str) -> Resolution:
    snapshot = OrderSnapshot.model_validate(
        {**order.model_dump(), "item_tags": [item.tags for item in order.items]}
    )
    if intent == Intent.CANCEL_ORDER:
        decision = check_cancel_eligibility(snapshot, customer_id=customer_id)
        action = ProposedAction(type="cancel_order", order_id=order.order_id)
    else:
        decision = check_shipping_delay_credit(snapshot, customer_id=customer_id)
        action = ProposedAction(
            type="issue_credit", order_id=order.order_id, amount_paise=GOODWILL_CREDIT_PAISE
        )

    if not decision.allowed:
        reply = (
            f"I couldn't cancel order {order.order_id}. Its current status is {order.status}."
            if intent == Intent.CANCEL_ORDER
            else f"Order {order.order_id} doesn't qualify for a delivery-delay credit."
        )
        return Resolution(draft_reply=reply)

    return Resolution(
        proposed_actions=[action],
        draft_reply="Thank you for reaching out about your order.",
    )
