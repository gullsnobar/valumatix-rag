"""Run guarded, agentic question answering as an async LangGraph workflow.

Per the assignment, routing is the language model's decision, made through tool calling: the
model reads the retrieved passages and either answers from them or calls the web_search tool.
No similarity threshold, keyword list, or document count decides whether to search or refuse.
"""

from collections.abc import Awaitable, Callable
from functools import lru_cache, wraps
from time import perf_counter
from typing import Literal, TypedDict, cast

from langchain_core.runnables import RunnableConfig
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.generation import (
    REFUSAL_MESSAGES,
    build_messages,
    format_web_results,
    is_not_found,
    tool_error,
)
from app.guardrails import (
    answer_source,
    check_answer,
    check_injection_model,
    check_question,
    validate_citations,
)
from app.llm_client import WEB_SEARCH_TOOL, ChatClient, EmbeddingClient, Message, ToolCall
from app.retrieval import RetrievedChunk, retrieve
from app.schemas import AnswerSource
from app.web_search import WebResult, WebSearchClient, WebSearchError, WebSearchOutcome


class State(TypedDict, total=False):
    """Carry the question, evidence, model conversation, and answer through the graph."""

    question: str
    owner_id: str
    top_k: int | None
    chunks: list[RetrievedChunk]
    messages: list[Message]
    pending_calls: list[ToolCall]
    tool_calls: int
    web_outcomes: list[WebSearchOutcome]
    web_results: list[WebResult]
    answer: str
    citations: list[str]
    answer_source: AnswerSource
    refused: bool
    refusal_reason: str | None
    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    timings_ms: dict[str, float]


class _Dependencies(TypedDict):
    session: AsyncSession
    embedder: EmbeddingClient
    chat_client: ChatClient
    web_search: WebSearchClient | None
    settings: Settings


_Node = Callable[[State, RunnableConfig], Awaitable[State]]


def _dependencies(config: RunnableConfig) -> _Dependencies:
    return cast(_Dependencies, config["configurable"])


def _stage(name: str) -> None:
    get_stream_writer()({"type": "stage", "stage": name})


def _timed(*, announce: bool = True) -> Callable[[_Node], _Node]:
    """Time a node, adding up repeated runs, and announce it as a stage unless told not to."""

    def decorate(node: _Node) -> _Node:
        @wraps(node)
        async def run(state: State, config: RunnableConfig) -> State:
            name = node.__name__.removeprefix("_")
            if announce:
                _stage(name)
            timings = state.get("timings_ms")
            if timings is None:
                timings = {}
            started = perf_counter()
            try:
                updates = await node(state, config)
            finally:
                elapsed = (perf_counter() - started) * 1000
                timings[name] = round(timings.get(name, 0.0) + elapsed, 2)
            return {**updates, "timings_ms": timings}

        return run

    return decorate


@_timed()
async def _guard_input(state: State, config: RunnableConfig) -> State:
    deps = _dependencies(config)
    result = check_question(state["question"], deps["settings"])
    if not result.ok:
        return {"refusal_reason": result.reason}
    if await check_injection_model(state["question"], deps["chat_client"]):
        return {"refusal_reason": "prompt_injection"}
    return {}


@_timed()
async def _retrieve(state: State, config: RunnableConfig) -> State:
    # Always runs, even for an owner with no documents: retrieval then returns no passages.
    # Routing is the LLM's decision via tool calling, per the assignment, so neither the
    # document count nor a similarity threshold refuses or reroutes the question here.
    deps = _dependencies(config)
    chunks = await retrieve(
        deps["session"],
        state["owner_id"],
        state["question"],
        deps["embedder"],
        deps["settings"],
        state.get("top_k"),
    )
    return {"chunks": chunks}


def _web_search_offered(deps: _Dependencies) -> bool:
    web = deps["web_search"]
    return web is not None and web.available and deps["settings"].max_web_searches_per_question > 0


@_timed(announce=False)
async def _agent(state: State, config: RunnableConfig) -> State:
    """Let the model answer from the passages or call web_search: the decision is the model's."""

    deps = _dependencies(config)
    settings = deps["settings"]
    searchable = _web_search_offered(deps)
    used = state.get("tool_calls", 0)
    # The cap is a safety limit on the tool loop, not a routing rule. While it is not reached the
    # model chooses freely (tool_choice "auto"); afterwards it must answer (tool_choice "none").
    offered = searchable and used < settings.max_web_searches_per_question
    messages = state.get("messages") or build_messages(
        state["question"], state["chunks"], web_search=searchable
    )
    _stage("agent_decide" if offered and not state.get("web_outcomes") else "writing")
    # After the cap the definition stays in the request, so the earlier tool calls in the
    # conversation remain valid. Without web search no tool is sent at all.
    result = await deps["chat_client"].complete_with_tools(
        messages, [WEB_SEARCH_TOOL] if searchable else [], "auto" if offered else "none"
    )
    calls = result.tool_calls if offered else []
    reply: Message = {"role": "assistant", "content": result.text}
    if calls:
        reply["tool_calls"] = [call.wire() for call in calls]
    updates: State = {
        "messages": [*messages, reply],
        "pending_calls": calls,
        "tool_calls": used + len(result.tool_calls),
        "provider": result.provider,
        "model": result.model,
        "prompt_tokens": state.get("prompt_tokens", 0) + result.prompt_tokens,
        "completion_tokens": state.get("completion_tokens", 0) + result.completion_tokens,
    }
    if not calls:
        updates["answer"] = result.text.strip()
    return updates


async def _run_search(
    web: WebSearchClient, query: str, earlier: list[WebResult]
) -> WebSearchOutcome:
    started = perf_counter()
    try:
        return await web.search(
            query, start=len(earlier) + 1, exclude=[result.url for result in earlier]
        )
    except WebSearchError as exc:
        latency_ms = round((perf_counter() - started) * 1000, 2)
        return WebSearchOutcome(query, [], latency_ms, exc.reason)


@_timed()
async def _web_search(state: State, config: RunnableConfig) -> State:
    """Run each web_search call the model made and return the results as tool messages."""

    deps = _dependencies(config)
    web = cast(WebSearchClient, deps["web_search"])
    limit = deps["settings"].max_web_searches_per_question
    pending = state["pending_calls"]
    earlier_calls = state.get("tool_calls", 0) - len(pending)
    outcomes = list(state.get("web_outcomes", []))
    results = list(state.get("web_results", []))
    messages = list(state["messages"])
    for position, call in enumerate(pending):
        if call.error is not None:
            content = tool_error(call.error)
        elif earlier_calls + position >= limit:
            content = tool_error("The web search limit for this question was reached.")
        else:
            outcome = await _run_search(web, str(call.arguments["query"]), results)
            outcomes.append(outcome)
            results.extend(outcome.results)
            content = format_web_results(outcome)
        messages.append({"role": "tool", "tool_call_id": call.id, "content": content})
    return {
        "messages": messages,
        "pending_calls": [],
        "web_outcomes": outcomes,
        "web_results": results,
    }


@_timed()
async def _validate_output(state: State, config: RunnableConfig) -> State:
    answer = state.get("answer", "")
    result = check_answer(answer)
    if not result.ok:
        return {"refusal_reason": result.reason}
    if is_not_found(answer):
        return {"refusal_reason": "not_found"}
    web_ids = [item.id for item in state.get("web_results", [])]
    clean, valid_ids, _ = validate_citations(answer, state.get("chunks", []), web_ids)
    if not valid_ids:
        return {"refusal_reason": "ungrounded"}
    return {"answer": clean, "citations": valid_ids, "answer_source": answer_source(valid_ids)}


@_timed()
async def _refuse(state: State, config: RunnableConfig) -> State:
    reason = state.get("refusal_reason") or "ungrounded"
    return {
        "refused": True,
        "answer": REFUSAL_MESSAGES[reason],
        "citations": [],
        "answer_source": "none",
    }


def _continue_or_refuse(state: State) -> Literal["continue", "refuse"]:
    return "refuse" if state.get("refusal_reason") else "continue"


def _after_agent(state: State) -> Literal["web_search", "answer"]:
    # Reads the model's own decision: did its last message call the web_search tool? This edge
    # applies no rule of its own.
    return "web_search" if state.get("pending_calls") else "answer"


@lru_cache
def build_graph() -> CompiledStateGraph:
    """Compile and cache the stateless question-answering workflow."""

    graph = StateGraph(State)
    graph.add_node("guard_input", _guard_input)
    graph.add_node("retrieve", _retrieve)
    graph.add_node("agent", _agent)
    graph.add_node("web_search", _web_search)
    graph.add_node("validate_output", _validate_output)
    graph.add_node("refuse", _refuse)
    graph.add_edge(START, "guard_input")
    graph.add_conditional_edges(
        "guard_input", _continue_or_refuse, {"continue": "retrieve", "refuse": "refuse"}
    )
    graph.add_edge("retrieve", "agent")
    graph.add_conditional_edges(
        "agent", _after_agent, {"web_search": "web_search", "answer": "validate_output"}
    )
    graph.add_edge("web_search", "agent")
    graph.add_conditional_edges(
        "validate_output", _continue_or_refuse, {"continue": END, "refuse": "refuse"}
    )
    graph.add_edge("refuse", END)
    return graph.compile()


def draw_graph_mermaid() -> str:
    """Return a Mermaid representation of the compiled workflow."""

    return build_graph().get_graph().draw_mermaid()
