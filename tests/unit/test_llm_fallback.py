"""Check the configurable chat fallback providers without network access."""

import json

import httpx
import pytest

from app.config import Settings
from app.errors import ExternalServiceError, RateLimitedError
from app.llm_client import GROQ_FALLBACK, ChatClient, ChatResult, Message

_MESSAGES: list[Message] = [{"role": "user", "content": "What is the hotel limit?"}]


def _settings(fallback_provider: str) -> Settings:
    return Settings(
        _env_file=None,
        database_url="postgresql+asyncpg://localhost/test",
        groq_api_key="test-key",
        jwt_secret="test-jwt-secret-of-at-least-32-chars",
        groq_base_url="https://groq.test/openai/v1",
        ollama_base_url="http://ollama.test",
        llm_model="openai/gpt-oss-20b",
        groq_fallback_model="qwen/qwen3.8-27b",
        fallback_provider=fallback_provider,
        llm_max_tokens=400,
        http_max_retries=1,
    )


async def test_groq_fallback_uses_secondary_model() -> None:
    """Retry on Groq with the secondary model, cap its tokens, and label the provider."""

    settings = _settings("groq")
    bodies: list[dict[str, object]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "groq.test"
        assert request.headers["authorization"] == "Bearer test-key"
        body = json.loads(request.content)
        bodies.append(body)
        if body["model"] == settings.llm_model:
            return httpx.Response(429, headers={"Retry-After": "30"})
        content = "<think>Check the travel policy.</think>PKR 15,000 per night. [C1]"
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 50, "completion_tokens": 9},
            },
        )

    chat = ChatClient(settings, transport=httpx.MockTransport(respond))
    try:
        result = await chat.complete(_MESSAGES, 1000, 0.1)
    finally:
        await chat.aclose()
    assert [body["model"] for body in bodies] == [settings.llm_model, settings.groq_fallback_model]
    assert bodies[1]["max_tokens"] == settings.llm_max_tokens
    assert result == ChatResult(
        "PKR 15,000 per night. [C1]", GROQ_FALLBACK, settings.groq_fallback_model, 50, 9
    )


async def test_groq_fallback_streams_after_primary_failure() -> None:
    """Fall back on Groq for streamed answers as well."""

    settings = _settings("groq")
    models: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        models.append(body["model"])
        if body["model"] == settings.llm_model:
            return httpx.Response(503)
        events = [
            {"choices": [{"delta": {"content": "PKR 15,000. "}}]},
            {"choices": [{"delta": {"content": "[C1]"}, "finish_reason": "stop"}]},
            {"choices": [], "usage": {"prompt_tokens": 50, "completion_tokens": 4}},
        ]
        stream = "".join(f"data: {json.dumps(event)}\n\n" for event in events) + "data: [DONE]\n\n"
        return httpx.Response(200, text=stream, headers={"Content-Type": "text/event-stream"})

    chat = ChatClient(settings, transport=httpx.MockTransport(respond))
    try:
        stream = chat.stream(_MESSAGES, 400, 0.1)
        assert "".join([delta async for delta in stream]) == "PKR 15,000. [C1]"
    finally:
        await chat.aclose()
    assert models == [settings.llm_model, settings.groq_fallback_model]
    assert stream.result is not None and stream.result.provider == GROQ_FALLBACK


async def test_groq_fallback_reports_rate_limit_when_both_models_are_limited() -> None:
    """Return the Groq delay once no fallback model remains."""

    chat = ChatClient(
        _settings("groq"),
        transport=httpx.MockTransport(lambda _: httpx.Response(429, headers={"Retry-After": "7"})),
    )
    try:
        with pytest.raises(RateLimitedError) as raised:
            await chat.complete(_MESSAGES, 100, 0.1)
    finally:
        await chat.aclose()
    assert raised.value.retry_after_seconds == 7


async def test_no_fallback_raises_after_groq_fails() -> None:
    """Stop after Groq when the fallback is disabled and never contact Ollama."""

    hosts: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        hosts.append(request.url.host)
        return httpx.Response(500)

    chat = ChatClient(_settings("none"), transport=httpx.MockTransport(respond))
    try:
        with pytest.raises(ExternalServiceError, match="Language model unavailable"):
            await chat.complete(_MESSAGES, 100, 0.1)
        with pytest.raises(ExternalServiceError, match="Language model unavailable"):
            _ = [delta async for delta in chat.stream(_MESSAGES, 100, 0.1)]
    finally:
        await chat.aclose()
    assert hosts == ["groq.test", "groq.test"]


async def test_ollama_fallback_is_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the local behaviour: Groq first, then the configured Ollama model."""

    monkeypatch.delenv("FALLBACK_PROVIDER", raising=False)
    settings = Settings(
        _env_file=None,
        database_url="postgresql+asyncpg://localhost/test",
        groq_api_key="test-key",
        jwt_secret="test-jwt-secret-of-at-least-32-chars",
        groq_base_url="https://groq.test/openai/v1",
        ollama_base_url="http://ollama.test",
    )
    assert settings.fallback_provider == "ollama"
    hosts: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        hosts.append(request.url.host)
        if request.url.host == "groq.test":
            return httpx.Response(429)
        assert json.loads(request.content)["model"] == settings.fallback_llm_model
        return httpx.Response(200, json={"choices": [{"message": {"content": "Answer [C1]"}}]})

    chat = ChatClient(settings, transport=httpx.MockTransport(respond))
    try:
        result = await chat.complete(_MESSAGES, 100, 0.1)
    finally:
        await chat.aclose()
    assert hosts == ["groq.test", "ollama.test"]
    assert result.provider == "ollama"
