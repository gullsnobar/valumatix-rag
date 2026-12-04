"""Check the startup warnings for settings that cannot work on Vercel."""

import pytest

from app.config import Settings, deployment_problems

_NEON_URL = (
    "postgresql://user:secret@ep-quiet-sun-a1b2c3d4-pooler.eu-central-1.aws.neon.tech/neondb"
)


def _settings(**values: object) -> Settings:
    defaults: dict[str, object] = {
        "database_url": "postgresql+asyncpg://rag:change_me@localhost:5433/rag",
        "groq_api_key": "test",
        "jwt_secret": "test-jwt-secret-of-at-least-32-chars",
    }
    return Settings(_env_file=None, **{**defaults, **values})


def _production(**values: object) -> Settings:
    return _settings(
        **{
            "database_url": _NEON_URL,
            "embed_provider": "jina",
            "jina_api_key": "jina-test-key",
            "fallback_provider": "groq",
            "serverless": True,
            "min_similarity": 0.314,
            "cors_origins": "https://policydesk.vercel.app",
            "tavily_api_key": "tvly-test-key",
            **values,
        }
    )


def test_local_development_reports_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stay quiet outside Vercel, where the local Docker and Ollama defaults are correct."""

    monkeypatch.delenv("VERCEL", raising=False)
    assert deployment_problems(_settings()) == []


def test_local_env_copied_to_vercel_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    """Name each setting from a local .env that breaks a Vercel deployment."""

    monkeypatch.setenv("VERCEL", "1")
    problems = " ".join(deployment_problems(_settings()))
    assert "DATABASE_URL points to localhost" in problems
    assert "EMBED_PROVIDER is ollama" in problems
    assert "FALLBACK_PROVIDER is ollama" in problems
    assert "SERVERLESS is not true" in problems
    assert "CORS_ORIGINS has no deployed frontend URL" in problems
    assert "change_me" not in problems


def test_production_settings_report_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Accept the settings documented in DEPLOYMENT.md."""

    monkeypatch.setenv("VERCEL", "1")
    assert deployment_problems(_production()) == []


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({"jina_api_key": None}, "JINA_API_KEY is not set"),
        ({"min_similarity": 0.45}, "Jina embeddings need 0.314"),
        ({"tavily_api_key": None}, "TAVILY_API_KEY is not set"),
    ],
)
def test_jina_settings_are_checked(
    monkeypatch: pytest.MonkeyPatch, values: dict[str, object], expected: str
) -> None:
    """Report a missing Jina or Tavily key and the bge-m3 low-match level left in place."""

    monkeypatch.setenv("VERCEL", "1")
    assert any(expected in problem for problem in deployment_problems(_production(**values)))
