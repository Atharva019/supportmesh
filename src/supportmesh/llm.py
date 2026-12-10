"""
Provider-agnostic LLM factory with tool-calling and structured-output support.

Supports:
- ``fake``: deterministic offline chat model with ``bind_tools`` and ``with_structured_output``.
- ``ollama``: local Ollama via ``init_chat_model``.
- ``google_genai``, ``openai``, ``anthropic``: hosted models via ``init_chat_model``.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from typing import Any

from langchain.chat_models import init_chat_model
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableLambda
from langchain_core.tools import BaseTool
from pydantic import BaseModel, Field, PrivateAttr

from supportmesh.config import Settings, get_settings
from supportmesh.observability import get_logger

logger = get_logger(__name__)

SUPPORTED_HOSTED_PROVIDERS = frozenset({"google_genai", "openai", "anthropic"})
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


class FallbackChatModel(BaseChatModel):
    """Chat model wrapper that falls back to a secondary ``BaseChatModel`` on errors."""

    primary: BaseChatModel
    fallback: BaseChatModel
    cooldown_seconds: float = 30.0
    _cooldown_until: float = PrivateAttr(default=0.0)

    @property
    def _llm_type(self) -> str:
        return f"fallback({self.primary._llm_type}->{self.fallback._llm_type})"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        if time.monotonic() < self._cooldown_until:
            return self.fallback._generate(messages, stop=stop, run_manager=run_manager, **kwargs)
        try:
            return self.primary._generate(messages, stop=stop, run_manager=run_manager, **kwargs)
        except Exception as exc:
            self._cooldown_until = time.monotonic() + self.cooldown_seconds
            logger.warning(
                "Primary LLM failed; falling back to secondary model",
                extra={"error_type": type(exc).__name__},
            )
            return self.fallback._generate(messages, stop=stop, run_manager=run_manager, **kwargs)

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        if time.monotonic() < self._cooldown_until:
            return await self.fallback._agenerate(
                messages, stop=stop, run_manager=run_manager, **kwargs
            )
        try:
            return await self.primary._agenerate(
                messages, stop=stop, run_manager=run_manager, **kwargs
            )
        except Exception as exc:
            self._cooldown_until = time.monotonic() + self.cooldown_seconds
            logger.warning(
                "Primary LLM failed asynchronously; falling back to secondary model",
                extra={"error_type": type(exc).__name__},
            )
            return await self.fallback._agenerate(
                messages, stop=stop, run_manager=run_manager, **kwargs
            )

    def bind_tools(
        self,
        tools: Sequence[dict[str, Any] | type[BaseModel] | Callable[..., Any] | BaseTool],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> Runnable[Any, AIMessage]:
        p_bound = self.primary.bind_tools(tools, tool_choice=tool_choice, **kwargs)
        f_bound = self.fallback.bind_tools(tools, tool_choice=tool_choice, **kwargs)
        return p_bound.with_fallbacks([f_bound])

    def with_structured_output(
        self,
        schema: dict[str, Any] | type[BaseModel],
        *,
        include_raw: bool = False,
        **kwargs: Any,
    ) -> Runnable[Any, Any]:
        p_struct = self.primary.with_structured_output(schema, include_raw=include_raw, **kwargs)
        f_struct = self.fallback.with_structured_output(schema, include_raw=include_raw, **kwargs)
        return p_struct.with_fallbacks([f_struct])


def _normalize_provider(provider: str) -> str:
    lowered = provider.strip().lower()
    return _PROVIDER_ALIASES.get(lowered, lowered)


def _build_single_chat_model(
    *,
    settings: Settings,
    provider: str,
    model: str,
    temperature: float,
    timeout: float,
    max_retries: int,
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
        api_key = settings.llm_api_key.get_secret_value()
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
        model=chosen_model,
        temperature=temperature,
        timeout=timeout,
        max_retries=0 if has_fallback else max_retries,
        fake_responder=fake_responder,
    )

    if has_fallback:
        fallback = _build_single_chat_model(
            settings=settings,
            provider=fb_provider,
            model=fb_model,
            temperature=temperature,
            timeout=timeout,
            max_retries=max_retries,
            fake_responder=fake_responder,
        )
        return FallbackChatModel(primary=primary, fallback=fallback)

    return primary
