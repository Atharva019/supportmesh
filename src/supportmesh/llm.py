"""
Provider-agnostic LLM factory with tool-calling and structured-output support.

Supports:
- ``fake``: deterministic offline chat model with ``bind_tools`` and ``with_structured_output``.
- ``ollama``: local Ollama via ``init_chat_model``.
- ``google_genai``, ``groq``, ``openai``, ``anthropic``: hosted models via ``init_chat_model``.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Sequence
from contextvars import ContextVar
from typing import Any

import httpx
from groq import APIConnectionError
from langchain.chat_models import init_chat_model
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableLambda
from langchain_core.tools import BaseTool
from pydantic import BaseModel, Field

from supportmesh.config import Settings, get_settings
from supportmesh.observability import get_logger

logger = get_logger(__name__)

SUPPORTED_HOSTED_PROVIDERS = frozenset({"google_genai", "groq", "openai", "anthropic"})
_PROVIDER_ALIASES: dict[str, str] = {"google": "google_genai"}


def extract_text_content(content: Any) -> str:
    """Extract plain text from string or structured content-block ``AIMessage.content``."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") == "text" and "text" in item:
                parts.append(str(item["text"]))
        return "\n".join(parts) if parts else str(content)
    return str(content) if content is not None else ""


class FakeToolCallingChatModel(BaseChatModel):
    """Deterministic fake chat model that supports ``bind_tools`` and ``with_structured_output``.

    Pass a ``responder(messages, bound_tools) -> AIMessage`` function to script
    multi-turn tool-calling conversations in unit tests and offline evals.
    """

    responder: Callable[[list[BaseMessage], list[dict[str, Any]]], AIMessage] | None = None
    bound_tools: list[dict[str, Any]] = Field(default_factory=list)
    model_name: str = "fake"

    @property
    def _llm_type(self) -> str:
        return "fake-tool-calling"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        if self.responder is not None:
            ai_msg = self.responder(messages, self.bound_tools)
        else:
            ai_msg = AIMessage(
                content="I have reviewed your request.",
                usage_metadata={"input_tokens": 20, "output_tokens": 10, "total_tokens": 30},
            )
        return ChatResult(generations=[ChatGeneration(message=ai_msg)])

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        """Generate synchronously in-process; the fake responder performs no IO."""
        return self._generate(messages, stop=stop, run_manager=run_manager, **kwargs)

    def bind_tools(
        self,
        tools: Sequence[dict[str, Any] | type[BaseModel] | Callable[..., Any] | BaseTool],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> Runnable[Any, AIMessage]:
        tool_defs: list[dict[str, Any]] = []
        for t in tools:
            if isinstance(t, dict):
                tool_defs.append(t)
            elif isinstance(t, BaseTool):
                tool_defs.append({"name": t.name})
            else:
                tool_defs.append({"name": getattr(t, "__name__", str(t))})
        return FakeToolCallingChatModel(
            responder=self.responder,
            bound_tools=tool_defs,
            model_name=self.model_name,
        )

    def with_structured_output(
        self,
        schema: dict[str, Any] | type[BaseModel],
        *,
        include_raw: bool = False,
        **kwargs: Any,
    ) -> Runnable[Any, Any]:
        """Return a runnable that parses the responder's JSON or tool output into ``schema``."""

        def _invoke(input_val: Any) -> Any:
            messages = input_val if isinstance(input_val, list) else [input_val]
            result = self.invoke(messages)
            if isinstance(schema, type) and issubclass(schema, BaseModel):
                content = result.content if isinstance(result.content, str) else "{}"
                parsed = schema.model_validate_json(content)
                return {"raw": result, "parsed": parsed} if include_raw else parsed
            return result

        async def _ainvoke(input_val: Any) -> Any:
            messages = input_val if isinstance(input_val, list) else [input_val]
            result = await self.ainvoke(messages)
            if isinstance(schema, type) and issubclass(schema, BaseModel):
                content = result.content if isinstance(result.content, str) else "{}"
                parsed = schema.model_validate_json(content)
                return {"raw": result, "parsed": parsed} if include_raw else parsed
            return result

        return RunnableLambda(_invoke, afunc=_ainvoke)


model_call_context: ContextVar[tuple[float, str, str] | None] = ContextVar(
    "model_call_context", default=None
)


def _retryable_provider_error(error: Exception) -> bool:
    if isinstance(
        error, (TimeoutError, ConnectionError, APIConnectionError, httpx.TransportError)
    ):
        return True
    status = getattr(error, "status_code", None) or getattr(error, "code", None)
    if callable(status):
        status = status()
    return status in (408, 429, 500, 502, 503, 504) or getattr(status, "name", None) in (
        "DEADLINE_EXCEEDED",
        "RESOURCE_EXHAUSTED",
        "UNAVAILABLE",
    )


class FallbackChatModel(BaseChatModel):
    """Make at most one secondary attempt for a transient provider failure."""

    primary: BaseChatModel
    fallback: BaseChatModel
    attempt_timeout: float = 30.0

    @property
    def _llm_type(self) -> str:
        return f"fallback({self.primary._llm_type}->{self.fallback._llm_type})"

    def _primary_timeout(self) -> float:
        context = model_call_context.get()
        if context is None:
            return self.attempt_timeout
        return max(0.0, min(self.attempt_timeout, (context[0] - time.perf_counter()) / 2))

    def _record_fallback(self, error: Exception) -> None:
        context = model_call_context.get()
        logger.warning(
            "model_fallback",
            extra={
                "error_type": type(error).__name__,
                "primary_model_type": self.primary._llm_type,
                "fallback_model_type": self.fallback._llm_type,
                "ticket_id": context[1] if context else None,
                "node": context[2] if context else None,
            },
        )

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        try:
            return self.primary._generate(messages, stop=stop, run_manager=run_manager, **kwargs)
        except Exception as error:
            if not _retryable_provider_error(error):
                raise
            self._record_fallback(error)
        return self.fallback._generate(messages, stop=stop, run_manager=run_manager, **kwargs)

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        try:
            async with asyncio.timeout(self._primary_timeout()):
                return await self.primary._agenerate(
                    messages, stop=stop, run_manager=run_manager, **kwargs
                )
        except Exception as error:
            if not _retryable_provider_error(error):
                raise
            self._record_fallback(error)
        return await self.fallback._agenerate(
            messages, stop=stop, run_manager=run_manager, **kwargs
        )

    def _wrap(self, primary: Runnable[Any, Any], fallback: Runnable[Any, Any]) -> Runnable:
        def invoke(value: Any) -> Any:
            try:
                return primary.invoke(value)
            except Exception as error:
                if not _retryable_provider_error(error):
                    raise
                self._record_fallback(error)
            return fallback.invoke(value)

        async def ainvoke(value: Any) -> Any:
            try:
                async with asyncio.timeout(self._primary_timeout()):
                    return await primary.ainvoke(value)
            except Exception as error:
                if not _retryable_provider_error(error):
                    raise
                self._record_fallback(error)
            return await fallback.ainvoke(value)

        return RunnableLambda(invoke, afunc=ainvoke)

    def bind_tools(
        self,
        tools: Sequence[dict[str, Any] | type[BaseModel] | Callable[..., Any] | BaseTool],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> Runnable[Any, AIMessage]:
        return self._wrap(
            self.primary.bind_tools(tools, tool_choice=tool_choice, **kwargs),
            self.fallback.bind_tools(tools, tool_choice=tool_choice, **kwargs),
        )

    def with_structured_output(
        self,
        schema: dict[str, Any] | type[BaseModel],
        *,
        include_raw: bool = False,
        **kwargs: Any,
    ) -> Runnable[Any, Any]:
        return self._wrap(
            self.primary.with_structured_output(schema, include_raw=include_raw, **kwargs),
            self.fallback.with_structured_output(schema, include_raw=include_raw, **kwargs),
        )


def _normalize_provider(provider: str) -> str:
    lowered = provider.strip().lower()
    return _PROVIDER_ALIASES.get(lowered, lowered)


def _build_single_chat_model(
    *,
    settings: Settings,
    provider: str,
    api_key: str,
    model: str,
    temperature: float,
    timeout: float,
    max_retries: int,
    max_tokens: int | None,
    fake_responder: Callable[[list[BaseMessage], list[dict[str, Any]]], AIMessage] | None,
) -> BaseChatModel:
    chosen_provider = _normalize_provider(provider)
    if chosen_provider == "fake" or model == "fake":
        return FakeToolCallingChatModel(responder=fake_responder, model_name=model)

    if chosen_provider == "ollama":
        return init_chat_model(
            model=model,
            model_provider="ollama",
            base_url=settings.ollama_base_url,
            temperature=temperature,
            client_kwargs={"timeout": timeout},
            num_predict=512,
            reasoning=False,
        )

    if chosen_provider in SUPPORTED_HOSTED_PROVIDERS:
        kwargs: dict[str, Any] = {
            "model": model,
            "model_provider": chosen_provider,
            "temperature": temperature,
            "timeout": timeout,
            "max_retries": max_retries,
        }
        if max_tokens is not None:
            kwargs["max_tokens"] = max_tokens
        if api_key:
            kwargs["api_key"] = api_key
        return init_chat_model(**kwargs)

    raise ValueError(f"Unsupported LLM provider: {chosen_provider!r}")


def get_chat_model(
    *,
    settings: Settings | None = None,
    provider: str | None = None,
    model: str | None = None,
    fallback_provider: str | None = None,
    fallback_model: str | None = None,
    temperature: float = 0.0,
    timeout: float = 30.0,
    max_retries: int = 2,
    max_tokens: int | None = None,
    fake_responder: Callable[[list[BaseMessage], list[dict[str, Any]]], AIMessage] | None = None,
) -> BaseChatModel:
    """Construct a provider-agnostic ``BaseChatModel`` with optional fallback."""
    settings = settings or get_settings()
    chosen_provider = _normalize_provider(provider or settings.llm_provider)
    chosen_model = model or settings.llm_model

    fb_provider = (
        fallback_provider if fallback_provider is not None else settings.fallback_llm_provider
    ).strip()
    fb_model = (
        fallback_model if fallback_model is not None else settings.fallback_llm_model
    ).strip()
    has_fallback = bool(fb_provider and fb_model and chosen_provider != "fake")

    primary = _build_single_chat_model(
        settings=settings,
        provider=chosen_provider,
        api_key=settings.llm_api_key.get_secret_value(),
        model=chosen_model,
        temperature=temperature,
        timeout=timeout,
        max_retries=0 if has_fallback else max_retries,
        max_tokens=max_tokens,
        fake_responder=fake_responder,
    )

    if has_fallback:
        fallback = _build_single_chat_model(
            settings=settings,
            provider=fb_provider,
            api_key=settings.fallback_llm_api_key.get_secret_value(),
            model=fb_model,
            temperature=temperature,
            timeout=timeout,
            max_retries=max_retries,
            max_tokens=max_tokens,
            fake_responder=fake_responder,
        )
        return FallbackChatModel(primary=primary, fallback=fallback, attempt_timeout=timeout)

    return primary
