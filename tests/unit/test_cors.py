"""Check parsing of the comma-separated CORS_ORIGINS setting and its use by the app."""

import httpx
import pytest

from app.config import Settings, get_settings
from app.main import app


def _settings(cors_origins: str) -> Settings:
    return Settings(
        _env_file=None,
        database_url="postgresql+asyncpg://localhost/test",
        groq_api_key="test",
        jwt_secret="test",
        cors_origins=cors_origins,
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("http://localhost:5173", ["http://localhost:5173"]),
        (
            " https://policydesk.vercel.app/ ,http://localhost:5173,, ",
            ["https://policydesk.vercel.app", "http://localhost:5173"],
        ),
        ("", []),
    ],
)
def test_cors_origins_are_split_and_trimmed(value: str, expected: list[str]) -> None:
    """Ignore blanks and trailing slashes, which browsers never send in Origin."""

    assert _settings(value).cors_origin_list == expected


def test_default_cors_origin_is_the_local_frontend() -> None:
    """Keep the Vite development server allowed without extra configuration."""

    assert Settings.model_fields["cors_origins"].default == "http://localhost:5173"


@pytest.mark.parametrize("origin", ["http://localhost:5173", "https://unknown.example"])
async def test_preflight_uses_configured_origins(origin: str) -> None:
    """Answer a browser preflight only for an origin in CORS_ORIGINS."""

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.options(
            "/ask",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "authorization,content-type",
            },
        )
    allowed = origin in get_settings().cors_origin_list
    assert (response.headers.get("access-control-allow-origin") == origin) is allowed
    assert response.status_code == (200 if allowed else 400)
