"""Claude over OpenRouter must not get the strict response schema it rejects as too large."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from pydantic import BaseModel

pytest.importorskip("browser_use")

from app import llm as llm_mod  # noqa: E402


class Answer(BaseModel):
    total: str


class FakeClient:
    def __init__(self, message):
        self.sent = {}
        self._message = message
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **kwargs):
        self.sent = kwargs
        return SimpleNamespace(choices=[SimpleNamespace(message=self._message)], usage=None)


def _ask(monkeypatch, model, message):
    from browser_use.llm.messages import UserMessage

    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL_OPENROUTER", model)
    client = FakeClient(message)
    chat = llm_mod.get_llm()
    monkeypatch.setattr(type(chat), "get_client", lambda self: client)
    result = asyncio.run(chat.ainvoke([UserMessage(content="What is the total?")], output_format=Answer))
    return client.sent, result.completion


def test_claude_answers_through_a_tool_without_a_strict_schema(monkeypatch):
    call = SimpleNamespace(function=SimpleNamespace(arguments='{"total": "$110"}'))
    sent, answer = _ask(monkeypatch, "anthropic/claude-sonnet-4.5", SimpleNamespace(tool_calls=[call], content=None))
    assert "response_format" not in sent
    assert sent["tool_choice"]["function"]["name"] == sent["tools"][0]["function"]["name"]
    assert answer.total == "$110"


def test_other_models_keep_the_response_schema(monkeypatch):
    sent, answer = _ask(monkeypatch, "openai/gpt-5.6-luna", SimpleNamespace(tool_calls=None, content='{"total": "$90"}'))
    assert "response_format" in sent and "tools" not in sent
    assert answer.total == "$90"


def test_an_empty_claude_answer_is_a_model_error(monkeypatch):
    from browser_use.llm.exceptions import ModelProviderError

    with pytest.raises(ModelProviderError):
        _ask(monkeypatch, "anthropic/claude-sonnet-4.5", SimpleNamespace(tool_calls=[], content=None))
