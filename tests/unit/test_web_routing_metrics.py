"""Scoring rules for the agentic web search routing evaluation."""

from typing import Any

import pytest

from evals.run_web import rate_limit_delay
from evals.web_routing_metrics import (
    WebGoldenItem,
    confusion,
    consistency,
    decision_correct,
    latency_summary,
    outcome_correct,
    percentile,
    score_run,
    summarize,
)


def _item(route: str, expected_search: Any, files: tuple[str, ...] = ()) -> WebGoldenItem:
    return {
        "id": f"{route}-item",
        "question": "A question",
        "expected_route": route,
        "expected_search": expected_search,
        "expected_sources": [{"file": name, "evidence": ["x"]} for name in files],
        "key_facts": [],
        "reference_answer": "",
    }


DOCUMENTS = _item("documents", False, ("travel_policy.md",))
WEB = _item("web", True)
NONE = _item("none", "either")


def _answer(**changes: Any) -> dict[str, Any]:
    answer = {
        "searched": False,
        "tool_calls": 0,
        "web_queries": [],
        "answer_source": "documents",
        "refused": False,
        "refusal_reason": None,
        "doc_citations": [{"id": "C1", "filename": "travel_policy.md"}],
        "web_citations": [],
        "latency_ms": 1000.0,
        "web_search_ms": 0.0,
    }
    return {**answer, **changes}


def _run(item_id: str, route: str, **changes: Any) -> dict[str, Any]:
    return {"item_id": item_id, "expected_route": route, **_answer(**changes)}


WEB_ANSWER = {
    "searched": True,
    "tool_calls": 1,
    "answer_source": "web",
    "doc_citations": [],
    "web_citations": [{"id": "W1", "domain": "example.org", "url": "https://example.org/"}],
}
NOT_FOUND = {
    "refused": True,
    "refusal_reason": "not_found",
    "answer_source": "none",
    "doc_citations": [],
}


@pytest.mark.parametrize(
    ("expected", "searched", "correct"),
    [
        (False, False, True),
        (False, True, False),
        (True, True, True),
        (True, False, False),
        ("either", True, True),
        ("either", False, True),
    ],
)
def test_search_decision(expected: Any, searched: bool, correct: bool) -> None:
    assert decision_correct(expected, searched) is correct


def test_unknown_expected_search_is_rejected() -> None:
    with pytest.raises(ValueError, match="expected_search"):
        decision_correct("maybe", True)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("changes", "correct"),
    [
        ({}, True),
        ({"doc_citations": [{"id": "C1", "filename": "leave_policy_v1_2024.docx"}]}, False),
        ({"answer_source": "documents_and_web"}, False),
        ({**NOT_FOUND}, False),
    ],
    ids=["expected file", "other file", "mixed with web", "refused"],
)
def test_documents_outcome(changes: dict[str, Any], correct: bool) -> None:
    assert outcome_correct(DOCUMENTS, _answer(**changes)) is correct


@pytest.mark.parametrize(
    ("changes", "correct"),
    [
        (WEB_ANSWER, True),
        ({**WEB_ANSWER, "answer_source": "documents_and_web"}, True),
        ({**WEB_ANSWER, "web_citations": []}, False),
        ({}, False),
        ({**WEB_ANSWER, **NOT_FOUND, "web_citations": []}, False),
    ],
    ids=["web", "documents and web", "no web citation", "documents only", "not found"],
)
def test_web_outcome(changes: dict[str, Any], correct: bool) -> None:
    assert outcome_correct(WEB, _answer(**changes)) is correct


@pytest.mark.parametrize(
    ("changes", "correct"),
    [
        (NOT_FOUND, True),
        ({**NOT_FOUND, "searched": True}, True),
        ({**NOT_FOUND, "refusal_reason": "ungrounded"}, False),
        ({**WEB_ANSWER}, False),
        ({**NOT_FOUND, "web_citations": [{"id": "W1"}]}, False),
    ],
    ids=["not found", "not found after a search", "ungrounded", "answered", "cites"],
)
def test_none_outcome(changes: dict[str, Any], correct: bool) -> None:
    assert outcome_correct(NONE, _answer(**changes)) is correct


def test_score_run_joins_item_and_scores() -> None:
    run = score_run(NONE, 2, _answer(**NOT_FOUND, searched=True))

    assert run["item_id"] == "none-item"
    assert run["repeat"] == 2
    assert run["decision_correct"] is True
    assert run["outcome_correct"] is True


def test_failed_run_is_not_scored() -> None:
    run = score_run(WEB, 1, {"error": "rate_limited", "rate_retries": 5})

    assert run["decision_correct"] is None
    assert run["outcome_correct"] is None


def test_percentile_edges() -> None:
    assert percentile([], 95) is None
    assert percentile([750.0], 95) == 750.0
    assert percentile([1000.0, 1200.0, 1400.0], 95) == pytest.approx(1380.0)


def test_latency_compares_medians_and_ignores_failed_runs() -> None:
    runs = [
        _run("a", "documents", latency_ms=1000.0),
        _run("a", "documents", latency_ms=1400.0),
        _run("b", "documents", latency_ms=1200.0),
        _run("c", "web", latency_ms=4000.0, searched=True, web_search_ms=3000.0),
        _run("c", "web", latency_ms=5000.0, searched=True, web_search_ms=3500.0),
        {"item_id": "c", "expected_route": "web", "error": "rate_limited"},
    ]

    latency = latency_summary(runs)

    assert latency["no_search"] == {"runs": 3, "median_ms": 1200.0, "p95_ms": 1380.0}
    assert latency["search"] == {"runs": 2, "median_ms": 4500.0, "p95_ms": 4950.0}
    assert latency["extra_median_ms"] == 3300.0
    assert latency["median_web_search_ms"] == 3250.0


def test_latency_without_searches_has_no_extra() -> None:
    latency = latency_summary([_run("a", "documents", latency_ms=900.0)])

    assert latency["search"] == {"runs": 0, "median_ms": None, "p95_ms": None}
    assert latency["extra_median_ms"] is None
    assert latency["median_web_search_ms"] is None


@pytest.mark.parametrize(
    ("retry_after", "attempt", "delay"),
    [(7.0, 1, 15.0), (7.0, 3, 45.0), (90.0, 2, 90.0), (0.0, 5, 75.0)],
)
def test_rate_limit_retries_wait_at_least_retry_after_and_back_off(
    retry_after: float, attempt: int, delay: float
) -> None:
    assert rate_limit_delay(retry_after, attempt) == delay


def test_consistency_counts_items_with_one_decision() -> None:
    runs = [
        *(_run("a", "web", searched=True) for _ in range(3)),
        _run("b", "none", searched=False),
        _run("b", "none", searched=True),
        _run("c", "documents"),
        _run("c", "documents"),
        {"item_id": "c", "expected_route": "documents", "error": "rate_limited"},
    ]

    assert consistency(runs) == {
        "consistent_items": 2,
        "items": 3,
        "rate": pytest.approx(2 / 3),
        "inconsistent_items": ["b"],
    }


def test_confusion_counts_answer_sources_and_errors() -> None:
    runs = [
        _run("a", "documents"),
        _run("b", "web", **WEB_ANSWER),
        _run("b", "web", answer_source="documents_and_web"),
        _run("c", "none", **NOT_FOUND),
        {"item_id": "c", "expected_route": "none", "error": "rate_limited"},
    ]

    table = confusion(runs)

    assert table["documents"]["documents"] == 1
    assert table["web"] == {
        "documents": 0,
        "web": 1,
        "documents_and_web": 1,
        "none": 0,
        "error": 0,
    }
    assert table["none"]["none"] == 1
    assert table["none"]["error"] == 1


def test_summary_scores_groups_and_regression() -> None:
    runs = [
        score_run(DOCUMENTS, 1, _answer()),
        score_run(DOCUMENTS, 2, _answer(**WEB_ANSWER)),
        score_run(WEB, 1, _answer(**WEB_ANSWER)),
        score_run(NONE, 1, _answer(**NOT_FOUND)),
        score_run(NONE, 2, _answer(**NOT_FOUND, searched=True)),
    ]
    runs[0]["correctness"] = {"score": 1, "reason": "ok"}
    runs[2]["correctness"] = {"score": 0, "reason": "missing fact"}
    regression = [
        score_run(DOCUMENTS, 1, _answer()),
        score_run(DOCUMENTS, 1, _answer(**WEB_ANSWER)),
    ]

    summary = summarize(runs, regression)

    assert summary["routing_accuracy"]["overall"]["rate"] == pytest.approx(4 / 5)
    assert summary["routing_accuracy"]["documents"]["correct"] == 1
    assert summary["routing_accuracy"]["none"]["rate"] == 1.0
    assert summary["outcome_accuracy"]["documents"]["rate"] == 0.5
    assert summary["search_rate"]["none"]["correct"] == 1
    assert summary["consistency"]["inconsistent_items"] == ["documents-item", "none-item"]
    assert summary["correctness"]["documents_and_web"]["passed"] == 1
    assert summary["correctness"]["documents_and_web"]["scored"] == 2
    assert summary["regression"]["over_search_rate"] == 0.5
    assert summary["regression"]["searched_items"] == ["documents-item"]
