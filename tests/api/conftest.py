"""Share the isolated API client fixture across the API tests."""

from collections.abc import AsyncIterator
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import delete

from app.db import AskLog, Document, SessionFactory
from app.llm_client import get_embedding_client
from app.main import app, get_owner_id
from app.web_search import get_web_search_client
from tests.api.support import FakeEmbeddingClient, OfflineWebSearch


@pytest.fixture
async def document_api() -> AsyncIterator[tuple[httpx.AsyncClient, str]]:
    """Start the app and isolate each test by a unique owner that is cleaned up.

    Web search is unavailable unless a test installs its own client, so nothing reaches Tavily.
    """

    owner_id = f"test-{uuid4()}"
    app.dependency_overrides[get_owner_id] = lambda: owner_id
    app.dependency_overrides[get_embedding_client] = FakeEmbeddingClient
    app.dependency_overrides[get_web_search_client] = OfflineWebSearch
    try:
        async with app.router.lifespan_context(app):
            try:
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app, client=(owner_id, 1234)),
                    base_url="http://testserver",
                ) as client:
                    yield client, owner_id
            finally:
                async with SessionFactory.begin() as session:
                    await session.execute(delete(Document).where(Document.owner_id == owner_id))
                    await session.execute(delete(AskLog).where(AskLog.owner_id == owner_id))
    finally:
        app.dependency_overrides.pop(get_owner_id, None)
        app.dependency_overrides.pop(get_embedding_client, None)
        app.dependency_overrides.pop(get_web_search_client, None)
