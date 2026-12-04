"""Define Pydantic request and response models for the service API."""

import re
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, field_validator

from app.config import get_settings

_DOCUMENT_EXAMPLE = {
    "id": "c034638b-64db-4c5d-8298-c10192d4772b",
    "filename": "expense_policy.pdf",
    "file_type": "pdf",
    "size_bytes": 42000,
    "num_chunks": 2,
    "warnings": [],
    "created_at": "2026-11-25T12:00:00Z",
}
_ERROR_EXAMPLE = {
    "code": "document_not_found",
    "message": "Document not found.",
    "request_id": "518c9510-a3cf-4493-9260-92637bf6ff89",
}
ServiceStatus = Literal["ok", "unavailable"]
# Jina is not called by health checks, so only whether its key is set can be reported.
EmbeddingStatus = Literal["ok", "unavailable", "configured", "missing_key"]
# Tavily is not called by health checks either: "ok" means enabled with a key set.
WebSearchHealth = Literal["ok", "missing_key", "disabled"]
# Where a validated answer came from, judged by the kinds of citation it kept.
AnswerSource = Literal["documents", "web", "documents_and_web", "none"]
_EMAIL_ATOM = r"[a-z0-9!#$%&'*+/=?^_\x60{|}~-]+"
_DOMAIN_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_EMAIL_ADDRESS = re.compile(
    rf"{_EMAIL_ATOM}(?:\.{_EMAIL_ATOM})*@(?:{_DOMAIN_LABEL}\.)+{_DOMAIN_LABEL}"
)
MIN_PASSWORD_CHARS = 8
MAX_PASSWORD_CHARS = 128
# bcrypt ignores everything after 72 bytes, so longer passwords are refused, not truncated.
MAX_PASSWORD_BYTES = 72


_PASSWORD_SCHEMA = {"minLength": MIN_PASSWORD_CHARS, "maxLength": MAX_PASSWORD_CHARS}


def _normalize_email(value: object) -> object:
    return value.strip().lower() if isinstance(value, str) else value


def _check_password_length(password: SecretStr) -> SecretStr:
    if len(password.get_secret_value()) > MAX_PASSWORD_CHARS:
        raise ValueError(f"Password must be at most {MAX_PASSWORD_CHARS} characters.")
    return password


class SignupRequest(BaseModel):
    """Accept a normalized email and a password suitable for bcrypt."""

    email: str = Field(max_length=254, json_schema_extra={"format": "email"})
    # Lengths are checked in the validator below, so the error messages can be written plainly.
    password: SecretStr = Field(json_schema_extra=_PASSWORD_SCHEMA)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: object) -> object:
        """Trim and lowercase a string email before validation."""

        return _normalize_email(value)

    @field_validator("email")
    @classmethod
    def validate_email(cls, email: str) -> str:
        """Reject malformed email addresses without an additional package."""

        if not _EMAIL_ADDRESS.fullmatch(email) or len(email.partition("@")[0]) > 64:
            raise ValueError("Enter a valid email address.")
        return email

    @field_validator("password")
    @classmethod
    def validate_password_bytes(cls, password: SecretStr) -> SecretStr:
        """Check the length, and prevent silent truncation at bcrypt's UTF-8 byte limit."""

        if len(password.get_secret_value()) < MIN_PASSWORD_CHARS:
            raise ValueError(f"Password must be at least {MIN_PASSWORD_CHARS} characters.")
        _check_password_length(password)
        if len(password.get_secret_value().encode("utf-8")) > MAX_PASSWORD_BYTES:
            raise ValueError(
                f"Password is too long: it must be at most {MAX_PASSWORD_BYTES} bytes in UTF-8. "
                "Accented letters and symbols count as 2 to 4 bytes each."
            )
        return password


class LoginRequest(BaseModel):
    """Accept credentials for a login attempt, normalizing the email like signup does."""

    email: str = Field(max_length=254)
    password: SecretStr = Field(json_schema_extra={"maxLength": MAX_PASSWORD_CHARS})

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: object) -> object:
        """Trim and lowercase a string email before lookup."""

        return _normalize_email(value)

    @field_validator("password")
    @classmethod
    def validate_password_length(cls, password: SecretStr) -> SecretStr:
        """Bound the input before it reaches bcrypt."""

        return _check_password_length(password)


class UserOut(BaseModel):
    """Expose an account's identity without credential material."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str


class AuthResponse(BaseModel):
    """Return a bearer token and the corresponding account."""

    access_token: str = Field(repr=False)
    token_type: Literal["bearer"] = "bearer"
    user: UserOut


class DocumentOut(BaseModel):
    """Describe an ingested document without exposing private storage fields."""

    model_config = ConfigDict(
        from_attributes=True, json_schema_extra={"examples": [_DOCUMENT_EXAMPLE]}
    )

    id: UUID = Field(description="Unique document identifier.")
    filename: str = Field(description="Sanitized name of the uploaded file.")
    file_type: str = Field(description="Lowercase filename extension without the dot.")
    size_bytes: int = Field(description="Original upload size in bytes.")
    num_chunks: int = Field(description="Number of stored text chunks.")
    warnings: list[str] = Field(description="Warnings produced during text extraction.")
    created_at: datetime = Field(description="Timestamp at which the document was stored.")


class DocumentListOut(BaseModel):
    """List documents owned by the current caller."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"documents": [_DOCUMENT_EXAMPLE], "total": 1}]}
    )

    documents: list[DocumentOut] = Field(description="Documents ordered newest first.")
    total: int = Field(description="Total number of documents in the list.")


class RejectedSampleOut(BaseModel):
    """Describe why a sample document could not be added."""

    filename: str
    code: str
    message: str


class SampleDocumentsOut(BaseModel):
    """Summarize sample ingestion for the current owner."""

    added: int = Field(ge=0)
    skipped_duplicates: int = Field(ge=0)
    rejected: list[RejectedSampleOut]


class ErrorBody(BaseModel):
    """Describe an API error and its correlation ID."""

    model_config = ConfigDict(json_schema_extra={"examples": [_ERROR_EXAMPLE]})

    code: str = Field(description="Stable machine-readable error code.")
    message: str = Field(description="Human-readable error message.")
    request_id: str = Field(description="ID shared with the X-Request-ID response header.")


class ErrorResponse(BaseModel):
    """Wrap an API error in a consistent response envelope."""

    model_config = ConfigDict(json_schema_extra={"examples": [{"error": _ERROR_EXAMPLE}]})

    error: ErrorBody = Field(description="Details of the request failure.")


class HealthOut(BaseModel):
    """Report overall readiness and the status of each dependency."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "status": "ok",
                    "database": "ok",
                    "embedding_provider": "ollama",
                    "embedding_service": "ok",
                    "web_search": "ok",
                },
                {
                    "status": "ok",
                    "database": "ok",
                    "embedding_provider": "jina",
                    "embedding_service": "configured",
                    "web_search": "missing_key",
                },
                {
                    "status": "unavailable",
                    "database": "ok",
                    "embedding_provider": "ollama",
                    "embedding_service": "unavailable",
                    "web_search": "disabled",
                },
            ]
        }
    )

    status: ServiceStatus = Field(description="Overall readiness.")
    database: ServiceStatus = Field(description="Result of the PostgreSQL connection check.")
    embedding_provider: Literal["ollama", "jina"] = Field(
        description="Embedding provider selected by EMBED_PROVIDER."
    )
    embedding_service: EmbeddingStatus = Field(
        description=(
            "Ollama reachability (ok or unavailable), or whether the Jina API key is set "
            "(configured or missing_key). Jina is not called, so no tokens are spent."
        )
    )
    web_search: WebSearchHealth = Field(
        description=(
            "Whether the web_search tool can be offered to the model: ok (enabled and "
            "TAVILY_API_KEY set), missing_key, or disabled. Tavily is not called. Web search is "
            "optional, so it does not change the overall status."
        )
    )


class LimitsOut(BaseModel):
    """Expose limits that clients check before sending a request."""

    max_upload_mb: int = Field(description="Largest accepted upload, in 1,024 × 1,024-byte units.")


class AskRequest(BaseModel):
    """Accept a single question and an optional retrieval limit."""

    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = Field(
        description=(
            "Question to answer from the current owner's documents, or from the web when the "
            "model decides the documents do not contain the answer."
        ),
        examples=["How many annual leave days do employees get?"],
    )
    top_k: int | None = Field(default=None, ge=1, le=10, description="Maximum sources to retrieve.")

    @field_validator("question")
    @classmethod
    def validate_question_length(cls, question: str) -> str:
        """Enforce the configured maximum question length."""

        maximum = get_settings().max_question_chars
        if len(question) > maximum:
            raise ValueError(f"Question must be at most {maximum} characters.")
        return question


class CitationOut(BaseModel):
    """Identify a source cited in the validated answer."""

    id: str = Field(description="Citation marker without brackets.", examples=["C1"])
    chunk_id: UUID
    document_id: UUID
    filename: str
    page: int | None
    section: str | None


class RetrievedChunkOut(BaseModel):
    """Expose a retrieved passage and the scores used to rank it."""

    citation_id: str
    chunk_id: UUID
    document_id: UUID
    filename: str
    page: int | None
    section: str | None
    text: str
    similarity: float = Field(description="Cosine similarity to the question.")
    keyword_rank: int | None
    rrf_score: float
    cited: bool


class WebSourceOut(BaseModel):
    """Expose a sanitised web search result and whether the answer cited it."""

    id: str = Field(description="Citation marker without brackets.", examples=["W1"])
    title: str
    url: str = Field(description="The result's http or https address.")
    domain: str
    snippet: str = Field(description="Cleaned page text, at most 800 characters.")
    cited: bool
    flagged: bool = Field(
        description="True when the result contained instructions aimed at the AI and its text "
        "was replaced."
    )


_LEAVE_SOURCE = {
    "chunk_id": "632b4876-32b3-4e1d-b826-3879b63ed92a",
    "document_id": "c034638b-64db-4c5d-8298-c10192d4772b",
    "filename": "leave_policy_v2_2026.pdf",
    "page": 1,
    "section": "Leave Entitlements",
}


class AskResponse(BaseModel):
    """Return the verified answer, evidence, provider, and timing information."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "answer": "Employees receive 21 working days of annual leave. [C1]",
                    "refused": False,
                    "refusal_reason": None,
                    "citations": [{"id": "C1", **_LEAVE_SOURCE}],
                    "chunks": [
                        {
                            "citation_id": "C1",
                            **_LEAVE_SOURCE,
                            "text": "Annual leave: 21 working days.",
                            "similarity": 0.7591,
                            "keyword_rank": 1,
                            "rrf_score": 0.0328,
                            "cited": True,
                        }
                    ],
                    "retrieved_count": 1,
                    "provider": "groq",
                    "model": "openai/gpt-oss-20b",
                    "timings_ms": {"retrieve": 140.3, "agent": 610.5},
                    "prompt_tokens": 715,
                    "completion_tokens": 18,
                    "request_id": "518c9510-a3cf-4493-9260-92637bf6ff89",
                    "answer_source": "documents",
                    "web_searched": False,
                    "web_queries": [],
                    "web_sources": [],
                    "web_search_ms": 0.0,
                    "tool_calls": 0,
                    "low_match": False,
                }
            ]
        }
    )

    answer: str
    refused: bool
    refusal_reason: str | None
    citations: list[CitationOut]
    chunks: list[RetrievedChunkOut]
    retrieved_count: int
    provider: str | None
    model: str | None
    timings_ms: dict[str, float]
    prompt_tokens: int
    completion_tokens: int
    request_id: str
    answer_source: AnswerSource = Field(
        description="documents, web, or documents_and_web from the kept citations; none if refused."
    )
    web_searched: bool = Field(description="True when the web_search tool actually ran.")
    web_queries: list[str] = Field(description="Queries the model chose, in order.")
    web_sources: list[WebSourceOut] = Field(description="Sanitised results of every search run.")
    web_search_ms: float = Field(description="Total time spent in web search requests.")
    tool_calls: int = Field(description="Number of tool calls the model made.")
    low_match: bool = Field(
        description=(
            "Informational: no retrieved passage reached MIN_SIMILARITY. It never routes or "
            "refuses; the model decides whether the passages answer the question."
        )
    )


class MetricsOut(BaseModel):
    """Summarize question-answering activity for the owner."""

    total_requests: int
    error_rate: float = Field(description="Fraction of requests that failed.")
    refusal_rate: float = Field(description="Fraction of requests refused by the workflow.")
    p50_latency_ms: float
    p95_latency_ms: float
    avg_latency_ms: float
    total_prompt_tokens: int
    total_completion_tokens: int
    estimated_cost_usd: float
    provider_counts: dict[str, int]
    web_search_rate: float = Field(
        description="Fraction of requests in which the web was searched."
    )
    avg_web_search_ms: float = Field(
        description="Average web search time over the requests that searched."
    )
    window: str


class RecentMetricOut(BaseModel):
    """Expose one telemetry record without including internal identifiers."""

    model_config = ConfigDict(from_attributes=True)

    created_at: datetime
    latency_ms: float
    provider: str | None
    refused: bool
    refusal_reason: str | None
