"""Check readiness of dependencies used by document ingestion."""

import asyncio
from typing import Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db import database_errors
from app.errors import ExternalServiceError
from app.llm_client import EmbeddingClient
from app.schemas import HealthOut
from app.web_search import web_search_status

_READY_EMBEDDING_STATUSES: Final = frozenset({"ok", "configured"})


async def check_health(
    session: AsyncSession, embedder: EmbeddingClient, settings: Settings
) -> HealthOut:
    """Check PostgreSQL and the configured embedding provider concurrently.

    Web search is reported from the settings alone, so the check makes no paid Tavily call. It
    is optional and does not change the overall status.
    """

    database_ok, embedding_status = await asyncio.gather(
        _check_database(session), embedder.check_health()
    )
    ready = database_ok and embedding_status in _READY_EMBEDDING_STATUSES
    return HealthOut(
        status="ok" if ready else "unavailable",
        database="ok" if database_ok else "unavailable",
        embedding_provider=settings.embed_provider,
        embedding_service=embedding_status,
        web_search=web_search_status(settings),
    )


async def _check_database(session: AsyncSession) -> bool:
    try:
        with database_errors():
            return await session.scalar(text("SELECT 1")) == 1
    except ExternalServiceError:
        return False
