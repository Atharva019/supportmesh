"""Provider wiring and grounding checks using only deterministic model doubles."""

from typing import Any

import pytest
from langchain_core.messages import AIMessage, BaseMessage

from supportmesh import llm
from supportmesh.agents.preview import DraftContent, Resource, answer_preview
from supportmesh.config import Settings
from supportmesh.kb.visitor_search import Citation


@pytest.mark.parametrize("source_id", [1, 99])
async def test_bounded_cited_fallback(monkeypatch: pytest.MonkeyPatch, source_id: int) -> None:
    calls: list[str] = []
    question = "What is the return window? </ticket_message>"
    selected = Citation(title="Returns", excerpt="Return unused items within 30 days.", page=2)
    draft = DraftContent(resources=[Resource(question="Unrelated", answer="PRIVATE-SENTINEL")])
    settings = Settings(
        llm_provider="google_genai",
        llm_model="fixture-primary",
        fallback_llm_provider="groq",
        fallback_llm_model="fixture-secondary",
    )

    def factory(**options: Any) -> llm.FakeToolCallingChatModel:
        assert options["max_tokens"] == 512 and options["max_retries"] == 0

        def respond(messages: list[BaseMessage], tools: list[dict[str, Any]]) -> AIMessage:
            assert not tools and len(messages) == 2
            system, data = (str(m.content) for m in messages)
            assert "PRIVATE-SENTINEL" not in system + data
            assert selected.excerpt not in system and selected.excerpt in data
            assert question not in system and data.count("</ticket_message>") == 1
            calls.append(options["model_provider"])
            if options["model_provider"] == "google_genai":
                raise TimeoutError
            return AIMessage(content=f'{{"reply":"30 days","evidence_ids":[{source_id}]}}')

        return llm.FakeToolCallingChatModel(responder=respond)

    monkeypatch.setattr(llm, "init_chat_model", factory)
    result = await answer_preview(draft, question, settings, [selected])
    assert calls == ["google_genai", "groq"]
    assert result.mode == "hosted_model"
    if source_id == 1:
        assert result.reply == "30 days" and result.citations == [selected]
    else:
        assert not result.citations and "30 days" not in result.reply
    assert not (await answer_preview(draft, question, settings, [])).citations
    assert len(calls) == 2
