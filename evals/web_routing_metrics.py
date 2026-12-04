"""Score the agent's web search routing: search decisions, outcomes, consistency, and latency.

A run record is one answer from the real graph, flattened to JSON. The scoring functions read
these keys: item_id, expected_route, expected_search, searched, answer_source, refused,
refusal_reason, doc_citations ({"id", "filename"} for each valid document citation),
web_citations (the cited web sources), latency_ms, web_search_ms, and optionally error and
correctness. Runs with an error key are counted but left out of every rate.
"""

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from statistics import median, quantiles
from typing import Any, Literal, TypedDict

from evals.judge import summarize_judgements
from evals.metrics import ExpectedSource

type Route = Literal["documents", "web", "none"]
type ExpectedSearch = bool | Literal["either"]
type RunRecord = Mapping[str, Any]
type Payload = dict[str, Any]

ROUTES: tuple[Route, ...] = ("documents", "web", "none")
ANSWER_SOURCES = ("documents", "web", "documents_and_web", "none")
WEB_ANSWER_SOURCES = frozenset({"web", "documents_and_web"})


class WebGoldenItem(TypedDict):
    """One routing question, the expected route and search decision, and its reference."""

    id: str
    question: str
    expected_route: Route
    expected_search: ExpectedSearch
    expected_sources: list[ExpectedSource]
    key_facts: list[str]
    reference_answer: str


class Rate(TypedDict):
    """A share of correct runs, with None when nothing was scored."""

    correct: int
    total: int
    rate: float | None


def decision_correct(expected_search: ExpectedSearch, searched: bool) -> bool:
    """Score whether the model's choice to search matched the item: "either" accepts both."""

    if expected_search == "either":
        return True
    if not isinstance(expected_search, bool):
        raise ValueError(f"Unknown expected_search value: {expected_search!r}")
    return searched == expected_search


def outcome_correct(item: WebGoldenItem, run: RunRecord) -> bool:
    """Score the final answer against the item's expected route.

    documents: answered from documents only, citing a passage from an expected file.
    web: answered from the web (documents may also be cited), citing a returned web result.
    none: refused as not_found, without any citation.
    """

    route = item["expected_route"]
    doc_citations = run["doc_citations"]
    web_citations = run["web_citations"]
    if route == "documents":
        files = {source["file"] for source in item["expected_sources"]}
        return (
            not run["refused"]
            and run["answer_source"] == "documents"
            and any(citation["filename"] in files for citation in doc_citations)
        )
    if route == "web":
        return (
            not run["refused"]
            and run["answer_source"] in WEB_ANSWER_SOURCES
            and bool(web_citations)
        )
    if route == "none":
        return (
            run["refused"]
            and run["refusal_reason"] == "not_found"
            and not doc_citations
            and not web_citations
        )
    raise ValueError(f"Unknown expected_route value: {route!r}")


def score_run(item: WebGoldenItem, repeat: int, answer: Mapping[str, Any]) -> Payload:
    """Join an item with one graph answer and add the decision and outcome scores."""

    run: Payload = {
        "item_id": item["id"],
        "expected_route": item["expected_route"],
        "expected_search": item["expected_search"],
        "repeat": repeat,
        **answer,
    }
    if "error" in answer:
        run["decision_correct"] = None
        run["outcome_correct"] = None
    else:
        run["decision_correct"] = decision_correct(item["expected_search"], answer["searched"])
        run["outcome_correct"] = outcome_correct(item, run)
    return run


def rate(flags: Iterable[bool]) -> Rate:
    """Count true values and their share."""

    values = list(flags)
    correct = sum(values)
    return {
        "correct": correct,
        "total": len(values),
        "rate": correct / len(values) if values else None,
    }


def percentile(values: Sequence[float], percent: int) -> float | None:
    """Return an inclusive percentile, the only value for one sample, or None for none."""

    if not values:
        return None
    if len(values) == 1:
        return float(values[0])
    return quantiles(values, n=100, method="inclusive")[percent - 1]


def _rounded(value: float | None) -> float | None:
    return None if value is None else round(value, 2)


def _latency_group(values: Sequence[float]) -> Payload:
    return {
        "runs": len(values),
        "median_ms": _rounded(median(values)) if values else None,
        "p95_ms": _rounded(percentile(values, 95)),
    }


def latency_summary(runs: Sequence[RunRecord]) -> Payload:
    """Compare total latency of runs that searched with runs that did not.

    The extra latency is the median with a search minus the median without one.
    """

    completed = [run for run in runs if "error" not in run and run.get("latency_ms") is not None]
    without = [run["latency_ms"] for run in completed if not run["searched"]]
    with_search = [run["latency_ms"] for run in completed if run["searched"]]
    search_times = [run["web_search_ms"] for run in completed if run["searched"]]
    extra = median(with_search) - median(without) if without and with_search else None
    return {
        "no_search": _latency_group(without),
        "search": _latency_group(with_search),
        "extra_median_ms": _rounded(extra),
        "median_web_search_ms": _rounded(median(search_times)) if search_times else None,
    }


def consistency(runs: Sequence[RunRecord]) -> Payload:
    """Share of items whose completed repeats all made the same search decision."""

    decisions: dict[str, set[bool]] = defaultdict(set)
    for run in runs:
        if "error" not in run:
            decisions[run["item_id"]].add(run["searched"])
    mixed = sorted(item_id for item_id, seen in decisions.items() if len(seen) > 1)
    consistent = len(decisions) - len(mixed)
    return {
        "consistent_items": consistent,
        "items": len(decisions),
        "rate": consistent / len(decisions) if decisions else None,
        "inconsistent_items": mixed,
    }


def confusion(runs: Sequence[RunRecord]) -> dict[str, dict[str, int]]:
    """Count actual answer sources for each expected route, with failed runs as "error"."""

    table = {route: dict.fromkeys((*ANSWER_SOURCES, "error"), 0) for route in ROUTES}
    for run in runs:
        actual = "error" if "error" in run else run["answer_source"]
        table[run["expected_route"]][actual] += 1
    return table


def _by_route(runs: Sequence[RunRecord], key: str) -> Payload:
    completed = [run for run in runs if "error" not in run]
    return {
        "overall": rate(run[key] for run in completed),
        **{
            route: rate(run[key] for run in completed if run["expected_route"] == route)
            for route in ROUTES
        },
    }


def _correctness(runs: Sequence[RunRecord], routes: Iterable[Route]) -> Payload:
    return summarize_judgements(
        [
            run["correctness"]
            for run in runs
            if run["expected_route"] in routes and "correctness" in run
        ]
    )


def regression_summary(runs: Sequence[RunRecord]) -> Payload:
    """Report how often the agent searched the web for questions the documents answer."""

    completed = [run for run in runs if "error" not in run]
    searched = [run["item_id"] for run in completed if run["searched"]]
    return {
        "runs": len(runs),
        "completed": len(completed),
        "errors": len(runs) - len(completed),
        "searched": len(searched),
        "over_search_rate": len(searched) / len(completed) if completed else None,
        "searched_items": searched,
        "outcome_accuracy": rate(run["outcome_correct"] for run in completed),
        "answer_sources": dict(Counter(run["answer_source"] for run in completed)),
    }


def summarize(runs: Sequence[RunRecord], regression: Sequence[RunRecord]) -> Payload:
    """Aggregate routing, outcome, consistency, latency, correctness, and the regression check."""

    completed = [run for run in runs if "error" not in run]
    return {
        "runs": len(runs),
        "completed": len(completed),
        "errors": len(runs) - len(completed),
        "routing_accuracy": _by_route(runs, "decision_correct"),
        "outcome_accuracy": _by_route(runs, "outcome_correct"),
        "search_rate": {
            route: rate(run["searched"] for run in completed if run["expected_route"] == route)
            for route in ROUTES
        },
        "confusion": confusion(runs),
        "consistency": consistency(runs),
        "latency": latency_summary(runs),
        "correctness": {
            "documents_and_web": _correctness(runs, ("documents", "web")),
            "documents": _correctness(runs, ("documents",)),
            "web": _correctness(runs, ("web",)),
        },
        "tool_calls": sum(run.get("tool_calls", 0) for run in completed),
        "prompt_tokens": sum(run.get("prompt_tokens", 0) for run in completed),
        "completion_tokens": sum(run.get("completion_tokens", 0) for run in completed),
        "regression": regression_summary(regression),
    }
