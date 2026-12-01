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
        jwt_secret="test-jwt-secret-of-at-least-32-chars",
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


async def test_unknown_origin_is_never_granted() -> None:
    """Never grant an origin that is not in CORS_ORIGINS, so the browser blocks the read."""

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/limits", headers={"Origin": "https://evil.example"})
    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers
    assert "access-control-allow-credentials" not in response.headers


async def test_preflight_allows_only_the_headers_and_methods_the_client_uses() -> None:
    """Refuse other request headers and never allow credentialed requests."""

    origin = get_settings().cors_origin_list[0]
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        allowed = await client.options(
            "/documents/1",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "DELETE",
                "Access-Control-Request-Headers": "authorization",
            },
        )
        custom_header = await client.options(
            "/ask",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "x-custom-header",
            },
        )
        put = await client.options(
            "/ask", headers={"Origin": origin, "Access-Control-Request-Method": "PUT"}
        )
    assert allowed.status_code == 200
    assert "access-control-allow-credentials" not in allowed.headers
    methods = {item.strip() for item in allowed.headers["access-control-allow-methods"].split(",")}
    assert methods == {"GET", "POST", "DELETE", "OPTIONS"}
    assert custom_header.status_code == 400
    assert put.status_code == 400
