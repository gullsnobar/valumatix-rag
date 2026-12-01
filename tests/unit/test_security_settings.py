"""Check security-related settings: signing key, token lifetime, limits, and CORS origins."""

import pytest
from pydantic import ValidationError

from app.config import EXAMPLE_SIGNING_KEY, Settings

_VALID_KEY = "k" * 32


def _settings(**values: object) -> Settings:
    defaults: dict[str, object] = {
        "database_url": "postgresql+asyncpg://localhost/test",
        "groq_api_key": "test",
        "jwt_secret": _VALID_KEY,
    }
    return Settings(_env_file=None, **{**defaults, **values})


@pytest.mark.parametrize("key", ["k" * 31, EXAMPLE_SIGNING_KEY, f"  {EXAMPLE_SIGNING_KEY} "])
def test_weak_signing_keys_stop_startup(key: str) -> None:
    """Refuse short or public keys when settings load, without printing the value."""

    with pytest.raises(ValidationError) as raised:
        _settings(jwt_secret=key)
    assert "at least 32 characters" in str(raised.value)
    assert key.strip() not in str(raised.value)


def test_a_32_character_key_is_accepted() -> None:
    """Accept the documented minimum."""

    assert _settings().jwt_secret.get_secret_value() == _VALID_KEY


def test_public_demo_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep short-lived tokens and the documented abuse limits by default."""

    for name in (
        "JWT_EXPIRE_MINUTES",
        "MAX_DOCUMENTS_PER_USER",
        "MAX_ASKS_PER_USER_PER_DAY",
        "MAX_SIGNUPS_PER_IP_PER_HOUR",
        "EXTRACTION_TIMEOUT_SECONDS",
    ):
        monkeypatch.delenv(name, raising=False)
    settings = _settings()
    assert settings.jwt_expire_minutes == 240
    assert settings.max_documents_per_user == 50
    assert settings.max_asks_per_user_per_day == 100
    assert settings.max_signups_per_ip_per_hour == 5
    assert settings.signup_rate_limit == "5/hour"
    assert settings.extraction_timeout_seconds == 60


def test_wildcards_never_reach_the_cors_allow_list() -> None:
    """Drop "*" and pattern entries, which would otherwise open or silently break CORS."""

    settings = _settings(cors_origins="*, https://*.vercel.app, https://app.example ,null")
    assert settings.cors_origin_list == ["https://app.example"]
