"""Provide fake model clients and assertions shared by the API tests."""

import copy
import hashlib
import json
import random
from collections.abc import AsyncGenerator
from dataclasses import dataclass

import httpx

from app.config import get_settings
from app.errors import ExternalServiceError
from app.llm_client import (
    ChatResult,
    ChatStream,
    EmbeddingKind,
    Message,
    ToolCall,
    ToolChatResult,
    ToolChoice,
    parse_tool_call,
)
from app.web_search import WebSearchOutcome


class FakeEmbeddingClient:
    """Return a reproducible vector for each input without contacting Ollama."""

    async def embed(self, texts: list[str], kind: EmbeddingKind) -> list[list[float]]:
        """Build deterministic vectors of the configured dimension."""

        vectors = []
        for text in texts:
            random_generator = random.Random(hashlib.sha256(text.encode()).digest())
            vectors.append(
                [random_generator.random() for _ in range(get_settings().embed_dimensions)]
            )
        return vectors

    async def check_health(self) -> str:
        """Report a healthy fake embedding service."""

        return "ok"


@dataclass(frozen=True)
class ToolRequest:
    """One recorded call to the fake model: the conversation, offered tools, and tool_choice."""

    messages: list[Message]
    tools: list[dict[str, object]]
    tool_choice: ToolChoice

    @property
    def offered_tools(self) -> list[str]:
        """Return the names of the tools sent with the request."""

        return [str(tool["function"]["name"]) for tool in self.tools]  # type: ignore[index]


def search_call(query: str, call_id: str = "call_1") -> ToolCall:
    """Build a web_search call exactly as the client parses one from a provider response."""

    raw = {
        "id": call_id,
        "type": "function",
        "function": {"name": "web_search", "arguments": json.dumps({"query": query})},
    }
    return parse_tool_call(raw, 1)


class FakeChatClient:
    """Return scripted replies with deterministic usage, recording every request it receives.

    Each entry in `replies` is used for one model call, in order: a string is a final answer
    and a list of tool calls is a decision to search. Once they are used up, `text` is returned.
    """

    def __init__(self) -> None:
        """Set a default grounded completion."""

        self.text = "Employees receive 21 working days of annual leave. [C1]"
        self.replies: list[str | list[ToolCall]] = []
        self.requests: list[ToolRequest] = []
        self.classifications = 0
        self.fail = False

    async def complete(
        self, messages: list[Message], max_tokens: int, temperature: float
    ) -> ChatResult:
        """Return the configured answer or a simulated provider failure."""

        if self.fail:
            raise ExternalServiceError("Language model unavailable")
        return ChatResult(self.text, "fake", "test-model", 100, 20)

    async def complete_with_tools(
        self,
        messages: list[Message],
        tools: list[dict[str, object]],
        tool_choice: ToolChoice,
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> ToolChatResult:
        """Record the request and return the next scripted reply."""

        if self.fail:
            raise ExternalServiceError("Language model unavailable")
        self.requests.append(ToolRequest(copy.deepcopy(messages), tools, tool_choice))
        reply = self.replies.pop(0) if self.replies else self.text
        if isinstance(reply, str):
            return ToolChatResult(reply, [], "fake", "test-model", 100, 20)
        return ToolChatResult("", reply, "fake", "test-model", 100, 20)

    def stream(self, messages: list[Message], max_tokens: int, temperature: float) -> ChatStream:
        """Return the configured answer in two deltas."""

        async def produce(stream: ChatStream) -> AsyncGenerator[str, None]:
            result = await self.complete(messages, max_tokens, temperature)
            yield result.text[:10]
            yield result.text[10:]
            stream.result = result

        return ChatStream(produce)

    async def classify_injection(self, text: str) -> float:
        """Report a benign model verdict and count classifier calls."""

        self.classifications += 1
        return 0.0


class OfflineWebSearch:
    """Stand in for Tavily when web search is unavailable: the tool is never offered."""

    available = False

    async def search(self, query: str, **_: object) -> WebSearchOutcome:
        """Fail loudly, because the graph must not search when the tool is unavailable."""

        raise AssertionError("Web search ran although it was not offered")


def assert_error(response: httpx.Response, status_code: int, code: str) -> dict[str, str]:
    assert response.status_code == status_code, response.text
    error = response.json()["error"]
    assert error["code"] == code
    assert isinstance(error["message"], str) and error["message"]
    assert response.headers["X-Request-ID"] == error["request_id"]
    assert error["request_id"]
    return error
