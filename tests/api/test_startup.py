"""Check that a database outage at startup degrades to 503s instead of stopping the app."""

import httpx
import pytest

from app import db
from app.errors import ExternalServiceError
from app.llm_client import get_embedding_client
from app.main import app
from tests.api.support import FakeEmbeddingClient


async def test_startup_survives_database_outage(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start without the schema, then create it on first use once the database answers."""

    attempts = 0
    real_init_db = db.init_db

    async def flaky_init_db() -> None:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise ExternalServiceError("Database service unavailable")
        await real_init_db()

    monkeypatch.setattr(db, "init_db", flaky_init_db)
    monkeypatch.setattr(db, "_schema_ready", False)
    monkeypatch.setattr(db, "_SCHEMA_RETRY_SECONDS", 0.0)
    monkeypatch.setitem(app.dependency_overrides, get_embedding_client, FakeEmbeddingClient)

    async with app.router.lifespan_context(app):
        assert attempts == 1 and not db._schema_ready
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            response = await client.get("/health")

    assert response.status_code == 200, response.text
    assert attempts == 2 and db._schema_ready
