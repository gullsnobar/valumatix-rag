"""Check how rate-limited callers are identified behind a proxy."""

import pytest
from starlette.requests import Request

from app.config import Settings, get_settings
from app.main import client_address


def _request(headers: dict[str, str]) -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": [(name.lower().encode(), value.encode()) for name, value in headers.items()],
            "client": ("10.0.0.7", 443),
        }
    )


def test_forwarded_address_is_used_when_trusted(monkeypatch: pytest.MonkeyPatch) -> None:
    """Count each Vercel caller separately instead of sharing the proxy's address."""

    monkeypatch.setattr(get_settings(), "trust_forwarded_for", True)
    assert client_address(_request({"X-Forwarded-For": "203.0.113.9, 10.1.1.1"})) == "203.0.113.9"
    assert client_address(_request({})) == "10.0.0.7"


def test_forwarded_address_is_ignored_when_untrusted(monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent a local client from choosing its own rate-limit bucket with a spoofed header."""

    monkeypatch.setattr(get_settings(), "trust_forwarded_for", False)
    assert client_address(_request({"X-Forwarded-For": "203.0.113.9"})) == "10.0.0.7"


@pytest.mark.parametrize(("vercel", "expected"), [("1", True), (None, False)])
def test_trust_defaults_to_running_on_vercel(
    monkeypatch: pytest.MonkeyPatch, vercel: str | None, expected: bool
) -> None:
    """Trust the forwarded header by default only where Vercel sets VERCEL=1."""

    if vercel is None:
        monkeypatch.delenv("VERCEL", raising=False)
    else:
        monkeypatch.setenv("VERCEL", vercel)
    monkeypatch.delenv("TRUST_FORWARDED_FOR", raising=False)
    settings = Settings(
        _env_file=None,
        database_url="postgresql+asyncpg://localhost/test",
        groq_api_key="test",
        jwt_secret="test-jwt-secret-of-at-least-32-chars",
    )
    assert settings.trust_forwarded_for is expected
