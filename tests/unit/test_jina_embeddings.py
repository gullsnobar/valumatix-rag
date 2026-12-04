"""Exercise the Jina embedding provider and health reporting without network access."""

import json

import httpx
import pytest

from app.config import Settings
from app.errors import ExternalServiceError
from app.health import check_health
from app.llm_client import EmbeddingClient, EmbeddingKind

_DIMENSIONS = 8


def _settings(**values: object) -> Settings:
    defaults: dict[str, object] = {
        "database_url": "postgresql+asyncpg://localhost/test",
        "groq_api_key": "test",
        "jwt_secret": "test-jwt-secret-of-at-least-32-chars",
        "embed_provider": "jina",
        "jina_api_key": "jina-test-key",
        "jina_base_url": "https://jina.test/v1",
        "embed_dimensions": _DIMENSIONS,
    }
    return Settings(_env_file=None, **{**defaults, **values})


def _vector(seed: int) -> list[float]:
    return [float(seed)] * _DIMENSIONS


def _embedding_response(request: httpx.Request) -> httpx.Response:
    texts = json.loads(request.content)["input"]
    # Return items out of order to confirm the client restores input order by index.
    data = [
        {"object": "embedding", "index": index, "embedding": _vector(int(text))}
        for index, text in enumerate(texts)
    ]
    return httpx.Response(200, json={"model": "jina-embeddings-v3", "data": data[::-1]})


@pytest.mark.parametrize(
    ("kind", "task"), [("passage", "retrieval.passage"), ("query", "retrieval.query")]
)
async def test_jina_request_uses_task_for_kind(kind: EmbeddingKind, task: str) -> None:
    """Send the documented payload with the task adapter that matches the input kind."""

    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return _embedding_response(request)

    client = EmbeddingClient(_settings(), transport=httpx.MockTransport(respond))
    try:
        vectors = await client.embed(["1", "2", "3"], kind)
    finally:
        await client.aclose()

    assert vectors == [_vector(1), _vector(2), _vector(3)]
    (request,) = requests
    assert request.method == "POST"
    assert str(request.url) == "https://jina.test/v1/embeddings"
    assert request.headers["authorization"] == "Bearer jina-test-key"
    assert json.loads(request.content) == {
        "model": "jina-embeddings-v3",
        "task": task,
        "dimensions": _DIMENSIONS,
        "input": ["1", "2", "3"],
    }


async def test_jina_batches_of_32() -> None:
    """Split large inputs into batches of 32 and keep the overall order."""

    sizes: list[int] = []

    def respond(request: httpx.Request) -> httpx.Response:
        sizes.append(len(json.loads(request.content)["input"]))
        return _embedding_response(request)

    client = EmbeddingClient(_settings(), transport=httpx.MockTransport(respond))
    try:
        vectors = await client.embed([str(number) for number in range(70)], "passage")
    finally:
        await client.aclose()
    assert sizes == [32, 32, 6]
    assert vectors == [_vector(number) for number in range(70)]


@pytest.mark.parametrize(
    "data",
    [
        [{"index": 0, "embedding": [0.1] * (_DIMENSIONS - 1)}],
        [{"index": 0, "embedding": [float("nan")] * _DIMENSIONS}],
        [],
        [{"embedding": [0.1] * _DIMENSIONS}],
    ],
    ids=["wrong-dimensions", "not-finite", "missing-vector", "missing-index"],
)
async def test_jina_rejects_invalid_vectors(data: list[dict[str, object]]) -> None:
    """Reject vectors that do not match the stored dimension or the request."""

    client = EmbeddingClient(
        _settings(),
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"data": data})),
    )
    try:
        with pytest.raises(ExternalServiceError, match="Embedding service unavailable"):
            await client.embed(["1"], "query")
    finally:
        await client.aclose()


async def test_jina_server_error_is_retried_then_reported() -> None:
    """Retry a 500 like the Ollama path and surface a service error afterwards."""

    calls = 0

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(500, json={"detail": "Internal error"})

    client = EmbeddingClient(_settings(http_max_retries=2), transport=httpx.MockTransport(respond))
    try:
        with pytest.raises(ExternalServiceError, match="Embedding service unavailable"):
            await client.embed(["1"], "passage")
    finally:
        await client.aclose()
    assert calls == 2


async def test_jina_without_key_fails_without_a_request() -> None:
    """Report a missing key as unavailable instead of sending an unauthenticated request."""

    def respond(request: httpx.Request) -> httpx.Response:
        raise AssertionError("No request should be sent without a key")

    client = EmbeddingClient(_settings(jina_api_key=" "), transport=httpx.MockTransport(respond))
    try:
        with pytest.raises(ExternalServiceError):
            await client.embed(["1"], "query")
        assert await client.check_health() == "missing_key"
    finally:
        await client.aclose()


class _Session:
    async def scalar(self, statement: object) -> int:
        return 1


@pytest.mark.parametrize(
    ("key", "service", "status"),
    [("jina-test-key", "configured", "ok"), (None, "missing_key", "unavailable")],
)
async def test_jina_health_does_not_call_the_api(
    key: str | None, service: str, status: str
) -> None:
    """Report the key state for Jina, failing readiness only when the key is missing."""

    def respond(request: httpx.Request) -> httpx.Response:
        raise AssertionError("Health checks must not spend Jina tokens")

    settings = _settings(jina_api_key=key)
    client = EmbeddingClient(settings, transport=httpx.MockTransport(respond))
    try:
        report = await check_health(_Session(), client, settings)
    finally:
        await client.aclose()
    assert report.model_dump() == {
        "status": status,
        "database": "ok",
        "embedding_provider": "jina",
        "embedding_service": service,
        # Web search is optional, so a missing Tavily key never changes the overall status.
        "web_search": "missing_key",
    }
