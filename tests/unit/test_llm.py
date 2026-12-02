"""Unit tests for the provider-agnostic LLM factory."""

from __future__ import annotations

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_ollama import ChatOllama
from pydantic import BaseModel

from supportmesh.llm import FakeToolCallingChatModel, FallbackChatModel, get_chat_model


class _SampleOutput(BaseModel):
    intent: str
    score: int


def test_get_chat_model_fake_default() -> None:
    model = get_chat_model(provider="fake", model="fake")
    assert isinstance(model, FakeToolCallingChatModel)
    reply = model.invoke([HumanMessage(content="hi")])
    assert isinstance(reply, AIMessage)


def test_fake_model_bind_tools_and_structured_output() -> None:
    def _responder(_msgs: list, _tools: list) -> AIMessage:
        return AIMessage(content='{"intent": "refund_request", "score": 5}')

    model = get_chat_model(provider="fake", model="fake", fake_responder=_responder)
    bound = model.bind_tools([{"name": "lookup_order"}])
    assert isinstance(bound, FakeToolCallingChatModel)
    assert bound.bound_tools == [{"name": "lookup_order"}]

    structured = model.with_structured_output(_SampleOutput)
    out = structured.invoke([HumanMessage(content="test")])
    assert isinstance(out, _SampleOutput)
    assert out.intent == "refund_request"
    assert out.score == 5


@pytest.mark.asyncio
async def test_fake_model_async_structured_output() -> None:
    def _responder(_msgs: list, _tools: list) -> AIMessage:
        return AIMessage(content='{"intent": "order_status", "score": 7}')

    model = get_chat_model(provider="fake", model="fake", fake_responder=_responder)
    structured = model.with_structured_output(_SampleOutput)
    result = await structured.ainvoke([HumanMessage(content="async test")])

    assert isinstance(result, _SampleOutput)
    assert result.intent == "order_status"
    assert result.score == 7


def test_unsupported_provider_raises() -> None:
    with pytest.raises(ValueError, match="Unsupported LLM provider"):
        get_chat_model(provider="unknown_provider", model="some-model")


@pytest.mark.asyncio
async def test_fallback_chat_model_recovers_on_primary_error() -> None:
    def _failing(_msgs: list, _tools: list) -> AIMessage:
        raise RuntimeError("primary quota exceeded")

    def _ok(_msgs: list, _tools: list) -> AIMessage:
        return AIMessage(content='{"intent": "order_status", "score": 9}')

    primary = FakeToolCallingChatModel(responder=_failing, model_name="primary")
    fallback = FakeToolCallingChatModel(responder=_ok, model_name="fallback")
    model = FallbackChatModel(primary=primary, fallback=fallback)

    sync_res = model.invoke([HumanMessage(content="hi")])
    assert isinstance(sync_res, AIMessage)
    assert "order_status" in str(sync_res.content)

    async_res = await model.ainvoke([HumanMessage(content="hi")])
    assert isinstance(async_res, AIMessage)
    assert "order_status" in str(async_res.content)

    bound = model.bind_tools([{"name": "lookup_order"}])
    bound_res = await bound.ainvoke([HumanMessage(content="hi")])
    assert isinstance(bound_res, AIMessage)

    structured = model.with_structured_output(_SampleOutput)
    struct_res = await structured.ainvoke([HumanMessage(content="hi")])
    assert isinstance(struct_res, _SampleOutput)
    assert struct_res.intent == "order_status"
    assert struct_res.score == 9


def test_ollama_applies_http_timeout_and_generation_cap() -> None:
    model = get_chat_model(provider="ollama", model="qwen3.5:9b", timeout=17.0)
    assert isinstance(model, ChatOllama)
    assert model.client_kwargs == {"timeout": 17.0}
    assert model.num_predict == 512
    assert model.reasoning is False
