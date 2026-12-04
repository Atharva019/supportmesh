"""Build routine order replies and proposals from verified records."""

from __future__ import annotations

from supportmesh.agents.request_kind import eligibility_question_intent, requested_action
from supportmesh.policy import (
    GOODWILL_CREDIT_PAISE,
    OrderSnapshot,
    check_cancel_eligibility,
    check_shipping_delay_credit,
)
from supportmesh.state import Intent, ProposedAction, Resolution
from supportmesh.tools.schemas import OrderInfo, ShipmentStatusResult


def is_routine_order_request(intent: Intent | None, customer_text: str) -> bool:
    if intent == Intent.ORDER_STATUS:
        return True
    if intent not in {Intent.CANCEL_ORDER, Intent.SHIPPING_DELAY}:
        return False
    if eligibility_question_intent(customer_text) == intent:
        return True
    action = requested_action(customer_text)
    return (intent == Intent.CANCEL_ORDER and action == "cancel_order") or (
        intent == Intent.SHIPPING_DELAY and action == "issue_credit"
    )


def shipment_reply(order: OrderInfo, shipment: ShipmentStatusResult) -> Resolution:
    status = ((shipment.status if shipment.found else None) or order.status).replace("_", " ")
    reply = f"The latest recorded status for order {order.order_id} is **{status}**."
    if shipment.carrier:
        reply += f" Carrier: {shipment.carrier}."
    if shipment.tracking_number:
        reply += f" Tracking number: {shipment.tracking_number}."
    if shipment.updated_at:
        reply += f" Last shipment update: {shipment.updated_at.date().isoformat()}."
    return Resolution(draft_reply=reply)


def order_action(
    intent: Intent,
    order: OrderInfo,
    customer_id: str,
    *,
    inquiry: bool = False,
    policy_document: str | None = None,
) -> Resolution:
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
        if intent == Intent.CANCEL_ORDER and order.status == "shipped":
            reply += " Once it arrives, you can check whether it qualifies for a return."
        elif intent == Intent.SHIPPING_DELAY:
            reply += " Active shipments qualify from day 6 after the estimated delivery date."
        return Resolution(draft_reply=reply)

    if inquiry:
        reply = (
            f"Order {order.order_id} is {order.status}, so it can still be cancelled."
            if intent == Intent.CANCEL_ORDER
            else f"Order {order.order_id} qualifies for the one-time ₹100 delay credit."
        )
        return Resolution(draft_reply=reply)

    if policy_document and intent == Intent.CANCEL_ORDER:
        reply = (
            f"Order {order.order_id} is {order.status}. The cancellation policy allows "
            "cancellations at this stage. I can submit your cancellation request."
        )
    elif policy_document:
        reply = (
            "ShopNest's Shipping Delays and Goodwill Credit Policy (policy-shipping) offers "
            "a one-time ₹100 credit for active orders more than five days late. "
            f"I checked order {order.order_id} and can submit your credit request."
        )
    else:
        reply = (
            f"I can submit your cancellation request for order {order.order_id}."
            if intent == Intent.CANCEL_ORDER
            else f"I can submit your delivery-delay credit request for order {order.order_id}."
        )
    return Resolution(
        proposed_actions=[action],
        draft_reply=reply,
        cited_doc_ids=[policy_document] if policy_document else [],
    )
