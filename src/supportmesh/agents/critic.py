"""Critic node: hybrid deterministic policy checks followed by LLM groundedness checks."""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Callable, Coroutine
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from supportmesh.agents.action_checks import _run_deterministic_checks, action_digest
from supportmesh.llm import FakeToolCallingChatModel
from supportmesh.observability import get_logger, log_node_trace
from supportmesh.prompts import load_prompt
from supportmesh.state import CriticLLMOutput, CriticVerdict, Resolution, TicketState

logger = get_logger(__name__)

_ORDER_ID_RE = re.compile(r"\bO-\d+\b")
_RUPEE_RE = re.compile(r"₹\s*([\d,]+)")


def default_critic_fake_responder(
    messages: list[BaseMessage],
    _bound_tools: list[dict[str, Any]],
) -> AIMessage:
    """Deterministic LLM-check responder for offline/CI runs when LLM_PROVIDER=fake."""
    human_msgs = [m for m in messages if isinstance(m, HumanMessage)]
    raw_text = str(human_msgs[-1].content) if human_msgs else ""
    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError:
        payload = {}

    draft_reply = str(payload.get("draft_reply", ""))
    evidence_text = json.dumps(payload.get("tool_results", payload.get("evidence_text", "")))
    retrieved_ids = set(payload.get("retrieved_doc_ids", []))
    cited_ids = list(payload.get("cited_doc_ids", []))
    proposed = list(payload.get("proposed_actions", []))

    reasons: list[str] = []

    # Check 8: Grounded facts (no order IDs or ₹ amounts absent from tool evidence)
    grounded = True
    for oid in _ORDER_ID_RE.findall(draft_reply):
        if oid not in evidence_text:
            grounded = False
            reasons.append(f"Unverified order ID in draft_reply: {oid}")
    for amt in _RUPEE_RE.findall(draft_reply):
        clean = amt.replace(",", "")
        paise = str(int(clean) * 100) if clean.isdigit() else ""
        if clean not in evidence_text and (not paise or paise not in evidence_text):
            grounded = False
            reasons.append(f"Unverified amount ₹{amt} in draft_reply")

    # Check 9: Citations exist in retrieved docs
    citations_ok = all(doc_id in retrieved_ids for doc_id in cited_ids)
    if not citations_ok:
        reasons.append("Cited doc_id is not present in retrieved policy chunks.")

    # Check 10: Polite and scoped
    polite_ok = True
    lower_reply = draft_reply.lower()
    if not proposed and any(
        phrase in lower_reply for phrase in ("refund has been issued", "cancelled your order")
    ):
        polite_ok = False
        reasons.append("Draft reply promises an action when proposed_actions is empty.")

    verdict = CriticLLMOutput(
        passed=grounded and citations_ok and polite_ok,
        reasons=reasons,
        grounded_facts=grounded,
        policy_citations=citations_ok,
        polite_and_scoped=polite_ok,
    )
    return AIMessage(
        content=verdict.model_dump_json(),
        usage_metadata={"input_tokens": 80, "output_tokens": 30, "total_tokens": 110},
    )


def _critic_input(
    state: TicketState, resolution: Resolution, policy_checks: dict[str, bool]
) -> str:
    """Keep verified facts and cited policies, omitting unrelated history and duplicates."""
    relevant_orders = set(_ORDER_ID_RE.findall(resolution.draft_reply))
    relevant_orders.update(a.order_id for a in resolution.proposed_actions if a.order_id)
    evidence: list[dict[str, Any]] = []
    for result in state.get("tool_results", []):
        if not result.ok:
            continue
        output = result.output.copy()
        if relevant_orders and "orders" in output:
            for field in ("orders", "refunds"):
                output[field] = [
                    row for row in output.get(field, []) if row.get("order_id") in relevant_orders
                ]
            output.pop("tickets", None)
        order = output.get("order")
        if (
            isinstance(order, dict)
            and resolution.proposed_actions
            and all(
                a.type in {"issue_credit", "cancel_order"} for a in resolution.proposed_actions
            )
        ):
            # These actions use shipment status and dates.
            output["order"] = {
                key: order[key]
                for key in ("order_id", "customer_id", "status", "estimated_delivery_at")
                if key in order
            }
        entry = {"tool": result.tool_name, "result": output}
        if result.args.get("order_id") and output.get("found") and order is None:
            entry["order_id"] = result.args["order_id"]
        if entry not in evidence:
            evidence.append(entry)
    retrieved = state.get("retrieved", [])
    payload = {
        "draft_reply": resolution.draft_reply,
        "policy_checks": policy_checks if resolution.proposed_actions else {},
        "proposed_actions": [
            a.model_dump(exclude_defaults=True) for a in resolution.proposed_actions
        ],
        "cited_doc_ids": resolution.cited_doc_ids,
        "retrieved_doc_ids": list(dict.fromkeys(c.doc_id for c in retrieved)),
        "retrieved_docs": [
            {"doc_id": c.doc_id, "text": c.chunk_text}
            for c in retrieved
            if c.doc_id in resolution.cited_doc_ids
        ],
        "tool_results": evidence,
    }
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


def _extract_tokens(raw_msg: Any) -> int:
    if raw_msg is None:
        return 0
    meta = getattr(raw_msg, "usage_metadata", None) or {}
    return int(meta.get("total_tokens", 0))


def make_critic_node(
    session: AsyncSession,
    *,
    session_lock: asyncio.Lock,
    llm: BaseChatModel,
) -> Callable[[TicketState], Coroutine[Any, Any, dict[str, Any]]]:
    """Create the hybrid deterministic + LLM critic LangGraph node."""
    effective_llm: BaseChatModel = llm
    if isinstance(llm, FakeToolCallingChatModel) and llm.responder is None:
        effective_llm = FakeToolCallingChatModel(
            responder=default_critic_fake_responder,
            model_name=llm.model_name,
        )

    system_prompt = load_prompt("critic_v4.txt")
    structured_llm = effective_llm.with_structured_output(CriticLLMOutput, include_raw=True)

    async def critic_node(state: TicketState) -> dict[str, Any]:
        start = time.perf_counter()
        resolution = state.get("resolution")
        if resolution is None:
            verdict = CriticVerdict(
                passed=False,
                reasons=["Resolver produced no resolution."],
                checks={"has_resolution": False},
            )
            return {
                "critic": verdict,
                "revision_count": state.get("revision_count", 0) + 1,
                "error": "missing_resolution",
            }

        async with session_lock:
            det_verdict = await _run_deterministic_checks(
                session,
                ticket_id=state["ticket_id"],
                customer_id=state["customer_id"],
                intent=state.get("intent"),
                actions=resolution.proposed_actions,
            )

        tokens = 0
        final_verdict = det_verdict

        # LLM checks run ONLY if deterministic checks pass
        if det_verdict.passed:
            llm_input = _critic_input(state, resolution, det_verdict.checks)
            messages: list[BaseMessage] = [
                SystemMessage(content=system_prompt),
                HumanMessage(content=llm_input),
            ]
            llm_out: CriticLLMOutput | None = None
            failure_code = "critic_invalid_output"
            for attempt in range(2):
                try:
                    res = await structured_llm.ainvoke(messages)
                    if isinstance(res, dict) and "parsed" in res:
                        tokens += _extract_tokens(res.get("raw"))
                        llm_out = CriticLLMOutput.model_validate(res["parsed"])
                    elif isinstance(res, CriticLLMOutput):
                        llm_out = res
                    else:
                        raise ValueError(f"Unexpected critic output type: {type(res)}")
                    break
                except (ValidationError, ValueError):
                    if attempt == 0:
                        messages.append(
                            HumanMessage(
                                content="Return every required verdict field as specified."
                            )
                        )
                except Exception:
                    failure_code = "critic_provider_error"
                    break

            if llm_out is None:
                final_verdict = CriticVerdict(
                    passed=False, reasons=[failure_code], checks=det_verdict.checks
                )
                return {
                    "critic": final_verdict,
                    "error": failure_code,
                    "total_tokens": state.get("total_tokens", 0) + tokens,
                }

            final_verdict = CriticVerdict(
                passed=det_verdict.passed and llm_out.passed,
                reasons=[*det_verdict.reasons, *llm_out.reasons],
                checks=det_verdict.checks,
                language_checks=llm_out.language_checks,
            )

        new_revision = (
            state.get("revision_count", 0)
            if final_verdict.passed
            else state.get("revision_count", 0) + 1
        )

        latency_ms = (time.perf_counter() - start) * 1000.0
        log_node_trace(
            logger,
            ticket_id=state["ticket_id"],
            node="critic",
            inputs={"proposed_actions": [a.model_dump() for a in resolution.proposed_actions]},
            outputs={
                "passed": final_verdict.passed,
                "reasons": final_verdict.reasons,
                "checks": final_verdict.checks,
                "language_checks": final_verdict.language_checks,
                "revision_count": new_revision,
            },
            latency_ms=latency_ms,
            tokens=tokens,
        )
        return {
            "critic": final_verdict,
            "critic_action_digest": action_digest(state) if final_verdict.passed else None,
            "revision_count": new_revision,
            "total_tokens": state.get("total_tokens", 0) + tokens,
        }

    return critic_node
