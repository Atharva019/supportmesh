"""Resolver node: proposes policy-compliant actions using read-only tools."""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolCall,
    ToolMessage,
)
from langchain_core.tools import tool
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from supportmesh.agents.clarification import (
    ORDER_ID,
    checked_proposal,
    confirm_action,
    prepare_request,
    unknown_order,
)
from supportmesh.agents.order_resolution import (
    is_routine_order_request,
    order_action,
    shipment_reply,
)
from supportmesh.agents.request_kind import eligibility_question
from supportmesh.llm import FakeToolCallingChatModel, extract_text_content
from supportmesh.observability import get_logger, log_node_trace
from supportmesh.policy import GOODWILL_CREDIT_PAISE, SHIPPING_DELAY_DAYS_THRESHOLD
from supportmesh.prompts import load_prompt
from supportmesh.state import Intent, ProposedAction, Resolution, TicketState, ToolResult
from supportmesh.tools.read_tools import (
    check_refund_eligibility,
    get_customer_history,
    get_shipment_status,
    lookup_order,
)
from supportmesh.tools.schemas import OrderInfo

logger = get_logger(__name__)

_ORDER_ID_RE = ORDER_ID
_DOC_ID_RE = re.compile(r"doc_id=([A-Za-z0-9_-]+)")
_CUSTOM_REFUND_AMOUNT_RE = re.compile(
    r"\d|[₹%]|\b(?:partial|portion|half|quarter|percent|rupees?|paise|inr|rs)\b",
    re.IGNORECASE,
)
_EXPLICIT_REFUND_REQUEST_RE = re.compile(
    r"(?:^|[.!?]\s+)please (?:issue (?:me )?a refund|refund (?:it|(?:my|this) order))"
    r"\.?\s*$",
    re.IGNORECASE,
)


def _follow_up_payload(message: str) -> dict[str, Any]:
    if not message.lstrip().startswith("{"):
        return {}
    try:
        data = json.loads(message)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _customer_text(message: str) -> str:
    data = _follow_up_payload(message)
    original = data.get("original_customer_message")
    latest = data.get("latest_customer_reply")
    if isinstance(original, str) and isinstance(latest, str):
        return f"{latest}\n{original}"
    return message


def _damaged_refund_proposal(order_id: str, amount_paise: int) -> Resolution:
    return Resolution(
        proposed_actions=[
            ProposedAction(
                type="issue_refund",
                order_id=order_id,
                amount_paise=amount_paise,
                reason="Customer requested a refund for a damaged item.",
                is_damaged=True,
            )
        ],
        draft_reply=f"I can submit your refund request for order {order_id} for review.",
    )


def default_resolver_fake_responder(
    messages: list[BaseMessage],
    _bound_tools: list[dict[str, Any]],
) -> AIMessage:
    """Deterministic resolver responder for offline/CI runs when LLM_PROVIDER=fake."""
    human_msgs = [m for m in messages if isinstance(m, HumanMessage)]
    tool_msgs = [m for m in messages if isinstance(m, ToolMessage)]
    context_text = str(human_msgs[0].content) if human_msgs else ""
    _, opener, ticket_block = context_text.partition("<ticket_message>\n")
    ticket_text = _customer_text(
        ticket_block.partition("\n</ticket_message>")[0] if opener else context_text
    )
    lower = ticket_text.lower()

    order_match = _ORDER_ID_RE.search(ticket_text)
    order_id = order_match.group(0).upper() if order_match else None
    retrieved_docs = _DOC_ID_RE.findall(context_text)

    if not tool_msgs:
        calls: list[dict[str, Any]] = [
            {
                "id": "call_hist_1",
                "name": "tool_get_customer_history",
                "args": {},
            }
        ]
        if order_id:
            calls.append(
                {
                    "id": "call_lookup_1",
                    "name": "tool_lookup_order",
                    "args": {"order_id": order_id},
                }
            )
            calls.append(
                {
                    "id": "call_ship_1",
                    "name": "tool_get_shipment_status",
                    "args": {"order_id": order_id},
                }
            )
            calls.append(
                {
                    "id": "call_elig_1",
                    "name": "tool_check_refund_eligibility",
                    "args": {
                        "order_id": order_id,
                        "is_damaged": any(
                            w in lower for w in ("damaged", "broken", "cracked", "defective")
                        ),
                    },
                }
            )
        return AIMessage(
            content="",
            tool_calls=calls,
            usage_metadata={"input_tokens": 110, "output_tokens": 40, "total_tokens": 150},
        )

    order_data: dict[str, Any] | None = None
    elig_data: dict[str, Any] | None = None
    ship_data: dict[str, Any] | None = None
    cust_id = ""
    for tm in tool_msgs:
        name = getattr(tm, "name", "")
        try:
            parsed = json.loads(str(tm.content))
        except json.JSONDecodeError:
            continue
        if name == "tool_lookup_order" and parsed.get("found"):
            order_data = parsed.get("order")
        elif name == "tool_check_refund_eligibility":
            elig_data = parsed
        elif name == "tool_get_shipment_status" and parsed.get("found"):
            ship_data = parsed
        elif name == "tool_get_customer_history":
            cust_id = str(parsed.get("customer_id") or "")

    has_critic_rejection = (
        "<critic_feedback>" in context_text and "none" not in context_text.lower()
    )
    proposed: list[ProposedAction] = []
    cited: list[str] = []

    if has_critic_rejection:
        draft = (
            "I reviewed your request against our policy and cannot process an automated "
            "action for this ticket. Please let me know if you need further details."
        )
        cited = retrieved_docs[:1]
    elif "cancel" in lower and order_data is not None:
        status = order_data.get("status", "")
        if status in {"placed", "packed"}:
            proposed.append(
                ProposedAction(
                    type="cancel_order",
                    order_id=order_data["order_id"],
                    reason="Customer requested cancellation before shipping.",
                )
            )
            draft = f"Your order {order_data['order_id']} has been cancelled per ShopNest policy."
            cited = [d for d in retrieved_docs if "cancel" in d] or retrieved_docs[:1]
        else:
            draft = (
                f"Order {order_data['order_id']} is currently '{status}' and can no longer be "
                "cancelled."
            )
            cited = [d for d in retrieved_docs if "cancel" in d] or retrieved_docs[:1]
    elif (
        any(w in lower for w in ("delay", "late", "overdue", "credit")) and order_data is not None
    ):
        est_raw = order_data.get("estimated_delivery_at")
        status = order_data.get("status", "")
        eligible_delay = False
        if est_raw and status not in {"delivered", "cancelled"}:
            est_dt = datetime.fromisoformat(str(est_raw).replace("Z", "+00:00"))
            if (datetime.now(UTC) - est_dt).days > SHIPPING_DELAY_DAYS_THRESHOLD:
                eligible_delay = True
        if eligible_delay:
            proposed.append(
                ProposedAction(
                    type="issue_credit",
                    customer_id=order_data.get("customer_id") or cust_id,
                    order_id=order_data["order_id"],
                    amount_paise=GOODWILL_CREDIT_PAISE,
                    reason="Shipping delay exceeds 5 days past estimated delivery.",
                )
            )
            draft = (
                f"We apologize for the delay on order {order_data['order_id']}. "
                f"A goodwill credit of ₹{GOODWILL_CREDIT_PAISE // 100} has been applied."
            )
        else:
            draft = (
                f"Order {order_data['order_id']} is currently '{status}' and does not yet "
                "qualify for a shipping delay credit."
            )
        cited = [d for d in retrieved_docs if "shipping" in d] or retrieved_docs[:1]
    elif any(w in lower for w in ("refund", "return", "damaged", "broken", "cracked")):
        is_damaged = any(w in lower for w in ("damaged", "broken", "cracked", "defective"))
        if order_data is not None and elig_data is not None and elig_data.get("eligible"):
            remaining = int(order_data["total_paise"]) - int(
                order_data.get("already_refunded_paise", 0)
            )
            if remaining > 0:
                proposed.append(
                    ProposedAction(
                        type="issue_refund",
                        order_id=order_data["order_id"],
                        amount_paise=remaining,
                        reason="Damaged item refund" if is_damaged else "Customer return refund",
                        is_damaged=is_damaged,
                    )
                )
                rupees = remaining // 100
                draft = (
                    f"Your refund of ₹{rupees} for order {order_data['order_id']} "
                    "is eligible and has been queued."
                )
            else:
                draft = f"Order {order_data['order_id']} has already been fully refunded."
        elif order_data is not None and elig_data is not None:
            draft = (
                f"Order {order_data['order_id']} is not eligible for a refund: "
                f"{elig_data.get('reason', 'outside policy window')}."
            )
        else:
            draft = "I could not find a matching order for your account to process a refund."
        cited = [
            d
            for d in retrieved_docs
            if ("damaged" in d if is_damaged else "returns" in d or "limits" in d)
        ] or retrieved_docs[:1]
    elif order_data is not None:
        ship_status = ship_data.get("status") if ship_data else order_data.get("status")
        draft = f"Order {order_data['order_id']} currently has status '{ship_status}'."
        cited = retrieved_docs[:1]
    else:
        draft = (
            "Per ShopNest policy, standard returns are accepted within 14 days of delivery "
            "and damaged claims within 7 days."
        )
        cited = retrieved_docs[:1]

    res = Resolution(proposed_actions=proposed, draft_reply=draft, cited_doc_ids=cited)
    return AIMessage(
        content=res.model_dump_json(),
        usage_metadata={"input_tokens": 130, "output_tokens": 60, "total_tokens": 190},
    )


def _extract_tokens(msg: Any) -> int:
    if msg is None:
        return 0
    meta = getattr(msg, "usage_metadata", None) or {}
    return int(meta.get("total_tokens", 0))


def make_resolver_node(
    session: AsyncSession,
    *,
    session_lock: asyncio.Lock,
    llm: BaseChatModel,
    max_tool_calls: int = 6,
) -> Callable[[TicketState], Coroutine[Any, Any, dict[str, Any]]]:
    """Create the async resolver LangGraph node (read-only tools only)."""
    effective_llm: BaseChatModel = llm
    if isinstance(llm, FakeToolCallingChatModel) and llm.responder is None:
        effective_llm = FakeToolCallingChatModel(
            responder=default_resolver_fake_responder,
            model_name=llm.model_name,
        )

    system_prompt = load_prompt("resolver_v4.txt")

    async def resolver_node(state: TicketState) -> dict[str, Any]:
        request = await prepare_request(state, session, session_lock)
        if isinstance(request, dict):
            return request
        intent = request.intent
        is_damaged = intent == Intent.DAMAGED_ITEM
        customer_text = request.text
        order_ids = request.order_ids

        start = time.perf_counter()
        customer_id = state["customer_id"]
        tool_results: list[ToolResult] = list(state.get("tool_results") or [])
        tool_calls_used = int(state.get("tool_calls_used", 0))
        tokens = 0

        if (
            intent is not None
            and len(order_ids) == 1
            and (
                is_routine_order_request(intent, customer_text)
                or (intent == Intent.CANCEL_ORDER and request.action == "cancel_order")
                or (intent == Intent.SHIPPING_DELAY and request.action == "issue_credit")
            )
            and tool_calls_used + (2 if intent == Intent.ORDER_STATUS else 1) <= max_tool_calls
        ):
            order_id = next(iter(order_ids))
            args = {"order_id": order_id}
            async with session_lock:
                lookup = await lookup_order(session, customer_id=customer_id, order_id=order_id)
                tool_results.append(
                    ToolResult(
                        tool_name="tool_lookup_order",
                        args=args,
                        output=lookup.model_dump(mode="json"),
                    )
                )
                if lookup.order is None:
                    resolution = None
                elif intent == Intent.ORDER_STATUS:
                    shipment = await get_shipment_status(
                        session, customer_id=customer_id, order_id=order_id
                    )
                    tool_results.append(
                        ToolResult(
                            tool_name="tool_get_shipment_status",
                            args=args,
                            output=shipment.model_dump(mode="json"),
                        )
                    )
                    resolution = shipment_reply(lookup.order, shipment)
                else:
                    policy_id = (
                        "policy-cancel" if intent == Intent.CANCEL_ORDER else "policy-shipping"
                    )
                    resolution = order_action(
                        intent,
                        lookup.order,
                        customer_id,
                        inquiry=eligibility_question(customer_text) and request.action is None,
                        policy_document=policy_id
                        if any(chunk.doc_id == policy_id for chunk in state.get("retrieved", []))
                        else None,
                    )

            evidence = {
                "tool_results": tool_results,
                "tool_calls_used": tool_calls_used
                + 1
                + int(lookup.order is not None and intent == Intent.ORDER_STATUS),
            }
            if resolution is None:
                return {
                    **evidence,
                    **await unknown_order(state, session, session_lock, request),
                }
            if resolution.proposed_actions:
                return {
                    **evidence,
                    **(
                        checked_proposal(resolution, request, customer_id)
                        or {"resolution": resolution}
                    ),
                }
            return {
                **evidence,
                "resolution": resolution,
                "final_reply": resolution.draft_reply,
                "outcome": "resolved",
            }

        @tool
        async def tool_lookup_order(order_id: str) -> str:
            """Look up an order belonging to the current customer."""
            async with session_lock:
                res = await lookup_order(session, order_id=order_id, customer_id=customer_id)
            return res.model_dump_json()

        @tool
        async def tool_get_customer_history() -> str:
            """Get last 90 days of orders, refunds, and tickets for the current customer."""
            async with session_lock:
                res = await get_customer_history(session, customer_id=customer_id)
            return res.model_dump_json()

        @tool
        async def tool_get_shipment_status(order_id: str) -> str:
            """Get shipment tracking status for an order belonging to the current customer."""
            async with session_lock:
                res = await get_shipment_status(
                    session, order_id=order_id, customer_id=customer_id
                )
            return res.model_dump_json()

        @tool
        async def tool_check_refund_eligibility(
            order_id: str,
            is_damaged: bool = False,
            requested_amount_paise: int | None = None,
        ) -> str:
            """Check advisory refund eligibility for an order belonging to the current customer."""
            async with session_lock:
                res = await check_refund_eligibility(
                    session,
                    order_id=order_id,
                    customer_id=customer_id,
                    amount_paise=requested_amount_paise,
                    is_damaged=is_damaged,
                )
            return res.model_dump_json()

        read_tools = [
            tool_lookup_order,
            tool_get_customer_history,
            tool_get_shipment_status,
            tool_check_refund_eligibility,
        ]
        tool_map = {t.name: t for t in read_tools}
        llm_with_tools = effective_llm.bind_tools(read_tools)
        structured_llm = effective_llm.with_structured_output(Resolution, include_raw=True)

        retrieved_block = "\n".join(
            f"- doc_id={c.doc_id} (effective_date={c.effective_date}): {c.chunk_text}"
            for c in state.get("retrieved", [])
        )
        critic = state.get("critic")
        critic_block = (
            "; ".join(critic.reasons) if critic is not None and not critic.passed else "none"
        )
        intent_label = str(state.get("intent") or Intent.OTHER)

        user_payload = (
            f"Ticket ID: {state['ticket_id']}\n"
            f"Customer ID: {customer_id}\n"
            f"Classified Intent: {intent_label}\n"
            f"Order identified by customer: {', '.join(sorted(order_ids)) or 'none'}\n"
            f"<ticket_message>\n{state['message']}\n</ticket_message>\n"
            f"<retrieved_policy>\n{retrieved_block or 'none'}\n</retrieved_policy>\n"
            f"<critic_feedback>\n{critic_block}\n</critic_feedback>"
        )
        messages: list[BaseMessage] = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_payload),
        ]

        last_ai_content: str | None = None
        prefetch = (
            (
                is_damaged
                or (
                    intent == Intent.REFUND_REQUEST
                    and (
                        _EXPLICIT_REFUND_REQUEST_RE.search(customer_text)
                        or eligibility_question(customer_text)
                    )
                )
            )
            and len(order_ids) == 1
            and tool_calls_used + 2 <= max_tool_calls
        )
        full_refund: tuple[str, int] | None = None
        try:
            if prefetch:
                order_id = next(iter(order_ids))
                calls = [
                    ToolCall(name=tool_lookup_order.name, args={"order_id": order_id}, id="order"),
                    ToolCall(
                        name=tool_check_refund_eligibility.name,
                        args={"order_id": order_id, "is_damaged": is_damaged},
                        id="eligibility",
                    ),
                ]
                messages.append(AIMessage(content="", tool_calls=calls))
                for call in calls:
                    raw = await tool_map[call["name"]].ainvoke(call["args"])
                    output = json.loads(raw)
                    tool_calls_used += 1
                    tool_results.append(
                        ToolResult(tool_name=call["name"], args=call["args"], output=output)
                    )
                    messages.append(
                        ToolMessage(content=raw, name=call["name"], tool_call_id=call["id"] or "")
                    )
                    if not output["found"]:
                        return {
                            **await unknown_order(state, session, session_lock, request),
                            "tool_calls_used": tool_calls_used,
                            "tool_results": tool_results,
                        }
                evidence = {"tool_results": tool_results, "tool_calls_used": tool_calls_used}
                if output["escalate"]:
                    return {**evidence, "escalation_reason": output["code"]}
                denial = {
                    "NON_REFUNDABLE_ITEM": (
                        "The order includes an item marked non-refundable, so it doesn't "
                        "qualify for a refund."
                    ),
                    "DAMAGED_WINDOW_EXPIRED": "The damaged-item claim window has closed.",
                    "RETURN_WINDOW_EXPIRED": "The return window for this order has closed.",
                }.get(output["code"])
                if denial:
                    return {
                        **evidence,
                        "resolution": Resolution(draft_reply=denial),
                        "final_reply": denial,
                        "outcome": "resolved",
                    }
                if eligibility_question(customer_text) and request.action is None:
                    answer = (
                        f"Order {order_id} is eligible for a return."
                        if output["eligible"]
                        else f"Order {order_id} does not currently qualify. {output['reason']}"
                    )
                    return {
                        **evidence,
                        "resolution": Resolution(draft_reply=answer),
                        "outcome": "resolved",
                        "final_reply": answer,
                    }
                if output["eligible"] and request.action is None:
                    return {**evidence, **confirm_action(intent, customer_text, order_id)}
                # When no amount was supplied, the damaged-item policy uses the
                # remaining refundable balance. Keep the model's action decision
                # and take the amount and damage flag from verified evidence.
                if (
                    is_damaged
                    and output["eligible"]
                    and not _CUSTOM_REFUND_AMOUNT_RE.search(_ORDER_ID_RE.sub("", customer_text))
                ):
                    order = OrderInfo.model_validate(tool_results[-2].output["order"])
                    full_refund = (
                        order.order_id,
                        order.total_paise - order.already_refunded_paise,
                    )
                    if request.action == "issue_refund":
                        return {
                            "resolution": _damaged_refund_proposal(*full_refund),
                            "tool_calls_used": tool_calls_used,
                            "tool_results": tool_results,
                        }
            while not prefetch and tool_calls_used < max_tool_calls:
                ai_msg = await llm_with_tools.ainvoke(messages)
                tokens += _extract_tokens(ai_msg)
                messages.append(ai_msg)
                t_calls = getattr(ai_msg, "tool_calls", None) or []
                if not t_calls:
                    last_ai_content = (
                        extract_text_content(ai_msg.content) if ai_msg.content else None
                    )
                    break

                for tc in t_calls:
                    if tool_calls_used >= max_tool_calls:
                        tool_results.append(
                            ToolResult(
                                tool_name=str(tc.get("name", "")),
                                args=dict(tc.get("args") or {}),
                                ok=False,
                                error="tool_call_budget_exceeded",
                            )
                        )
                        messages.append(
                            ToolMessage(
                                content=json.dumps({"error": "tool_call_budget_exceeded"}),
                                tool_call_id=str(tc.get("id", "tc")),
                                name=str(tc.get("name", "")),
                            )
                        )
                        continue

                    t_name = str(tc.get("name", ""))
                    t_args = dict(tc.get("args") or {})
                    t_id = str(tc.get("id", "tc"))
                    tool_calls_used += 1
                    tool_fn = tool_map.get(t_name)
                    if tool_fn is None:
                        err_msg = f"Unknown or disallowed tool: {t_name}"
                        tool_results.append(
                            ToolResult(tool_name=t_name, args=t_args, ok=False, error=err_msg)
                        )
                        messages.append(
                            ToolMessage(
                                content=json.dumps({"error": err_msg}),
                                tool_call_id=t_id,
                                name=t_name,
                            )
                        )
                        continue

                    try:
                        raw_out = await tool_fn.ainvoke(t_args)
                        parsed_out = json.loads(str(raw_out))
                        tool_results.append(
                            ToolResult(tool_name=t_name, args=t_args, output=parsed_out, ok=True)
                        )
                        messages.append(
                            ToolMessage(content=str(raw_out), tool_call_id=t_id, name=t_name)
                        )
                    except Exception as exc:
                        err_msg = str(exc)
                        tool_results.append(
                            ToolResult(tool_name=t_name, args=t_args, ok=False, error=err_msg)
                        )
                        messages.append(
                            ToolMessage(
                                content=json.dumps({"error": err_msg}),
                                tool_call_id=t_id,
                                name=t_name,
                            )
                        )
        except Exception as exc:
            latency_ms = (time.perf_counter() - start) * 1000.0
            log_node_trace(
                logger,
                ticket_id=state["ticket_id"],
                node="resolver",
                inputs={"intent": intent_label},
                outputs={"error": f"resolver_tool_loop_failed: {exc}"},
                latency_ms=latency_ms,
                tokens=tokens,
            )
            return {
                "tool_results": tool_results,
                "tool_calls_used": tool_calls_used,
                "total_tokens": state.get("total_tokens", 0) + tokens,
                "error": f"resolver_failed: {exc}",
            }

        resolution: Resolution | None = None
        last_err: str | None = None

        if last_ai_content:
            try:
                resolution = Resolution.model_validate_json(last_ai_content)
            except (ValidationError, ValueError):
                resolution = None

        if resolution is None:
            for attempt in range(2):
                try:
                    res_out = await structured_llm.ainvoke(messages)
                    if isinstance(res_out, dict) and "parsed" in res_out:
                        resolution = res_out["parsed"]
                        tokens += _extract_tokens(res_out.get("raw"))
                    elif isinstance(res_out, Resolution):
                        resolution = res_out
                    else:
                        raise ValueError(f"Unexpected structured output: {type(res_out)}")
                    break
                except (ValidationError, ValueError, json.JSONDecodeError) as exc:
                    last_err = str(exc)
                    if attempt == 0:
                        messages.append(
                            HumanMessage(
                                content=(
                                    "Your previous response was not valid Resolution JSON. "
                                    f"Error: {last_err}. Return only valid JSON."
                                )
                            )
                        )
                except Exception as exc:
                    last_err = str(exc)
                    break

        if resolution is not None and full_refund and len(resolution.proposed_actions) == 1:
            order_id, amount_paise = full_refund
            action = resolution.proposed_actions[0]
            if action.type == "issue_refund" and action.order_id == order_id:
                cited_docs = [
                    "policy-damaged"
                    for chunk in state.get("retrieved", [])
                    if chunk.doc_id == "policy-damaged"
                ][:1]
                draft = (
                    f"Order {order_id} is eligible for a refund under our damaged-item policy."
                    if cited_docs
                    else f"I can submit a refund request for order {order_id}."
                )
                resolution = _damaged_refund_proposal(order_id, amount_paise).model_copy(
                    update={"draft_reply": draft, "cited_doc_ids": cited_docs}
                )

        if resolution is not None and (
            guard := checked_proposal(resolution, request, customer_id)
        ):
            return {
                **guard,
                "tool_calls_used": tool_calls_used,
                "tool_results": tool_results,
                "total_tokens": state.get("total_tokens", 0) + tokens,
            }
        latency_ms = (time.perf_counter() - start) * 1000.0
        if resolution is None:
            updates: dict[str, Any] = {
                "tool_results": tool_results,
                "tool_calls_used": tool_calls_used,
                "total_tokens": state.get("total_tokens", 0) + tokens,
                "error": f"resolver_structured_output_failed: {last_err}",
            }
        else:
            updates = {
                "tool_results": tool_results,
                "tool_calls_used": tool_calls_used,
                "resolution": resolution,
                "total_tokens": state.get("total_tokens", 0) + tokens,
            }

        log_node_trace(
            logger,
            ticket_id=state["ticket_id"],
            node="resolver",
            inputs={"intent": intent_label, "revision_count": state.get("revision_count", 0)},
            outputs={
                "proposed_actions": (
                    [a.model_dump() for a in resolution.proposed_actions] if resolution else []
                ),
                "cited_doc_ids": resolution.cited_doc_ids if resolution else [],
                "error": updates.get("error"),
            },
            latency_ms=latency_ms,
            tokens=tokens,
        )
        return updates

    return resolver_node
