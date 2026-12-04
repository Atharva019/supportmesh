"""Shared state and structured output models for the SupportMesh multi-agent graph."""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import Any, Literal, NotRequired, Self, TypedDict

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from supportmesh.kb.retriever import RetrievedChunk


class Intent(StrEnum):
    """Supported customer ticket intents."""

    REFUND_REQUEST = "refund_request"
    DAMAGED_ITEM = "damaged_item"
    CANCEL_ORDER = "cancel_order"
    SHIPPING_DELAY = "shipping_delay"
    ORDER_STATUS = "order_status"
    POLICY_QUESTION = "policy_question"
    ACCOUNT_ISSUE = "account_issue"
    OTHER = "other"


class TriageOutput(BaseModel):
    """Structured output produced by the triage node."""

    intent: Intent
    request_kind: Literal["question", "action", "clarification", "unclear"] = "unclear"
    urgency: Literal["low", "medium", "high"]
    sentiment: Literal["negative", "neutral", "positive"]
    abuse_detected: bool = False
    injection_suspected: bool = False
    rationale: str = ""


class ProposedAction(BaseModel):
    """A single write action proposed by the resolver (never executed by the LLM)."""

    type: Literal["issue_refund", "issue_credit", "cancel_order"]
    order_id: str | None = None
    customer_id: str | None = None
    amount_paise: int = 0
    reason: str = ""
    is_damaged: bool = False


class Resolution(BaseModel):
    """Structured resolution proposed by the resolver node."""

    proposed_actions: list[ProposedAction] = Field(default_factory=list)
    draft_reply: str
    cited_doc_ids: list[str] = Field(default_factory=list)
    needs_customer_reply: bool = False

    @model_validator(mode="after")
    def validate_clarification(self) -> Self:
        if self.needs_customer_reply and (self.proposed_actions or not self.draft_reply.strip()):
            raise ValueError("A clarification requires a question and an empty action list")
        return self


class CriticVerdict(BaseModel):
    """Verification verdict from the hybrid deterministic + LLM critic node."""

    passed: bool
    reasons: list[str] = Field(default_factory=list)
    checks: dict[str, bool] = Field(default_factory=dict)
    language_checks: dict[str, bool] = Field(default_factory=dict)


class CriticLLMOutput(BaseModel):
    """Structured output from the LLM portion of the critic."""

    model_config = ConfigDict(extra="forbid")

    passed: StrictBool
    grounded_facts: StrictBool
    policy_citations: StrictBool
    polite_and_scoped: StrictBool
    reasons: list[str] = Field(default_factory=list)

    @property
    def language_checks(self) -> dict[str, bool]:
        return {
            "grounded_facts": self.grounded_facts,
            "policy_citations": self.policy_citations,
            "polite_and_scoped": self.polite_and_scoped,
        }

    @model_validator(mode="after")
    def validate_verdict(self) -> Self:
        if self.passed != all(self.language_checks.values()):
            raise ValueError("The verdict must agree with the language checks")
        return self


class RespondOutput(BaseModel):
    """Structured output from the respond node."""

    final_reply: str


class ToolResult(BaseModel):
    """Recorded evidence from a read-tool invocation."""

    tool_name: str
    args: dict[str, Any] = Field(default_factory=dict)
    output: dict[str, Any] = Field(default_factory=dict)
    ok: bool = True
    error: str | None = None


class ExecutedAction(BaseModel):
    """Record of a deterministic write action executed by the executor node."""

    type: str
    order_id: str | None = None
    customer_id: str | None = None
    amount_paise: int = 0
    reference_id: str | None = None
    idempotency_key: str
    idempotent_replay: bool = False
    success: bool = True
    message: str = ""


class OrderChoice(BaseModel):
    order_id: str
    placed_on: date
    items: list[str]


class OrderClarification(BaseModel):
    """Server-authored question context saved with the current ticket question."""

    stage: Literal["issue", "order_id", "order_choice", "consent"]
    intent: Intent
    request: str
    attempts: int = Field(default=0, ge=0, le=2)
    choices: list[OrderChoice] = Field(default_factory=list, max_length=3)
    order_id: str | None = None


class TicketState(TypedDict):
    """LangGraph state shared across all SupportMesh nodes."""

    ticket_id: str
    customer_id: str
    message: str  # untrusted data
    is_follow_up: bool
    clarification: OrderClarification | None
    request_kind: Literal["question", "action", "clarification", "unclear"]
    intent: Intent | None
    urgency: Literal["low", "medium", "high"] | None
    sentiment: Literal["negative", "neutral", "positive"] | None
    abuse_detected: bool
    injection_suspected: bool
    retrieved: list[RetrievedChunk]
    tool_results: list[ToolResult]
    resolution: Resolution | None
    critic: CriticVerdict | None
    revision_count: int
    approval: Literal["not_needed", "pending", "approved", "rejected"]
    critic_action_digest: NotRequired[str | None]
    approval_action_digest: NotRequired[str | None]
    human_approved_digest: NotRequired[str | None]
    executed: list[ExecutedAction]
    final_reply: str | None
    awaiting_customer: bool
    outcome: Literal["resolved", "escalated"] | None
    escalation_reason: str | None
    error: str | None
    total_tokens: int
    tool_calls_used: int
