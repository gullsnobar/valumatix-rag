"""Check OpenAI-compatible tool calling and tool argument validation without network access."""

import json

import httpx
import pytest

from app.config import Settings
from app.llm_client import (
    GROQ_FALLBACK,
    WEB_SEARCH_TOOL,
    ChatClient,
    Message,
    ToolCall,
    parse_tool_call,
)

_MESSAGES: list[Message] = [{"role": "user", "content": "When did GDPR take effect?"}]


def _settings(**values: object) -> Settings:
    defaults: dict[str, object] = {
        "database_url": "postgresql+asyncpg://localhost/test",
        "groq_api_key": "test-key",
        "jwt_secret": "test-jwt-secret-of-at-least-32-chars",
        "groq_base_url": "https://groq.test/openai/v1",
        "fallback_provider": "none",
        "http_max_retries": 1,
    }
    return Settings(_env_file=None, **{**defaults, **values})


def _tool_call_response(arguments: str, call_id: str = "call_abc") -> httpx.Response:
    call = {
        "id": call_id,
        "type": "function",
        "function": {"name": "web_search", "arguments": arguments},
    }
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [call]}}],
            "usage": {"prompt_tokens": 80, "completion_tokens": 12},
        },
    )


async def test_tools_are_sent_and_calls_parsed() -> None:
    """Send the tools parameter with tool_choice and return the validated call."""

    bodies: list[dict[str, object]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return _tool_call_response(json.dumps({"query": "  GDPR effective date  "}))

    chat = ChatClient(_settings(), transport=httpx.MockTransport(respond))
    try:
        result = await chat.complete_with_tools(_MESSAGES, [WEB_SEARCH_TOOL], "auto")
    finally:
        await chat.aclose()
    (body,) = bodies
    assert body["tools"] == [WEB_SEARCH_TOOL] and body["tool_choice"] == "auto"
    assert result.text == ""
    assert result.tool_calls == [
        ToolCall("call_abc", "web_search", {"query": "GDPR effective date"})
    ]
    assert (result.provider, result.prompt_tokens, result.completion_tokens) == ("groq", 80, 12)
    assert result.tool_calls[0].wire() == {
        "id": "call_abc",
        "type": "function",
        "function": {"name": "web_search", "arguments": '{"query": "GDPR effective date"}'},
    }


async def test_without_tools_the_request_is_a_plain_completion() -> None:
    """Omit tools and tool_choice when no tool is offered."""

    bodies: list[dict[str, object]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "NOT_FOUND"}}]})

    chat = ChatClient(_settings(), transport=httpx.MockTransport(respond))
    try:
        result = await chat.complete_with_tools(_MESSAGES, [], "none")
    finally:
        await chat.aclose()
    assert "tools" not in bodies[0] and "tool_choice" not in bodies[0]
    assert result.text == "NOT_FOUND" and result.tool_calls == []


async def test_fallback_provider_receives_the_same_tools() -> None:
    """Keep the existing fallback: the secondary Groq model gets the tools as well."""

    settings = _settings(fallback_provider="groq", groq_fallback_model="qwen/qwen3.8-27b")
    bodies: list[dict[str, object]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        if len(bodies) == 1:
            return httpx.Response(500)
        return _tool_call_response('{"query": "GDPR"}')

    chat = ChatClient(settings, transport=httpx.MockTransport(respond))
    try:
        result = await chat.complete_with_tools(_MESSAGES, [WEB_SEARCH_TOOL], "auto")
    finally:
        await chat.aclose()
    assert [body["model"] for body in bodies] == [settings.llm_model, settings.groq_fallback_model]
    assert all(body["tools"] == [WEB_SEARCH_TOOL] for body in bodies)
    assert result.provider == GROQ_FALLBACK and result.tool_calls[0].arguments == {"query": "GDPR"}


@pytest.mark.parametrize(
    ("function", "message"),
    [
        ({"name": "web_search", "arguments": "{not json"}, "Invalid arguments"),
        ({"name": "web_search", "arguments": "{}"}, "Invalid arguments"),
        ({"name": "web_search", "arguments": '{"query": "   "}'}, "Invalid arguments"),
        ({"name": "web_search", "arguments": json.dumps({"query": "x" * 201})}, "200 characters"),
        ({"name": "web_search", "arguments": '{"query": 42}'}, "Invalid arguments"),
        ({"name": "web_search", "arguments": '["GDPR"]'}, "Invalid arguments"),
        ({"name": "run_python", "arguments": '{"code": "1"}'}, "Unknown tool"),
        ({}, "Unknown tool"),
    ],
)
def test_invalid_tool_calls_become_errors_for_the_model(
    function: dict[str, object], message: str
) -> None:
    """Never raise on bad arguments: return an error the graph sends back as the tool result."""

    call = parse_tool_call({"id": "call_1", "type": "function", "function": function}, 1)
    assert call.error is not None and message in call.error
    assert call.arguments == {}
    assert json.loads(call.wire()["function"]["arguments"]) == {}  # type: ignore[index]


def test_valid_arguments_accept_a_dict_and_ignore_extra_keys() -> None:
    """Accept providers that send parsed arguments, keeping only the query."""

    call = parse_tool_call(
        {"function": {"name": "web_search", "arguments": {"query": "GDPR", "max_results": 9}}}, 3
    )
    assert call == ToolCall("call_3", "web_search", {"query": "GDPR"})


async def test_an_empty_completion_falls_through_to_an_error() -> None:
    """Treat a reply with neither text nor tool calls as a provider failure."""

    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json={"choices": [{"message": {"content": ""}}]})
    )
    chat = ChatClient(_settings(), transport=transport)
    try:
        with pytest.raises(Exception, match="Language model unavailable"):
            await chat.complete_with_tools(_MESSAGES, [WEB_SEARCH_TOOL], "auto")
    finally:
        await chat.aclose()
