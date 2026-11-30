"""Provide fake model clients and assertions shared by the API tests."""

import hashlib
import random
from collections.abc import AsyncGenerator

import httpx

from app.config import get_settings
from app.errors import ExternalServiceError
from app.llm_client import ChatResult, ChatStream, EmbeddingKind, Message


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


class FakeChatClient:
    """Return a configurable completion with deterministic timing and usage fields."""

    def __init__(self) -> None:
        """Set a default grounded completion."""

        self.text = "Employees receive 21 working days of annual leave. [C1]"
        self.classifications = 0
        self.fail = False

    async def complete(
        self, messages: list[Message], max_tokens: int, temperature: float
    ) -> ChatResult:
        """Return the configured answer or a simulated provider failure."""

        if self.fail:
            raise ExternalServiceError("Language model unavailable")
        return ChatResult(self.text, "fake", "test-model", 100, 20)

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


def assert_error(response: httpx.Response, status_code: int, code: str) -> dict[str, str]:
    assert response.status_code == status_code, response.text
    error = response.json()["error"]
    assert error["code"] == code
    assert isinstance(error["message"], str) and error["message"]
    assert response.headers["X-Request-ID"] == error["request_id"]
    assert error["request_id"]
    return error
