"""Unit tests for the provider-agnostic LLM factory."""

from __future__ import annotations

import asyncio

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
        raise TimeoutError("primary timed out")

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


@pytest.mark.asyncio
async def test_fallback_reserves_time_for_bound_and_structured_calls() -> None:
    class SlowPrimary(FakeToolCallingChatModel):
        async def _agenerate(self, *args, **kwargs):
            await asyncio.sleep(2)
            raise AssertionError("The primary should be interrupted")

    primary = SlowPrimary(responder=lambda _messages, _tools: AIMessage(content=""))
    secondary = FakeToolCallingChatModel(
        responder=lambda _messages, _tools: AIMessage(content='{"intent":"tracking","score":9}')
    )
    model = FallbackChatModel(primary=primary, fallback=secondary, attempt_timeout=0.05)
    messages = [HumanMessage(content="hi")]
    async with asyncio.timeout(1):
        assert isinstance(await model.bind_tools([]).ainvoke(messages), AIMessage)
        result = await model.with_structured_output(_SampleOutput).ainvoke(messages)
    assert result == _SampleOutput(intent="tracking", score=9)


@pytest.mark.asyncio
async def test_invalid_structured_output_does_not_trigger_provider_fallback() -> None:
    primary = FakeToolCallingChatModel(
        responder=lambda _messages, _tools: AIMessage(content="invalid JSON")
    )
    secondary = FakeToolCallingChatModel(
        responder=lambda _messages, _tools: pytest.fail("Validation errors must not fail over")
    )
    model = FallbackChatModel(primary=primary, fallback=secondary)
    with pytest.raises(ValueError):
        await model.with_structured_output(_SampleOutput).ainvoke([HumanMessage(content="hi")])


def test_matrix_does_not_reuse_primary_credentials_for_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from evals.live_conversations import model_environment

    monkeypatch.setenv("GOOGLE_API_KEY", "gemini-fixture")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(ValueError, match="GROQ_API_KEY"):
        model_environment("gemini-groq")
    monkeypatch.setenv("GROQ_API_KEY", "groq-fixture")
    env = model_environment("gemini-groq")
    assert env["LLM_MODEL"] == "gemini-4-hydrogen"
    assert env["LLM_API_KEY"] == "gemini-fixture"
    assert env["FALLBACK_LLM_MODEL"] == "openai/gpt-oss-120b"
    assert env["FALLBACK_LLM_API_KEY"] == "groq-fixture"
    assert model_environment("gemini-lite")["LLM_MODEL"] == "gemini-3.5-flash-lite"
    assert model_environment("ollama")["FALLBACK_LLM_API_KEY"] == ""
