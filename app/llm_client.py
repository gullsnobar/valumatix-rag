"""Provide async embedding and OpenAI-compatible chat clients."""

import json
import logging
import re
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from contextlib import aclosing
from dataclasses import dataclass
from math import isfinite
from typing import Final, Literal, Self, TypedDict, cast

import httpx
from starlette.requests import Request
from tenacity import AsyncRetrying, retry_if_exception, stop_after_attempt, wait_exponential

from app.config import Settings
from app.errors import ExternalServiceError, RateLimitedError
from app.schemas import EmbeddingStatus

logger = logging.getLogger(__name__)
_CHAT_FAILURES = (
    httpx.HTTPError,
    httpx.InvalidURL,
    ValueError,
    TypeError,
    KeyError,
    IndexError,
    AttributeError,
)
EmbeddingKind = Literal["passage", "query"]
_JINA_BATCH_SIZE: Final = 32
_JINA_TASKS: Final[dict[EmbeddingKind, str]] = {
    "passage": "retrieval.passage",
    "query": "retrieval.query",
}
GROQ_FALLBACK: Final = "groq-fallback"
_THINKING = re.compile(r"<think>.*?(?:</think>|$)\s*", re.S)


class EmbeddingClient:
    """Embed batches with Ollama or Jina over a shared HTTP connection pool."""

    def __init__(
        self, settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        """Configure the selected provider's endpoint and request timeout."""

        self._settings = settings
        self._jina = settings.embed_provider == "jina"
        self._client = httpx.AsyncClient(
            base_url=settings.jina_base_url if self._jina else settings.ollama_base_url,
            timeout=settings.http_timeout_seconds,
            transport=transport,
        )

    async def embed(self, texts: list[str], kind: EmbeddingKind) -> list[list[float]]:
        """Return embeddings in input order, retrying transient request failures.

        Jina encodes stored passages and search queries with separate task adapters.
        Ollama embeds both kinds the same way.
        """

        vectors: list[list[float]] = []
        batch_size = _JINA_BATCH_SIZE if self._jina else self._settings.embedding_batch_size
        try:
            for start in range(0, len(texts), batch_size):
                batch = texts[start : start + batch_size]
                response = await self._request_embeddings(batch, kind)
                vectors.extend(self._validate_vectors(self._extract(response.json()), len(batch)))
        except (httpx.HTTPError, httpx.InvalidURL, ValueError, OverflowError) as exc:
            logger.warning("Embedding request failed (%s)", type(exc).__name__)
            raise ExternalServiceError("Embedding service unavailable") from exc
        return vectors

    async def check_health(self) -> EmbeddingStatus:
        """Ping Ollama, or report whether a Jina key is set without spending tokens."""

        if self._jina:
            return "configured" if self._jina_key() else "missing_key"
        try:
            response = await self._client.get("/api/tags")
            return "ok" if response.is_success else "unavailable"
        except (httpx.HTTPError, httpx.InvalidURL):
            return "unavailable"

    async def aclose(self) -> None:
        """Close the shared HTTP client."""

        await self._client.aclose()

    def _jina_key(self) -> str | None:
        key = self._settings.jina_api_key
        if key is None:
            return None
        return key.get_secret_value().strip() or None

    async def _request_embeddings(self, batch: list[str], kind: EmbeddingKind) -> httpx.Response:
        return await _retrying(self._settings)(self._post_batch, batch, kind)

    async def _post_batch(self, batch: list[str], kind: EmbeddingKind) -> httpx.Response:
        if not self._jina:
            response = await self._client.post(
                "/api/embed", json={"model": self._settings.embed_model, "input": batch}
            )
            return response.raise_for_status()
        key = self._jina_key()
        if key is None:
            raise ValueError("JINA_API_KEY is not configured")
        response = await self._client.post(
            "/embeddings",
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": self._settings.jina_model,
                "task": _JINA_TASKS[kind],
                "dimensions": self._settings.embed_dimensions,
                "input": batch,
            },
        )
        return response.raise_for_status()

    def _extract(self, payload: object) -> object:
        if not self._jina:
            return payload.get("embeddings") if isinstance(payload, dict) else None
        # Jina returns {"data": [{"index": 0, "embedding": [...]}, ...]}.
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, list) or not all(
            isinstance(item, dict) and type(item.get("index")) is int for item in data
        ):
            raise ValueError("Unexpected embedding response")
        return [item.get("embedding") for item in sorted(data, key=lambda item: item["index"])]

    def _validate_vectors(self, vectors: object, expected_count: int) -> list[list[float]]:
        if not isinstance(vectors, list) or len(vectors) != expected_count:
            raise ValueError("Unexpected embedding count")
        for vector in vectors:
            if (
                not isinstance(vector, list)
                or len(vector) != self._settings.embed_dimensions
                or any(type(value) not in (float, int) or not isfinite(value) for value in vector)
            ):
                raise ValueError("Invalid embedding vector")
        return [[float(value) for value in vector] for vector in vectors]


def _retrying(settings: Settings) -> AsyncRetrying:
    """Retry transport errors and 5xx responses with exponential backoff."""

    return AsyncRetrying(
        stop=stop_after_attempt(settings.http_max_retries),
        wait=wait_exponential(),
        retry=retry_if_exception(_is_transient),
        reraise=True,
    )


def _is_transient(exc: BaseException) -> bool:
    return isinstance(exc, httpx.TransportError) or (
        isinstance(exc, httpx.HTTPStatusError) and 500 <= exc.response.status_code < 600
    )


def get_embedding_client(request: Request) -> EmbeddingClient:
    """Return the client created for the current application lifespan."""

    return cast(EmbeddingClient, request.app.state.embedding_client)


class Message(TypedDict):
    """Represent a text message in the OpenAI chat format."""

    role: str
    content: str


@dataclass(frozen=True)
class ChatResult:
    """Store the generated text, chosen provider, and token counts."""

    text: str
    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int


class ChatStream(AsyncIterator[str]):
    """Iterate over text deltas and expose the result after consumption."""

    def __init__(self, produce: Callable[[Self], AsyncGenerator[str, None]]) -> None:
        """Create a separate stream and result slot for this request."""

        self.result: ChatResult | None = None
        self._iterator = produce(self)

    def __aiter__(self) -> Self:
        """Return this request's iterator."""

        return self

    async def __anext__(self) -> str:
        """Return the next delta when it becomes available."""

        return await anext(self._iterator)

    async def aclose(self) -> None:
        """Release the response on early exit."""

        await self._iterator.aclose()


class _InterruptedChatStream(Exception):
    """Indicate a stream that stopped after emitting part of an answer."""


class ChatClient:
    """Use Groq chat completions with an optional Ollama or secondary Groq fallback."""

    def __init__(
        self, settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        """Create one HTTP connection pool for both chat providers."""

        self._settings = settings
        self._client = httpx.AsyncClient(timeout=settings.http_timeout_seconds, transport=transport)

    async def complete(
        self, messages: list[Message], max_tokens: int, temperature: float
    ) -> ChatResult:
        """Return a completion from the first available provider."""

        providers = self._providers()
        for index, (provider, model) in enumerate(providers):
            try:
                response = await self._send(
                    provider,
                    self._payload(provider, model, messages, max_tokens, temperature),
                    final=index == len(providers) - 1,
                )
                payload = response.json()
                text = _completion_text(payload)
                return self._result(text, provider, model, messages, payload.get("usage"))
            except _CHAT_FAILURES as exc:
                logger.warning("Chat provider %s failed (%s)", provider, type(exc).__name__)
        raise ExternalServiceError("Language model unavailable")

    def stream(self, messages: list[Message], max_tokens: int, temperature: float) -> ChatStream:
        """Return an iterator over deltas with final usage on its result field."""

        return ChatStream(lambda stream: self._stream(stream, messages, max_tokens, temperature))

    async def classify_injection(self, text: str) -> float | None:
        """Return an optional Groq Prompt Guard probability."""

        try:
            response = await self._post(
                "groq",
                self._payload(
                    "groq", self._settings.guard_model, [{"role": "user", "content": text}], 10, 0.0
                ),
                final=self._settings.fallback_provider == "none",
            )
            value = _completion_text(response.json()).strip().upper()
            if value in {"MALICIOUS", "JAILBREAK", "INJECTION", "LABEL_1"}:
                return 1.0
            if value in {"BENIGN", "LABEL_0"}:
                return 0.0
            probability = float(value)
            return probability if 0.0 <= probability <= 1.0 else None
        except RateLimitedError:
            raise
        except Exception:
            return None

    async def aclose(self) -> None:
        """Close the HTTP connection pool."""

        await self._client.aclose()

    def _providers(self) -> tuple[tuple[str, str], ...]:
        primary = ("groq", self._settings.llm_model)
        match self._settings.fallback_provider:
            case "ollama":
                return (primary, ("ollama", self._settings.fallback_llm_model))
            case "groq":
                return (primary, (GROQ_FALLBACK, self._settings.groq_fallback_model))
        return (primary,)

    def _payload(
        self,
        provider: str,
        model: str,
        messages: list[Message],
        max_tokens: int,
        temperature: float,
    ) -> dict[str, object]:
        if provider == GROQ_FALLBACK:
            max_tokens = min(max_tokens, self._settings.llm_max_tokens)
        payload: dict[str, object] = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if model.startswith("openai/gpt-oss"):
            payload["reasoning_effort"] = "low"
        elif model.startswith("qwen/qwen3"):
            # Qwen3 thinks aloud by default, which would spend the capped token budget.
            payload["reasoning_effort"] = "none"
        return payload

    async def _send(
        self, provider: str, payload: dict[str, object], *, final: bool
    ) -> httpx.Response:
        return await _retrying(self._settings)(self._post, provider, payload, final=final)

    async def _post(
        self,
        provider: str,
        payload: dict[str, object],
        *,
        stream: bool = False,
        final: bool = False,
    ) -> httpx.Response:
        if provider == "ollama":
            base = f"{self._settings.ollama_base_url.rstrip('/')}/v1"
            headers = {}
        else:
            base = self._settings.groq_base_url
            headers = {"Authorization": f"Bearer {self._settings.groq_api_key.get_secret_value()}"}
        url = f"{base.rstrip('/')}/chat/completions"
        for attempt in range(2):
            request = self._client.build_request("POST", url, json=payload, headers=headers)
            response = await self._client.send(request, stream=stream)
            if response.is_success:
                return response
            try:
                # Report a Groq rate limit only when no fallback provider remains.
                if provider != "ollama" and response.status_code == 429 and final:
                    raise RateLimitedError.from_retry_after(response.headers.get("Retry-After"))
                if (
                    attempt == 0
                    and provider != "ollama"
                    and response.status_code == 400
                    and "reasoning_effort" in payload
                ):
                    body = (await response.aread()).lower()
                    if b"reasoning_effort" in body or b"unknown parameter" in body:
                        payload.pop("reasoning_effort")
                        continue
                response.raise_for_status()
            finally:
                await response.aclose()
        raise ValueError("Unsupported chat request")

    async def _stream(
        self, stream: ChatStream, messages: list[Message], max_tokens: int, temperature: float
    ) -> AsyncGenerator[str, None]:
        providers = self._providers()
        for index, (provider, model) in enumerate(providers):
            payload = self._payload(provider, model, messages, max_tokens, temperature)
            payload["stream"] = True
            if provider != "ollama":
                payload["stream_options"] = {"include_usage": True}
            final = index == len(providers) - 1
            try:
                async for attempt in _retrying(self._settings):
                    with attempt:
                        async with aclosing(
                            self._read_stream(stream, provider, model, payload, messages, final)
                        ) as deltas:
                            async for delta in deltas:
                                yield delta
                        return
            except _InterruptedChatStream:
                logger.warning("Chat stream from %s ended before completion", provider)
                break
            except _CHAT_FAILURES as exc:
                logger.warning("Chat stream provider %s failed (%s)", provider, type(exc).__name__)
        raise ExternalServiceError("Language model unavailable")

    async def _read_stream(
        self,
        stream: ChatStream,
        provider: str,
        model: str,
        payload: dict[str, object],
        messages: list[Message],
        final: bool,
    ) -> AsyncGenerator[str, None]:
        parts: list[str] = []
        usage = None
        finished = False
        response = await self._post(provider, payload, stream=True, final=final)
        try:
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line.removeprefix("data:").strip()
                if data == "[DONE]":
                    finished = True
                    break
                event = json.loads(data)
                usage = event.get("usage") or usage
                for choice in event.get("choices") or []:
                    finished |= choice.get("finish_reason") is not None
                    delta = choice.get("delta", {}).get("content")
                    if isinstance(delta, str) and delta:
                        parts.append(delta)
                        yield delta
            text = _THINKING.sub("", "".join(parts))
            if not finished or not text.strip():
                raise ValueError("Incomplete chat stream")
        except _CHAT_FAILURES as exc:
            if parts:
                # Once text has been emitted, a retry would splice together two answers.
                raise _InterruptedChatStream from exc
            raise
        finally:
            await response.aclose()
        stream.result = self._result(text, provider, model, messages, usage)

    @staticmethod
    def _result(
        text: str, provider: str, model: str, messages: list[Message], usage: object
    ) -> ChatResult:
        counts = usage if isinstance(usage, dict) else {}
        prompt = counts.get("prompt_tokens")
        completion = counts.get("completion_tokens")
        if not isinstance(prompt, int):
            prompt = round(1.3 * sum(len(message["content"].split()) for message in messages))
        if not isinstance(completion, int):
            completion = round(1.3 * len(text.split()))
        logger.info("Chat answered via %s", provider)
        return ChatResult(text, provider, model, prompt, completion)


def _completion_text(payload: object) -> str:
    if isinstance(payload, dict):
        choices = payload.get("choices")
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            message = choices[0].get("message")
            if isinstance(message, dict):
                text = message.get("content")
                if isinstance(text, str) and (answer := _THINKING.sub("", text)).strip():
                    return answer
    raise ValueError("Empty or malformed chat completion")


def get_chat_client(request: Request) -> ChatClient:
    """Return the chat client owned by the current application lifespan."""

    return cast(ChatClient, request.app.state.chat_client)
