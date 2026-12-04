"""Evaluate when the agent searches the web, on the real stack. Run: python -m evals.run_web.

Uses the same answering path as POST /ask (AskService and the LangGraph workflow) with Docker
PostgreSQL, bge-m3 embeddings through Ollama, Groq for the agent and the judge, and Tavily for
web search. The model is not deterministic, so every routing item is asked several times.
"""

import argparse
import asyncio
import hashlib
import json
import logging
from collections.abc import AsyncIterator, Collection
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import delete, func, select

from app.asking import AskService
from app.config import Settings, get_settings
from app.db import AskLog, Document, SessionFactory, engine, init_db
from app.errors import (
    ExternalServiceError,
    NoExtractableTextError,
    RagServiceError,
    RateLimitedError,
)
from app.generation import system_prompt
from app.ingestion.extractors import SUPPORTED_EXTENSIONS
from app.ingestion.pipeline import ingest_document
from app.llm_client import WEB_SEARCH_TOOL, ChatClient, EmbeddingClient
from app.schemas import AskRequest, AskResponse
from app.web_search import WebSearchClient, WebSearchError, WebSearchOutcome
from evals.judge import MAX_RATE_RETRIES, JudgeClient
from evals.metrics import GoldenItem
from evals.run import GOLDEN_SET, RESULTS_DIR, ROOT, ResultCache, write_json
from evals.web_routing_metrics import WebGoldenItem, score_run, summarize

WEB_GOLDEN_SET = ROOT / "evals" / "golden_set_web.json"
CACHE_PATH = RESULTS_DIR / "cache_web.json"
SUMMARY_PATH = RESULTS_DIR / "web_routing_summary.json"
OWNER = "eval-web"
# Questions the documents answer, asked once each to measure needless web searches.
REGRESSION_IDS = ("q03", "q05", "q08", "q12", "q14", "q16", "q19", "q22", "q25", "q28")
# An image-only PDF with no text layer. The app rejects it, so it is not indexed.
SCANNED_FILES = frozenset({"scanned_office_notice.pdf"})
_QUESTION_PAUSE_SECONDS = 8
# Each rate-limit retry waits at least this many seconds times the attempt number.
_RATE_LIMIT_BACKOFF_SECONDS = 15
# A brief provider or network outage (service_unavailable) is retried after a pause.
_OUTAGE_RETRIES = 2
_OUTAGE_PAUSE_SECONDS = 15
_EVAL_LOCK_ID = 1625130856
_CACHE_VERSION = 1
logger = logging.getLogger(__name__)

type Payload = dict[str, Any]


def _digest(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()
    return hashlib.sha256(encoded).hexdigest()


class _RecordingWebSearch(WebSearchClient):
    """The real Tavily client, also noting each search's result count or failure reason.

    The graph turns a failed search into a tool message, so the response alone cannot say
    whether Tavily failed. Nothing about the query or the pages is stored here.
    """

    def __init__(self, settings: Settings) -> None:
        """Create the client and an empty record of searches."""

        super().__init__(settings)
        self.searches: list[Payload] = []

    async def search(
        self, query: str, *, start: int = 1, exclude: Collection[str] = ()
    ) -> WebSearchOutcome:
        """Search with the real client and record how it went."""

        try:
            outcome = await super().search(query, start=start, exclude=exclude)
        except WebSearchError as exc:
            self.searches.append({"results": 0, "error": exc.reason})
            raise
        self.searches.append({"results": len(outcome.results), "error": outcome.error})
        return outcome


@asynccontextmanager
async def _exclusive_run() -> AsyncIterator[None]:
    # The eval owner is reserved and reused, so two runs must not overlap.
    async with engine.connect() as connection:
        locked = await connection.scalar(select(func.pg_try_advisory_lock(_EVAL_LOCK_ID)))
        if not locked:
            raise RuntimeError("Another web routing evaluation is using the eval-web owner.")
        await connection.commit()
        try:
            yield
        finally:
            await connection.execute(select(func.pg_advisory_unlock(_EVAL_LOCK_ID)))


async def _clear_documents() -> None:
    async with SessionFactory.begin() as session:
        await session.execute(delete(Document).where(Document.owner_id == OWNER))


async def _index_corpus(
    files: list[Path], embedder: EmbeddingClient, settings: Settings
) -> Payload:
    indexed = []
    skipped = []
    async with SessionFactory() as session:
        for path in files:
            if path.name in SCANNED_FILES:
                skipped.append({"file": path.name, "reason": "scanned_pdf"})
                continue
            data = await asyncio.to_thread(path.read_bytes)
            try:
                document = await ingest_document(
                    data, path.name, OWNER, session, embedder, settings
                )
                indexed.append({"file": path.name, "chunks": document.num_chunks})
            except NoExtractableTextError as exc:
                skipped.append({"file": path.name, "reason": exc.error_code})
    logger.info("Indexed %d files for %s. Skipped %d.", len(indexed), OWNER, len(skipped))
    return {"indexed": indexed, "skipped": skipped}


def rate_limit_delay(retry_after_seconds: float, attempt: int) -> float:
    """Return the wait before rate-limit retry number `attempt` (counted from 1).

    Never shorter than Groq's Retry-After, and longer with every attempt: a retry restarts the
    whole question, so the first model call (and any web search) spends tokens again before the
    call that was limited, and waiting only Retry-After can land in the same full token window.
    """

    return max(retry_after_seconds, float(_RATE_LIMIT_BACKOFF_SECONDS * attempt))


def _record(result: AskResponse, latency_ms: float | None, searches: list[Payload]) -> Payload:
    return {
        "searched": result.web_searched,
        "tool_calls": result.tool_calls,
        "web_queries": result.web_queries,
        "web_searches": searches,
        "answer_source": result.answer_source,
        "refused": result.refused,
        "refusal_reason": result.refusal_reason,
        "answer": result.answer,
        "doc_citations": [
            {"id": citation.id, "filename": citation.filename} for citation in result.citations
        ],
        "web_citations": [
            {"id": source.id, "domain": source.domain, "url": source.url}
            for source in result.web_sources
            if source.cited
        ],
        "web_sources": len(result.web_sources),
        "web_flagged": sum(source.flagged for source in result.web_sources),
        "retrieved_files": [chunk.filename for chunk in result.chunks],
        "top_similarity": max((chunk.similarity for chunk in result.chunks), default=None),
        "low_match": result.low_match,
        "latency_ms": latency_ms,
        "web_search_ms": result.web_search_ms,
        "timings_ms": result.timings_ms,
        "prompt_tokens": result.prompt_tokens,
        "completion_tokens": result.completion_tokens,
        "provider": result.provider,
        "model": result.model,
    }


async def _ask(
    label: str,
    question: str,
    embedder: EmbeddingClient,
    chat: ChatClient,
    web: _RecordingWebSearch,
    settings: Settings,
) -> Payload:
    """Answer once through AskService, retrying Groq rate limits and brief outages.

    Up to MAX_RATE_RETRIES rate-limit retries (each waiting rate_limit_delay) and
    _OUTAGE_RETRIES retries after a dependency outage; any other failure is recorded at once.
    """

    rate_retries = 0
    outage_retries = 0
    while True:
        request_id = f"eval-web-{label}-{uuid4()}"
        web.searches = []
        retries = {"rate_retries": rate_retries, "outage_retries": outage_retries}
        try:
            async with SessionFactory() as session:
                service = AskService(session, embedder, chat, settings, OWNER, request_id, web)
                result = await service.answer(AskRequest(question=question))
                latency = await session.scalar(
                    select(AskLog.latency_ms).where(
                        AskLog.owner_id == OWNER, AskLog.request_id == request_id
                    )
                )
            return {**_record(result, latency, web.searches), **retries}
        except RateLimitedError as exc:
            if rate_retries == MAX_RATE_RETRIES:
                logger.warning("%s still rate-limited after %d retries.", label, rate_retries)
                return {"error": exc.error_code, **retries}
            rate_retries += 1
            delay = rate_limit_delay(exc.retry_after_seconds, rate_retries)
            logger.info("%s rate-limited. Retrying in %.1f s.", label, delay)
            await asyncio.sleep(delay)
        except ExternalServiceError as exc:
            if outage_retries == _OUTAGE_RETRIES:
                logger.warning("%s answer failed (%s).", label, exc.error_code)
                return {"error": exc.error_code, **retries}
            outage_retries += 1
            logger.info("%s unavailable. Retrying in %d s.", label, _OUTAGE_PAUSE_SECONDS)
            await asyncio.sleep(_OUTAGE_PAUSE_SECONDS)
        except RagServiceError as exc:
            logger.warning("%s answer failed (%s).", label, exc.error_code)
            return {"error": exc.error_code, **retries}


async def _judge(
    run: Payload, item: WebGoldenItem, judge: JudgeClient, cache: ResultCache, settings: Settings
) -> None:
    """Score correctness of an answered documents or web item with the key_facts rule."""

    if "error" in run or run["refused"] or item["expected_route"] == "none":
        return
    key = _digest(
        [
            settings.judge_model,
            item["id"],
            item["question"],
            item["reference_answer"],
            item["key_facts"],
            run["answer"],
        ]
    )
    rating = cache.get("correctness", key)
    if rating is None:
        rating = await judge.correctness(
            item["question"], item["reference_answer"], run["answer"], key_facts=item["key_facts"]
        )
        if rating["score"] is not None or rating["reason"] == "judge_parse_error":
            cache.put("correctness", key, rating)
    run["correctness"] = rating


def _regression_items() -> list[WebGoldenItem]:
    # The documents answer these, so the expected route is documents and no search.
    items: list[GoldenItem] = json.loads(GOLDEN_SET.read_text(encoding="utf-8"))
    chosen = {item["id"]: item for item in items if item["id"] in REGRESSION_IDS}
    missing = set(REGRESSION_IDS) - chosen.keys()
    if missing:
        raise ValueError(f"Regression items missing from golden_set.json: {sorted(missing)}")
    return [
        {
            "id": chosen[item_id]["id"],
            "question": chosen[item_id]["question"],
            "expected_route": "documents",
            "expected_search": False,
            "expected_sources": chosen[item_id]["expected_sources"],
            "key_facts": chosen[item_id]["key_facts"],
            "reference_answer": chosen[item_id]["reference_answer"],
        }
        for item_id in REGRESSION_IDS
    ]


def _signature(settings: Settings, corpus_digest: str) -> Payload:
    fields = (
        "chunk_strategy",
        "retrieval_mode",
        "top_k",
        "candidate_k",
        "rrf_k",
        "embed_model",
        "llm_model",
        "llm_max_tokens",
        "llm_temperature",
        "guard_model",
        "tavily_search_depth",
        "tavily_max_results",
        "max_web_searches_per_question",
    )
    return {
        "version": _CACHE_VERSION,
        "corpus_digest": corpus_digest,
        # A changed prompt or tool description must not reuse earlier answers.
        "prompt_digest": _digest([system_prompt(web_search=True), WEB_SEARCH_TOOL]),
        **{field: getattr(settings, field) for field in fields},
    }


class _Pacer:
    """Wait between live questions to stay under the Groq free-tier per-minute limits."""

    def __init__(self, seconds: float) -> None:
        """Set the pause, which starts after the first live question."""

        self._seconds = seconds
        self._asked = False

    async def wait(self) -> None:
        """Pause before every live question except the first."""

        if self._asked:
            await asyncio.sleep(self._seconds)
        self._asked = True


async def _run_items(
    items: list[WebGoldenItem],
    repeats: int,
    phase: str,
    clients: tuple[EmbeddingClient, ChatClient, _RecordingWebSearch, JudgeClient | None],
    settings: Settings,
    cache: ResultCache,
    signature: Payload,
    pacer: _Pacer,
) -> list[Payload]:
    embedder, chat, web, judge = clients
    runs = []
    # Repeats go round the whole set, so a partial run still covers every item once.
    for repeat in range(1, repeats + 1):
        for item in items:
            label = f"{item['id']}#{repeat}"
            key = _digest([signature, phase, item["id"], item["question"], repeat])
            answer = cache.get(phase, key)
            cached = answer is not None
            if answer is None:
                await pacer.wait()
                answer = await _ask(label, item["question"], embedder, chat, web, settings)
                if "error" not in answer:
                    cache.put(phase, key, answer)
            run = {
                **score_run(item, repeat, answer),
                "question": item["question"],
                "cached": cached,
            }
            if judge is not None:
                await _judge(run, item, judge, cache, settings)
            runs.append(run)
            logger.info(
                "%s %s: searched=%s source=%s decision=%s outcome=%s%s",
                phase,
                label,
                run.get("searched"),
                run.get("answer_source"),
                run["decision_correct"],
                run["outcome_correct"],
                " (cached)" if cached else "",
            )
    return runs


def _percent(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1%}"


def _ms(value: float | None) -> str:
    return "n/a" if value is None else f"{value:,.0f} ms"


def _show_summary(summary: Payload, runs: list[Payload], regression: list[Payload]) -> None:
    routing, outcome = summary["routing_accuracy"], summary["outcome_accuracy"]
    print(f"\nRuns: {summary['completed']} completed, {summary['errors']} errors")
    print(f"{'Group':<11} {'Routing':>16} {'Outcome':>16} {'Searched':>16}")
    for group in ("overall", "documents", "web", "none"):
        searched = summary["search_rate"].get(group)
        print(
            f"{group:<11} "
            f"{routing[group]['correct']:>3}/{routing[group]['total']:<3} "
            f"{_percent(routing[group]['rate']):>8} "
            f"{outcome[group]['correct']:>3}/{outcome[group]['total']:<3} "
            f"{_percent(outcome[group]['rate']):>8} "
            + (
                f"{searched['correct']:>3}/{searched['total']:<3} {_percent(searched['rate']):>8}"
                if searched
                else ""
            )
        )
    print("\nExpected route vs answer_source")
    columns = ("documents", "web", "documents_and_web", "none", "error")
    print(f"{'':<11}" + "".join(f"{column:>19}" for column in columns))
    for route, row in summary["confusion"].items():
        print(f"{route:<11}" + "".join(f"{row[column]:>19}" for column in columns))
    stable = summary["consistency"]
    print(
        f"\nConsistency: {stable['consistent_items']}/{stable['items']} items "
        f"({_percent(stable['rate'])}); mixed: {', '.join(stable['inconsistent_items']) or 'none'}"
    )
    latency = summary["latency"]
    print(
        f"Latency without search: median {_ms(latency['no_search']['median_ms'])}, "
        f"p95 {_ms(latency['no_search']['p95_ms'])} ({latency['no_search']['runs']} runs)"
    )
    print(
        f"Latency with search:    median {_ms(latency['search']['median_ms'])}, "
        f"p95 {_ms(latency['search']['p95_ms'])} ({latency['search']['runs']} runs)"
    )
    print(
        f"Extra latency (medians): {_ms(latency['extra_median_ms'])}; "
        f"median web_search_ms {_ms(latency['median_web_search_ms'])}"
    )
    for group, scores in summary["correctness"].items():
        share = _percent(scores["rate"])
        print(f"Correctness {group}: {scores['passed']}/{scores['scored']} ({share})")
    check = summary["regression"]
    print(
        f"Regression: searched {check['searched']}/{check['completed']} "
        f"({_percent(check['over_search_rate'])}) "
        f"{', '.join(check['searched_items'])}"
    )
    wrong = [
        run
        for run in [*runs, *regression]
        if run["decision_correct"] is False or run["outcome_correct"] is False
    ]
    print(f"\nWrong runs: {len(wrong)}")
    for run in wrong:
        print(
            f"  {run['item_id']}#{run['repeat']}: searched={run['searched']} "
            f"source={run['answer_source']} refusal={run['refusal_reason']} "
            f"queries={run['web_queries']}"
        )


async def _run(args: argparse.Namespace) -> None:
    base = get_settings()
    if base.tavily_key is None or not base.web_search_enabled:
        raise SystemExit("Web search must be enabled with TAVILY_API_KEY set in .env.")
    # Local bge-m3 embeddings, and no fallback model, so a Groq 429 is retried, not rerouted.
    settings = base.model_copy(update={"embed_provider": "ollama", "fallback_provider": "none"})
    items: list[WebGoldenItem] = json.loads(WEB_GOLDEN_SET.read_text(encoding="utf-8"))
    regression_items = _regression_items()
    files = sorted(
        path
        for path in (ROOT / "corpus").rglob("*")
        if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS
    )
    corpus_digest = _digest(
        [
            [str(path.relative_to(ROOT)), hashlib.sha256(path.read_bytes()).hexdigest()]
            for path in files
        ]
    )
    signature = _signature(settings, corpus_digest)
    cache = ResultCache(CACHE_PATH, enabled=not args.no_cache)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S_%fZ")
    detail_path = RESULTS_DIR / f"web_routing_{timestamp}.json"
    embedder = EmbeddingClient(settings)
    chat = ChatClient(settings)
    web = _RecordingWebSearch(settings)
    try:
        async with _exclusive_run():
            await init_db()
            await _clear_documents()
            try:
                index = await _index_corpus(files, embedder, settings)
                pacer = _Pacer(_QUESTION_PAUSE_SECONDS)
                async with JudgeClient(settings) as judge:
                    runs = await _run_items(
                        items,
                        args.repeats,
                        "routing",
                        (embedder, chat, web, judge),
                        settings,
                        cache,
                        signature,
                        pacer,
                    )
                    regression = await _run_items(
                        regression_items,
                        1,
                        "regression",
                        (embedder, chat, web, None),
                        settings,
                        cache,
                        signature,
                        pacer,
                    )
            finally:
                await _clear_documents()
                logger.info("Removed documents owned by %s.", OWNER)
        summary = summarize(runs, regression)
        setup = {
            "timestamp": timestamp,
            "repeats": args.repeats,
            "answer_model": settings.llm_model,
            "judge_model": settings.judge_model,
            "embedding": {"provider": settings.embed_provider, "model": settings.embed_model},
            "retrieval": {
                "chunk_strategy": settings.chunk_strategy,
                "retrieval_mode": settings.retrieval_mode,
                "top_k": settings.top_k,
            },
            "web_search": {
                "provider": "tavily",
                "search_depth": settings.tavily_search_depth,
                "max_results": settings.tavily_max_results,
                "max_searches_per_question": settings.max_web_searches_per_question,
            },
            "question_pause_seconds": _QUESTION_PAUSE_SECONDS,
            "index": index,
        }
        write_json(
            detail_path,
            {**setup, "summary": summary, "runs": runs, "regression_runs": regression},
        )
        write_json(SUMMARY_PATH, {**setup, "detail_file": detail_path.name, "summary": summary})
        _show_summary(summary, runs, regression)
        print(f"\nSaved {detail_path.relative_to(ROOT)} and {SUMMARY_PATH.relative_to(ROOT)}")
    finally:
        await web.aclose()
        await chat.aclose()
        await embedder.aclose()
        await engine.dispose()


def main() -> None:
    """Read CLI options and run the routing evaluation."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repeats", type=int, default=3, help="Times each routing item is asked (default 3)."
    )
    parser.add_argument(
        "--no-cache", action="store_true", help="Avoid reading or writing cached results."
    )
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be at least 1")
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    logger.setLevel(logging.INFO)
    logging.getLogger("evals.judge").setLevel(logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(_run(args))


if __name__ == "__main__":
    main()
