"""Check DATABASE_URL normalization for Neon and the serverless engine configuration."""

import pytest
from sqlalchemy.pool import NullPool

from app.config import Settings, parse_database_url
from app.db import build_engine

_NEON_HOST = "ep-quiet-sun-a1b2c3d4.eu-central-1.aws.neon.tech"
_POOLER_HOST = "ep-quiet-sun-a1b2c3d4-pooler.eu-central-1.aws.neon.tech"


def _settings(**values: object) -> Settings:
    return Settings(
        _env_file=None,
        groq_api_key="test",
        jwt_secret="test-jwt-secret-of-at-least-32-chars",
        **{"database_url": "postgresql+asyncpg://rag:test@localhost:5433/rag", **values},
    )


def test_neon_url_drops_libpq_parameters_and_requires_ssl() -> None:
    """Convert Neon's libpq URL and move SSL from the query string to connect_args."""

    target = parse_database_url(
        f"postgresql://neondb_owner:p%40ss@{_NEON_HOST}/neondb"
        "?sslmode=require&channel_binding=require"
    )
    assert target.url == f"postgresql+asyncpg://neondb_owner:p%40ss@{_NEON_HOST}/neondb"
    assert target.connect_args == {"ssl": "require"}


def test_pooler_host_disables_statement_cache() -> None:
    """Accept the postgres:// scheme and avoid prepared-statement reuse behind PgBouncer."""

    target = parse_database_url(
        f"postgres://neondb_owner:secret@{_POOLER_HOST}/neondb?sslmode=require"
        "&application_name=policydesk"
    )
    assert target.url == (
        f"postgresql+asyncpg://neondb_owner:secret@{_POOLER_HOST}/neondb"
        "?application_name=policydesk"
    )
    assert target.connect_args["ssl"] == "require"
    assert target.connect_args["statement_cache_size"] == 0
    name = target.connect_args["prepared_statement_name_func"]
    assert callable(name) and name() != name()


def test_neon_host_requires_ssl_without_sslmode() -> None:
    """Require SSL for a Neon host even when the URL omits sslmode."""

    target = parse_database_url(f"postgresql://user:secret@{_NEON_HOST}/neondb")
    assert target.connect_args == {"ssl": "require"}


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+asyncpg://rag:change_me@localhost:5433/rag",
        "postgresql://rag:change_me@localhost:5433/rag?sslmode=disable",
    ],
)
def test_local_url_keeps_plain_connection(url: str) -> None:
    """Leave the Docker database URL usable as before, without SSL options."""

    target = parse_database_url(url)
    assert target.url == "postgresql+asyncpg://rag:change_me@localhost:5433/rag"
    assert target.connect_args == {}


def test_database_url_is_hidden_from_repr() -> None:
    """Keep the password out of logged settings and target objects."""

    settings = _settings(database_url=f"postgresql://user:hunter2@{_NEON_HOST}/neondb")
    assert "hunter2" not in repr(settings)
    assert "hunter2" not in repr(settings.database)


async def test_serverless_engine_uses_null_pool() -> None:
    """Open a fresh connection per checkout on serverless hosts and pool locally."""

    serverless = build_engine(
        _settings(
            serverless=True,
            database_url=f"postgresql://user:secret@{_POOLER_HOST}/neondb?sslmode=require",
        )
    )
    pooled = build_engine(_settings())
    try:
        assert isinstance(serverless.pool, NullPool)
        assert "sslmode" not in serverless.url.query
        assert not isinstance(pooled.pool, NullPool)
    finally:
        await serverless.dispose()
        await pooled.dispose()
