"""Search the public web through Tavily and sanitise every result before the model sees it."""

import asyncio
import html
import logging
import re
import unicodedata
from collections.abc import Collection
from dataclasses import dataclass
from math import isfinite
from time import perf_counter
from typing import Final, Literal, cast
from urllib.parse import urlsplit

import httpx
from starlette.requests import Request
from tenacity import AsyncRetrying, retry_if_exception, stop_after_attempt, wait_exponential

from app.config import Settings
from app.guardrails import INJECTION_PATTERNS

logger = logging.getLogger(__name__)

MAX_CONTENT_CHARS: Final = 800
MAX_TITLE_CHARS: Final = 200
_MAX_URL_CHARS: Final = 2048
REMOVED_CONTENT: Final = "[content removed: it contained instructions aimed at the AI]"
WebSearchStatus = Literal["ok", "missing_key", "disabled"]
WebSearchFailure = Literal["rate_limited", "unavailable", "invalid_response", "not_configured"]
# HTML comments and tags. A "<" followed by a space, as in "a < b", is left alone.
_TAG = re.compile(r"<!--.*?-->|</?[A-Za-z][^<>]*>", re.S)
# Zero-width (non-)joiners shape Arabic-script and emoji text: the only format characters kept.
_KEPT_FORMAT_CHARACTERS: Final = frozenset({"\u200c", "\u200d"})
_RETRY_WAIT = wait_exponential(multiplier=0.5, max=4)


class WebSearchError(Exception):
    """Report a search that was rate limited or still failed after retries."""

    def __init__(self, reason: WebSearchFailure) -> None:
        """Keep a short, stable reason that is safe to show the model and store."""

        super().__init__(reason)
        self.reason: WebSearchFailure = reason


@dataclass(frozen=True)
class WebResult:
    """Carry one sanitised search result and its citation ID (W1, W2, ...)."""

    id: str
    title: str
    url: str
    domain: str
    content: str
    score: float
    flagged: bool


@dataclass(frozen=True)
class WebSearchOutcome:
    """Record one search: its query, sanitised results, latency, and any failure."""

    query: str
    results: list[WebResult]
    latency_ms: float
    error: WebSearchFailure | None = None


def web_search_status(settings: Settings) -> WebSearchStatus:
    """Report whether the web_search tool can be offered, without calling Tavily."""

    if not settings.web_search_enabled:
        return "disabled"
    return "ok" if settings.tavily_key else "missing_key"


def clean_text(value: object) -> str:
    """Strip HTML tags, entities, control and invisible format characters, and extra spaces."""

    if not isinstance(value, str):
        return ""
    text = _TAG.sub(" ", html.unescape(_TAG.sub(" ", value)))
    kept = (
        " " if unicodedata.category(character) == "Cc" else character
        for character in text
        if unicodedata.category(character) != "Cf" or character in _KEPT_FORMAT_CHARACTERS
    )
    return " ".join("".join(kept).split())


def _truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _parse_url(value: object) -> tuple[str, str, str] | None:
    """Return the URL, its display domain, and a duplicate key, or None if it is not http(s)."""

    if not isinstance(value, str):
        return None
    url = value.strip()
    if (
        not url
        or len(url) > _MAX_URL_CHARS
        or any(
            character.isspace() or unicodedata.category(character) in {"Cc", "Cf"}
            for character in url
        )
    ):
        return None
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    if parts.scheme.lower() not in {"http", "https"} or not host:
        return None
    domain = host.removeprefix("www.")
    # http and https copies, "www.", a trailing slash, and the fragment do not make a new page.
    key = f"{domain}{parts.path.rstrip('/')}?{parts.query}"
    return url, domain, key


def _injected(text: str) -> bool:
    return any(pattern.search(text) for pattern in INJECTION_PATTERNS)


def _score(value: object) -> float:
    if type(value) not in (int, float) or not isfinite(cast(float, value)):
        return 0.0
    return round(min(1.0, max(0.0, float(cast(float, value)))), 4)


def sanitize_results(
    raw_results: object,
    *,
    start: int = 1,
    exclude: Collection[str] = (),
    limit: int | None = None,
) -> list[WebResult]:
    """Turn raw Tavily results into safe, numbered results for the prompt and the API.

    Only http(s) URLs are kept, duplicates (including URLs in `exclude`, returned by an earlier
    search) are dropped, text is cleaned and truncated, and a result whose title or content
    contains instructions aimed at the model has its content replaced and is flagged.
    """

    if not isinstance(raw_results, list):
        return []
    seen = {parsed[2] for url in exclude if (parsed := _parse_url(url))}
    results: list[WebResult] = []
    for raw in raw_results:
        if limit is not None and len(results) >= limit:
            break
        if not isinstance(raw, dict) or (parsed := _parse_url(raw.get("url"))) is None:
            continue
        url, domain, key = parsed
        title = clean_text(raw.get("title"))
        content = clean_text(raw.get("content"))
        if key in seen or not (title or content):
            continue
        seen.add(key)
        flagged = _injected(title) or _injected(content)
        if flagged:
            # Only the domain is logged: titles and page text may contain personal data.
            logger.warning(
                "Web result from %s flagged: it contained instructions to the AI", domain
            )
            content = REMOVED_CONTENT
            if _injected(title):
                title = domain
        results.append(
            WebResult(
                id=f"W{start + len(results)}",
                title=_truncate(title or domain, MAX_TITLE_CHARS),
                url=url,
                domain=domain,
                content=_truncate(content, MAX_CONTENT_CHARS),
                score=_score(raw.get("score")),
                flagged=flagged,
            )
        )
    return results


def _is_transient(exc: BaseException) -> bool:
    return isinstance(exc, httpx.TransportError) or (
        isinstance(exc, httpx.HTTPStatusError) and 500 <= exc.response.status_code < 600
    )


class WebSearchClient:
    """Call the Tavily search API with retries, a time budget, and sanitised results."""

    def __init__(
        self, settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        """Create one connection pool for the application's lifetime."""

        self._settings = settings
        self._client = httpx.AsyncClient(
            base_url=settings.tavily_base_url,
            timeout=settings.web_search_timeout_seconds,
            transport=transport,
        )

    @property
    def available(self) -> bool:
        """Report whether search is enabled and a Tavily key is configured."""

        return web_search_status(self._settings) == "ok"

    async def search(
        self, query: str, *, start: int = 1, exclude: Collection[str] = ()
    ) -> WebSearchOutcome:
        """Search once and return sanitised results numbered from W{start}.

        Transport errors, timeouts, and 5xx responses are retried within
        WEB_SEARCH_TIMEOUT_SECONDS. A 429, another error status, or a final failure raises
        WebSearchError. The query and the results are never logged.
        """

        key = self._settings.tavily_key
        if not self._settings.web_search_enabled or key is None:
            raise WebSearchError("not_configured")
        started = perf_counter()
        try:
            async with asyncio.timeout(self._settings.web_search_timeout_seconds):
                response = await AsyncRetrying(
                    stop=stop_after_attempt(self._settings.http_max_retries),
                    wait=_RETRY_WAIT,
                    retry=retry_if_exception(_is_transient),
                    reraise=True,
                )(self._post, query, key)
            payload = response.json()
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            logger.warning("Web search failed (HTTP %d)", status)
            raise WebSearchError("rate_limited" if status == 429 else "unavailable") from None
        except (httpx.HTTPError, httpx.InvalidURL, TimeoutError) as exc:
            logger.warning("Web search failed (%s)", type(exc).__name__)
            raise WebSearchError("unavailable") from None
        except ValueError:
            logger.warning("Web search returned a response that is not JSON")
            raise WebSearchError("invalid_response") from None
        raw_results = payload.get("results") if isinstance(payload, dict) else None
        if not isinstance(raw_results, list):
            logger.warning("Web search returned an unexpected response shape")
            raise WebSearchError("invalid_response")
        results = sanitize_results(
            raw_results, start=start, exclude=exclude, limit=self._settings.tavily_max_results
        )
        latency_ms = round((perf_counter() - started) * 1000, 2)
        logger.info("Web search returned %d results in %.0f ms", len(results), latency_ms)
        return WebSearchOutcome(query, results, latency_ms)

    async def aclose(self) -> None:
        """Close the HTTP connection pool."""

        await self._client.aclose()

    async def _post(self, query: str, key: str) -> httpx.Response:
        response = await self._client.post(
            "/search",
            headers={"Authorization": f"Bearer {key}"},
            json={
                "query": query,
                "max_results": self._settings.tavily_max_results,
                "search_depth": self._settings.tavily_search_depth,
                "include_answer": False,
                "include_raw_content": False,
            },
        )
        return response.raise_for_status()


def get_web_search_client(request: Request) -> WebSearchClient:
    """Return the web search client created for the current application lifespan."""

    return cast(WebSearchClient, request.app.state.web_search_client)
