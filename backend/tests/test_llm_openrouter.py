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


def test_newest_claude_models_are_not_forced_to_call_the_tool(monkeypatch):
    call = SimpleNamespace(function=SimpleNamespace(arguments='{"total": "$110"}'))
    sent, answer = _ask(monkeypatch, "anthropic/claude-sonnet-5.5", SimpleNamespace(tool_calls=[call], content=None))
    assert sent["tool_choice"] == "auto"
    assert answer.total == "$110"


@pytest.mark.parametrize("model,forces", [("claude-haiku-5-5", True), ("claude-sonnet-5-5", False), ("claude-opus-5-5", False)])
def test_anthropic_models_get_no_temperature(monkeypatch, model, forces):
    """Current Claude models answer 400 to a temperature, and some to a forced tool call."""
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL_ANTHROPIC", model)
    chat = llm_mod.get_llm()
    assert "temperature" not in chat._get_client_params_for_invoke()
    assert chat._requires_auto_tool_choice() is not forces


def test_default_models_are_not_retired():
    """claude-sonnet-4-0 was the default until six months after it was switched off."""
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[1]
    text = (root / "app" / "config.py").read_text() + (root / ".env.example").read_text()
    assert "claude-sonnet-4" not in text and "claude-3" not in text


@pytest.mark.parametrize("model", ["anthropic/claude-haiku-5.5", "openai/gpt-5.6-luna"])
def test_openrouter_is_told_which_app_is_calling(monkeypatch, model):
    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL_OPENROUTER", model)
    sent = llm_mod.get_llm().get_client().default_headers
    assert sent["HTTP-Referer"] == "https://www.leaka.live"
    assert sent["X-OpenRouter-Title"] == "Leaka"
