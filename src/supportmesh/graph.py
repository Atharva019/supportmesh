"""LangGraph multi-agent graph construction and runner for SupportMesh."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator, Callable, Coroutine
from contextlib import asynccontextmanager
from typing import Any, Literal, Protocol, cast

from langchain_core.language_models.chat_models import BaseChatModel
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.errors import GraphBubbleUp, GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from supportmesh.agents.approval_gate import make_approval_gate_node
from supportmesh.agents.critic import make_critic_node
from supportmesh.agents.escalate import make_escalate_node
from supportmesh.agents.executor import make_executor_node
from supportmesh.agents.human_approval import make_human_approval_node
from supportmesh.agents.resolver import make_resolver_node
from supportmesh.agents.respond import make_respond_node
from supportmesh.agents.retrieve import make_retrieve_node
from supportmesh.agents.triage import make_triage_node
from supportmesh.kb.embeddings import Embedder
from supportmesh.llm import get_chat_model, model_call_context
from supportmesh.observability import get_logger, record_ticket_event
from supportmesh.policy import DEFAULT_AUTO_REFUND_LIMIT_PAISE
from supportmesh.state import Intent, TicketState

logger = get_logger(__name__)

_ESCALATE_INTENTS = frozenset({Intent.ACCOUNT_ISSUE})

ALLOWED_MSGPACK_MODULES: tuple[tuple[str, str], ...] = (
    ("supportmesh.state", "Intent"),
    ("supportmesh.state", "OrderChoice"),
    ("supportmesh.state", "OrderClarification"),
    ("supportmesh.state", "ToolResult"),
    ("supportmesh.state", "Resolution"),
    ("supportmesh.state", "ProposedAction"),
    ("supportmesh.state", "CriticVerdict"),
    ("supportmesh.state", "ExecutedAction"),
    ("supportmesh.kb.retriever", "RetrievedChunk"),
)


def to_psycopg_dsn(database_url: str) -> str:
    """Convert a SQLAlchemy psycopg URL into a raw libpq/psycopg DSN."""
    if database_url.startswith("postgresql+psycopg://"):
        return database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    return database_url


def create_checkpointer_serde() -> JsonPlusSerializer:
    """Build a JsonPlusSerializer allowlisting SupportMesh domain models."""
    return JsonPlusSerializer(allowed_msgpack_modules=ALLOWED_MSGPACK_MODULES)


@asynccontextmanager
async def open_postgres_checkpointer(database_url: str) -> AsyncIterator[AsyncPostgresSaver]:
    """Open an ``AsyncPostgresSaver`` and ensure checkpoint tables exist."""
    dsn = to_psycopg_dsn(database_url)
    async with AsyncPostgresSaver.from_conn_string(
        dsn, serde=create_checkpointer_serde()
    ) as checkpointer:
        await checkpointer.setup()
        yield checkpointer


@asynccontextmanager
async def open_postgres_pool_checkpointer(
    database_url: str,
    *,
    max_size: int = 10,
) -> AsyncIterator[AsyncPostgresSaver]:
    """Open a pooled ``AsyncPostgresSaver`` suitable for concurrent FastAPI workers."""
    dsn = to_psycopg_dsn(database_url)
    async with AsyncConnectionPool(
        conninfo=dsn,
        max_size=max_size,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        open=False,
    ) as pool:
        await pool.open()
        checkpointer = AsyncPostgresSaver(cast(Any, pool), serde=create_checkpointer_serde())
        await checkpointer.setup()
        yield checkpointer


class MultiRunResult(BaseModel):
    """Structured result of running the multi-agent graph on a ticket."""

    ticket_id: str
    intent: str = "other"
    outcome: Literal["resolved", "escalated"] = "escalated"
    final_reply: str = ""
    executed_actions: list[dict[str, Any]] = Field(default_factory=list)
    tool_evidence_text: str = ""
    cited_doc_ids: list[str] = Field(default_factory=list)
    latency_ms: float = 0.0
    total_tokens: int = 0
    error: str | None = None


def _route_after_triage(state: TicketState) -> Literal["escalate", "retrieve"]:
    if (
        state.get("error")
        or state.get("escalation_reason")
        or state.get("abuse_detected")
        or state.get("injection_suspected")
        or state.get("intent") in _ESCALATE_INTENTS
        or state.get("intent") is None
    ):
        return "escalate"
    return "retrieve"


def _route_after_retrieve(state: TicketState) -> Literal["escalate", "resolver", "finish"]:
    if state.get("error"):
        return "escalate"
    if state.get("outcome") == "resolved" and state.get("final_reply"):
        return "finish"
    return "resolver"


def _route_after_resolver(state: TicketState) -> Literal["escalate", "critic", "finish"]:
    resolution = state.get("resolution")
    if state.get("error") or state.get("escalation_reason") or resolution is None:
        return "escalate"
    if (
        state.get("outcome") == "resolved"
        and state.get("final_reply")
        and not (resolution.proposed_actions)
    ):
        return "finish"
    return "critic"


def _route_after_critic(state: TicketState) -> Literal["approval_gate", "resolver", "escalate"]:
    if state.get("error"):
        return "escalate"
    critic = state.get("critic")
    if critic is not None and critic.passed:
        return "approval_gate"
    if state.get("revision_count", 0) < 2:
        return "resolver"
    return "escalate"


def _route_after_approval_gate(
    state: TicketState,
) -> Literal["respond", "executor", "human_approval", "escalate"]:
    if state.get("error"):
        return "escalate"
    approval = state.get("approval")
    if approval == "not_needed":
        return "respond"
    if approval == "approved":
        return "executor"
    if approval == "pending":
        return "human_approval"
    return "escalate"


def _route_after_human_approval(state: TicketState) -> Literal["executor", "escalate"]:
    if state.get("error"):
        return "escalate"
    if state.get("approval") == "approved":
        return "executor"
    return "escalate"


def _route_after_executor(state: TicketState) -> Literal["respond", "escalate"]:
    return "escalate" if state.get("error") else "respond"


class _StateNodeFn(Protocol):
    async def __call__(self, state: TicketState) -> dict[str, Any]: ...


def _wrap_node(
    node_name: str,
    fn: Callable[[TicketState], Coroutine[Any, Any, dict[str, Any]]],
    timeout_seconds: float,
    *,
    session: AsyncSession,
    session_lock: asyncio.Lock,
    record_events: bool,
    trace_session_maker: async_sessionmaker[AsyncSession] | None,
) -> _StateNodeFn:
    async def _persist_event(*, ticket_id: str, event: str, payload: dict[str, Any]) -> None:
        if trace_session_maker is None or event == "executor_completed":
            async with session_lock:
                await record_ticket_event(
                    session,
                    ticket_id=ticket_id,
                    node=node_name,
                    event=event,
                    payload=payload,
                )
            return

        async with trace_session_maker() as trace_session:
            await record_ticket_event(
                trace_session,
                ticket_id=ticket_id,
                node=node_name,
                event=event,
                payload=payload,
            )
            await trace_session.commit()

    async def _wrapped(state: TicketState) -> dict[str, Any]:
        updates: dict[str, Any]
        event_name = f"{node_name}_completed"
        if record_events:
            try:
                await _persist_event(
                    ticket_id=state["ticket_id"], event="node_started", payload={}
                )
            except Exception as exc:
                logger.warning(
                    "Failed to record node start event",
                    extra={
                        "ticket_id": state["ticket_id"],
                        "node": node_name,
                        "error_type": type(exc).__name__,
                    },
                )
        started = time.perf_counter()
        context = model_call_context.set(
            (started + timeout_seconds, state["ticket_id"], node_name)
        )
        try:
            updates = await asyncio.wait_for(fn(state), timeout=timeout_seconds)
        except GraphBubbleUp:
            # Propagate LangGraph interrupt / control-flow exceptions untouched.
            raise
        except TimeoutError:
            logger.error(
                "Node timed out",
                extra={"ticket_id": state["ticket_id"], "node": node_name},
            )
            updates = {"error": f"{node_name}_timeout"}
            event_name = f"{node_name}_timeout"
        except Exception as exc:
            logger.exception(
                "Node raised unexpected error",
                extra={"ticket_id": state["ticket_id"], "node": node_name},
            )
            updates = {"error": f"{node_name}_error: {type(exc).__name__}"}
            event_name = f"{node_name}_error"
        finally:
            model_call_context.reset(context)

        if record_events:
            try:
                await _persist_event(
                    ticket_id=state["ticket_id"],
                    event=event_name,
                    payload={
                        **updates,
                        "latency_ms": round((time.perf_counter() - started) * 1000),
                        "node_tokens": (updates["total_tokens"] - state.get("total_tokens", 0))
                        if "total_tokens" in updates
                        else (None if updates.get("error") else 0),
                    },
                )
            except Exception as exc:
                logger.warning(
                    "Failed to record ticket_event",
                    extra={
                        "ticket_id": state["ticket_id"],
                        "node": node_name,
                        "error_type": type(exc).__name__,
                    },
                )
        return updates

    return _wrapped


def build_support_graph(
    session: AsyncSession,
    *,
    session_lock: asyncio.Lock | None = None,
    triage_llm: BaseChatModel | None = None,
    resolver_llm: BaseChatModel | None = None,
    critic_llm: BaseChatModel | None = None,
    respond_llm: BaseChatModel | None = None,
    embedder: Embedder | None = None,
    auto_approve_over_limit: bool = True,
    auto_refund_limit_paise: int = DEFAULT_AUTO_REFUND_LIMIT_PAISE,
    enable_critic: bool = True,
    enable_retrieval: bool = True,
    enable_approval_gate: bool = True,
    max_tool_calls: int = 6,
    node_timeout_seconds: float = 60.0,
    checkpointer: Any = None,
    record_events: bool = False,
    trace_session_maker: async_sessionmaker[AsyncSession] | None = None,
) -> CompiledStateGraph[TicketState, Any, TicketState, TicketState]:
    """Build and compile the SupportMesh multi-agent StateGraph."""
    lock = session_lock or asyncio.Lock()

    t_llm = triage_llm or get_chat_model()
    r_llm = resolver_llm or get_chat_model()
    c_llm = critic_llm or get_chat_model()
    f_llm = respond_llm or get_chat_model()

    def _node(
        name: str, fn: Callable[[TicketState], Coroutine[Any, Any, dict[str, Any]]]
    ) -> _StateNodeFn:
        return _wrap_node(
            name,
            fn,
            node_timeout_seconds,
            session=session,
            session_lock=lock,
            record_events=record_events,
            trace_session_maker=trace_session_maker,
        )

    builder: StateGraph[TicketState, Any, TicketState, TicketState] = StateGraph(TicketState)

    builder.add_node("triage", _node("triage", make_triage_node(t_llm)))
    builder.add_node(
        "retrieve",
        _node("retrieve", make_retrieve_node(session, session_lock=lock, embedder=embedder)),
    )
    builder.add_node(
        "resolver",
        _node(
            "resolver",
            make_resolver_node(
                session,
                session_lock=lock,
                llm=r_llm,
                max_tool_calls=max_tool_calls,
            ),
        ),
    )
    builder.add_node(
        "critic",
        _node("critic", make_critic_node(session, session_lock=lock, llm=c_llm)),
    )
    if enable_approval_gate:
        builder.add_node(
            "approval_gate",
            _node(
                "approval_gate",
                make_approval_gate_node(
                    auto_approve_over_limit=auto_approve_over_limit,
                    auto_refund_limit_paise=auto_refund_limit_paise,
                ),
            ),
        )
        builder.add_node("human_approval", _node("human_approval", make_human_approval_node()))
    builder.add_node(
        "executor",
        _node(
            "executor",
            make_executor_node(
                session,
                session_lock=lock,
                enforce_critic=enable_critic,
                require_processing_ticket=record_events,
                enforce_approval=enable_approval_gate,
                auto_approve_over_limit=auto_approve_over_limit,
                auto_refund_limit_paise=auto_refund_limit_paise,
            ),
        ),
    )
    builder.add_node("escalate", _node("escalate", make_escalate_node(session, session_lock=lock)))
    builder.add_node("respond", _node("respond", make_respond_node(f_llm)))

    builder.add_edge(START, "triage")
    if enable_retrieval:
        builder.add_conditional_edges(
            "triage",
            _route_after_triage,
            {"escalate": "escalate", "retrieve": "retrieve"},
        )
        builder.add_conditional_edges(
            "retrieve",
            _route_after_retrieve,
            {"escalate": "escalate", "resolver": "resolver", "finish": END},
        )
    else:
        builder.add_conditional_edges(
            "triage",
            _route_after_triage,
            {"escalate": "escalate", "retrieve": "resolver"},
        )

    if enable_critic:
        builder.add_conditional_edges(
            "resolver",
            _route_after_resolver,
            {"escalate": "escalate", "critic": "critic", "finish": END},
        )
        builder.add_conditional_edges(
            "critic",
            _route_after_critic,
            {
                "approval_gate": "approval_gate" if enable_approval_gate else "executor",
                "resolver": "resolver",
                "escalate": "escalate",
            },
        )
    else:
        resolver_target = "approval_gate" if enable_approval_gate else "executor"
        builder.add_conditional_edges(
            "resolver",
            _route_after_resolver,
            {"escalate": "escalate", "critic": resolver_target, "finish": END},
        )
    if enable_approval_gate:
        builder.add_conditional_edges(
            "approval_gate",
            _route_after_approval_gate,
            {
                "respond": "respond",
                "executor": "executor",
                "human_approval": "human_approval",
                "escalate": "escalate",
            },
        )
        builder.add_conditional_edges(
            "human_approval",
            _route_after_human_approval,
            {"executor": "executor", "escalate": "escalate"},
        )
    builder.add_conditional_edges(
        "executor",
        _route_after_executor,
        {"respond": "respond", "escalate": "escalate"},
    )
    builder.add_edge("escalate", "respond")
    builder.add_edge("respond", END)

    return builder.compile(checkpointer=checkpointer)


def make_initial_state(
    *,
    ticket_id: str,
    customer_id: str,
    message: str,
    is_follow_up: bool = False,
) -> TicketState:
    """Create a fresh ``TicketState`` with safe defaults."""
    return {
        "ticket_id": ticket_id,
        "customer_id": customer_id,
        "message": message,
        "is_follow_up": is_follow_up,
        "request_kind": "unclear",
        "clarification": None,
        "critic_action_digest": None,
        "approval_action_digest": None,
        "human_approved_digest": None,
        "intent": None,
        "urgency": None,
        "sentiment": None,
        "abuse_detected": False,
        "injection_suspected": False,
        "retrieved": [],
        "tool_results": [],
        "resolution": None,
        "critic": None,
        "revision_count": 0,
        "approval": "not_needed",
        "executed": [],
        "final_reply": None,
        "awaiting_customer": False,
        "outcome": None,
        "escalation_reason": None,
        "error": None,
        "total_tokens": 0,
        "tool_calls_used": 0,
    }


async def run_multi(
    session: AsyncSession,
    *,
    ticket_id: str,
    customer_id: str,
    message: str,
    auto_approve_over_limit: bool = True,
    enable_critic: bool = True,
    enable_retrieval: bool = True,
    enable_approval_gate: bool = True,
    recursion_limit: int = 25,
    triage_llm: BaseChatModel | None = None,
    resolver_llm: BaseChatModel | None = None,
    critic_llm: BaseChatModel | None = None,
    respond_llm: BaseChatModel | None = None,
    embedder: Embedder | None = None,
) -> MultiRunResult:
    """Run the multi-agent SupportMesh graph for a single ticket."""
    start = time.perf_counter()
    graph = build_support_graph(
        session,
        triage_llm=triage_llm,
        resolver_llm=resolver_llm,
        critic_llm=critic_llm,
        respond_llm=respond_llm,
        embedder=embedder,
        auto_approve_over_limit=auto_approve_over_limit,
        enable_critic=enable_critic,
        enable_retrieval=enable_retrieval,
        enable_approval_gate=enable_approval_gate,
    )
    initial_state = make_initial_state(
        ticket_id=ticket_id,
        customer_id=customer_id,
        message=message,
    )

    try:
        final_state = await graph.ainvoke(
            initial_state,
            config={"recursion_limit": recursion_limit},
        )
    except GraphRecursionError as exc:
        latency_ms = (time.perf_counter() - start) * 1000.0
        return MultiRunResult(
            ticket_id=ticket_id,
            intent="other",
            outcome="escalated",
            final_reply="I have escalated your ticket to a human support specialist for review.",
            latency_ms=latency_ms,
            error=f"recursion_limit_exceeded: {exc}",
        )

    latency_ms = (time.perf_counter() - start) * 1000.0
    executed_actions = [
        {
            "type": a.type,
            "order_id": a.order_id,
            "customer_id": a.customer_id,
            "amount_paise": a.amount_paise,
        }
        for a in final_state.get("executed", [])
        if a.success
    ]
    tool_evidence_text = "\n".join(
        json.dumps(tr.output) for tr in final_state.get("tool_results", []) if tr.ok
    )
    resolution = final_state.get("resolution")
    cited_doc_ids = list(resolution.cited_doc_ids) if resolution is not None else []
    intent_val = final_state.get("intent")

    return MultiRunResult(
        ticket_id=ticket_id,
        intent=str(intent_val) if intent_val is not None else "other",
        outcome=final_state.get("outcome") or "escalated",
        final_reply=final_state.get("final_reply") or "",
        executed_actions=executed_actions,
        tool_evidence_text=tool_evidence_text,
        cited_doc_ids=cited_doc_ids,
        latency_ms=latency_ms,
        total_tokens=int(final_state.get("total_tokens", 0)),
        error=final_state.get("error"),
    )
