"""Map question workflows to API responses, validated SSE, and metrics."""

import logging
import traceback
from collections.abc import AsyncIterator
from contextlib import aclosing
from dataclasses import asdict
from datetime import timedelta
from time import perf_counter
from typing import cast

from langchain_core.runnables import RunnableConfig
from langsmith import tracing_context
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db import AskLog, SessionFactory
from app.errors import DailyLimitReachedError, ExternalServiceError, RagServiceError
from app.graph import State, build_graph
from app.llm_client import ChatClient, EmbeddingClient
from app.repository import count_asks_since, insert_ask_log
from app.schemas import (
    AskRequest,
    AskResponse,
    CitationOut,
    ErrorBody,
    ErrorResponse,
    RetrievedChunkOut,
    WebSourceOut,
)
from app.web_search import WebSearchClient

logger = logging.getLogger(__name__)
_QUOTA_WINDOW = timedelta(days=1)


async def enforce_daily_ask_limit(session: AsyncSession, owner_id: str, settings: Settings) -> None:
    """Refuse a question once the owner asked the daily maximum in the last 24 hours.

    The count comes from ask_logs in the database, so it holds across serverless instances.
    """

    limit = settings.max_asks_per_user_per_day
    if await count_asks_since(session, owner_id, _QUOTA_WINDOW) >= limit:
        raise DailyLimitReachedError(limit)


class AskService:
    """Run the question workflow with request-scoped dependencies."""

    def __init__(
        self,
        session: AsyncSession,
        embedder: EmbeddingClient,
        chat: ChatClient,
        settings: Settings,
        owner_id: str,
        request_id: str,
        web_search: WebSearchClient | None = None,
    ) -> None:
        """Bind the request's services, ownership, and correlation ID.

        Without a web search client the web_search tool is never offered to the model.
        """

        self._owner_id = owner_id
        self._request_id = request_id
        self._settings = settings
        self._config: RunnableConfig = {
            "configurable": {
                "session": session,
                "embedder": embedder,
                "chat_client": chat,
                "web_search": web_search,
                "settings": settings,
            }
        }

    async def answer(self, request: AskRequest) -> AskResponse:
        """Run the graph once and record the outcome."""

        started = perf_counter()
        state = self._initial_state(request)
        error = True
        try:
            with tracing_context(enabled=False):
                state = cast(State, await build_graph().ainvoke(state, self._config))
            response = self._response(state)
            error = False
            return response
        finally:
            await self._log(state, started, error)

    async def stream(self, request: AskRequest) -> AsyncIterator[str]:
        """Stream stages live, then the validated answer text and the final result."""

        started = perf_counter()
        state = self._initial_state(request)
        error: ErrorBody | None = None
        try:
            with tracing_context(enabled=False):
                async with aclosing(
                    build_graph().astream(state, self._config, stream_mode=["custom", "values"])
                ) as events:
                    async for mode, payload in events:
                        if mode == "values":
                            state = payload
                        elif payload["type"] == "stage":
                            yield _event("stage", _StageEvent(stage=payload["stage"]))
            response = self._response(state)
        except RagServiceError as exc:
            error = ErrorBody(code=exc.error_code, message=str(exc), request_id=self._request_id)
        except Exception as exc:
            logger.error(
                "Question stream failed (%s)\n%s",
                type(exc).__name__,
                "".join(traceback.format_tb(exc.__traceback__)),
            )
            error = ErrorBody(
                code="internal_error",
                message="An unexpected error occurred.",
                request_id=self._request_id,
            )
        await self._log(state, started, error is not None)
        if error is not None:
            yield _event("error", ErrorResponse(error=error))
            return

        if not response.refused:
            # The model may still call a tool until its final reply, so text is released only
            # after the whole answer has passed output validation.
            yield _event("token", _TokenEvent(text=response.answer))
        yield _event("done", response)

    def _initial_state(self, request: AskRequest) -> State:
        return {
            "question": request.question,
            "owner_id": self._owner_id,
            "top_k": request.top_k,
            "timings_ms": {},
        }

    def _response(self, state: State) -> AskResponse:
        chunks = state.get("chunks", [])
        chunk_by_citation = {chunk.citation_id: chunk for chunk in chunks}
        cited = state.get("citations", [])
        citations: list[CitationOut] = []
        # Document citations only. Cited web results are marked in web_sources instead.
        for citation in cited:
            chunk = chunk_by_citation.get(citation)
            if chunk is None:
                continue
            citations.append(
                CitationOut(
                    id=citation,
                    chunk_id=chunk.chunk_id,
                    document_id=chunk.document_id,
                    filename=chunk.filename,
                    page=chunk.page,
                    section=chunk.section,
                )
            )
        outcomes = state.get("web_outcomes", [])
        return AskResponse(
            answer=state["answer"],
            refused=state.get("refused", False),
            refusal_reason=state.get("refusal_reason"),
            citations=citations,
            chunks=[
                RetrievedChunkOut(**asdict(chunk), cited=chunk.citation_id in cited)
                for chunk in chunks
            ],
            retrieved_count=len(chunks),
            provider=state.get("provider"),
            model=state.get("model"),
            timings_ms=state["timings_ms"],
            prompt_tokens=state.get("prompt_tokens", 0),
            completion_tokens=state.get("completion_tokens", 0),
            request_id=self._request_id,
            answer_source=state.get("answer_source", "none"),
            web_searched=bool(outcomes),
            web_queries=[outcome.query for outcome in outcomes],
            web_sources=[
                WebSourceOut(
                    id=result.id,
                    title=result.title,
                    url=result.url,
                    domain=result.domain,
                    snippet=result.content,
                    cited=result.id in cited,
                    flagged=result.flagged,
                )
                for result in state.get("web_results", [])
            ],
            web_search_ms=_web_search_ms(state),
            tool_calls=state.get("tool_calls", 0),
            # Informational only. The model has already decided whether these passages answer
            # the question; this flag never routes or refuses.
            low_match=max((chunk.similarity for chunk in chunks), default=0.0)
            < self._settings.min_similarity,
        )

    async def _log(self, state: State, started: float, error: bool) -> None:
        entry = AskLog(
            owner_id=self._owner_id,
            request_id=self._request_id,
            question_chars=len(state["question"]),
            latency_ms=round((perf_counter() - started) * 1000, 2),
            provider=state.get("provider"),
            model=state.get("model"),
            refused=state.get("refused", False),
            refusal_reason=state.get("refusal_reason"),
            error=error,
            prompt_tokens=state.get("prompt_tokens", 0),
            completion_tokens=state.get("completion_tokens", 0),
            retrieved_count=len(state.get("chunks", [])),
            timings_ms=state["timings_ms"],
            web_searched=bool(state.get("web_outcomes")),
            web_search_ms=_web_search_ms(state),
            answer_source=state.get("answer_source", "none"),
        )
        try:
            async with SessionFactory() as session:
                await insert_ask_log(session, entry)
        except ExternalServiceError:
            logger.warning("Could not persist question metrics")


def _web_search_ms(state: State) -> float:
    return round(sum(outcome.latency_ms for outcome in state.get("web_outcomes", [])), 2)


class _StageEvent(BaseModel):
    stage: str


class _TokenEvent(BaseModel):
    text: str


def _event(name: str, data: BaseModel) -> str:
    return f"event: {name}\ndata: {data.model_dump_json()}\n\n"
