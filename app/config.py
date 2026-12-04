"""Centralize application settings. Deployment secrets come from the environment or .env."""

import os
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Final, Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import uuid4

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PUBLIC_OWNER_ID: Final = "public"
# The placeholder from .env.example. It is public, so it can never sign tokens.
EXAMPLE_SIGNING_KEY: Final = "change_me_to_a_long_random_string"
MIN_SIGNING_KEY_CHARS: Final = 32
_LOCAL_HOSTS: Final = frozenset({"localhost", "127.0.0.1", "::1", "0.0.0.0"})
# The low-match level measured for jina-embeddings-v3; see EVAL.md.
_JINA_MIN_SIMILARITY: Final = 0.314
# libpq options that asyncpg rejects as unknown connection arguments.
_LIBPQ_ONLY_PARAMETERS: Final = frozenset({"sslmode", "channel_binding"})


def running_on_vercel() -> bool:
    """Report whether this process runs on Vercel, which sets VERCEL=1."""

    return os.environ.get("VERCEL") == "1"


@dataclass(frozen=True)
class DatabaseTarget:
    """Hold a SQLAlchemy asyncpg URL and the driver arguments it needs."""

    url: str = field(repr=False)
    connect_args: dict[str, object]


def _unique_statement_name() -> str:
    return f"__asyncpg_{uuid4()}__"


def parse_database_url(raw_url: str) -> DatabaseTarget:
    """Convert a libpq-style URL, such as Neon's, to the asyncpg form SQLAlchemy expects.

    asyncpg rejects sslmode and channel_binding, so they are removed and SSL is requested
    through connect_args instead. PgBouncer poolers (hosts containing "-pooler") do not
    keep prepared statements between transactions, so statement caching is disabled and
    each prepared statement receives a unique name.
    """

    parts = urlsplit(raw_url.strip())
    scheme = "postgresql+asyncpg" if parts.scheme in {"postgres", "postgresql"} else parts.scheme
    query = parse_qsl(parts.query, keep_blank_values=True)
    sslmode = next((value for key, value in query if key == "sslmode"), None)
    kept = [(key, value) for key, value in query if key not in _LIBPQ_ONLY_PARAMETERS]
    host = (parts.hostname or "").lower()
    connect_args: dict[str, object] = {}
    if host.endswith("neon.tech") or (sslmode is not None and sslmode != "disable"):
        connect_args["ssl"] = "require"
    if "-pooler" in host:
        connect_args["statement_cache_size"] = 0
        connect_args["prepared_statement_name_func"] = _unique_statement_name
    url = urlunsplit((scheme, parts.netloc, parts.path, urlencode(kept), parts.fragment))
    return DatabaseTarget(url, connect_args)


class Settings(BaseSettings):
    """Load and validate the service's environment-backed configuration."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    # Read by docker-compose for the local database. The service connects with DATABASE_URL.
    postgres_user: str | None = None
    postgres_password: str | None = Field(default=None, repr=False)
    postgres_db: str | None = None
    database_url: str = Field(repr=False)
    # Open a connection per request instead of pooling, for short-lived serverless instances.
    serverless: bool = False

    embed_provider: Literal["ollama", "jina"] = "ollama"
    ollama_base_url: str = "http://localhost:11434"
    embed_model: str = "bge-m3"
    jina_api_key: SecretStr | None = None
    jina_model: str = "jina-embeddings-v3"
    jina_base_url: str = "https://api.jina.ai/v1"
    embed_dimensions: int = 1024
    embedding_batch_size: int = Field(default=16, gt=0)
    fallback_provider: Literal["ollama", "groq", "none"] = "ollama"
    fallback_llm_model: str = "qwen2.5:3b"
    groq_fallback_model: str = "qwen/qwen3.8-27b"

    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_api_key: SecretStr
    llm_model: str = "openai/gpt-oss-20b"
    judge_model: str = "qwen/qwen3.8-27b"
    guard_model: str = "meta-llama/llama-prompt-guard-2-86m"
    llm_max_tokens: int = 400
    jwt_secret: SecretStr
    jwt_algorithm: Literal["HS256"] = "HS256"
    jwt_expire_minutes: int = Field(default=240, gt=0)

    chunk_strategy: Literal["fixed", "structure"] = "structure"
    chunk_size_words: int = 120
    chunk_overlap_words: int = 25
    chunk_max_words: int = 200
    top_k: int = 4
    retrieval_mode: Literal["dense", "hybrid"] = "hybrid"
    candidate_k: int = Field(default=20, gt=0)
    rrf_k: int = Field(default=60, ge=0)
    # Informational only: answers whose best passage scores below this are flagged "low match" in
    # the UI. It never refuses or routes a question; the model decides that through tool calling.
    min_similarity: float = Field(default=0.45, ge=-1, le=1)
    max_question_chars: int = Field(default=1000, gt=0)
    llm_temperature: float = 0.1

    # Agentic web search through Tavily. Without a key the tool is not offered to the model.
    web_search_enabled: bool = True
    tavily_api_key: SecretStr | None = None
    tavily_base_url: str = "https://api.tavily.com"
    tavily_max_results: int = Field(default=5, ge=1, le=20)
    tavily_search_depth: Literal["basic", "advanced"] = "basic"
    # The time budget for one search, including retries.
    web_search_timeout_seconds: float = Field(default=15.0, gt=0)
    # A safety cap on the tool loop, not a routing rule: the model still decides whether to
    # search. Once the cap is reached, the tool is no longer offered for that question.
    max_web_searches_per_question: int = Field(default=2, ge=0)
    rate_limit_ask: str = "20/minute"
    rate_limit_upload: str = "30/minute"
    rate_limit_login: str = "10/minute"
    # Samples spend embedding tokens, so they are throttled per client.
    rate_limit_samples: str = "3/minute;10/hour"
    # Abuse limits for the public demo. The rate limits above and the signup limit are kept in
    # memory per serverless instance. The document and daily question limits are counted in the
    # database, so they hold across instances.
    max_documents_per_user: int = Field(default=50, gt=0)
    max_asks_per_user_per_day: int = Field(default=100, gt=0)
    # Each signup runs bcrypt, so account creation is limited per client address.
    max_signups_per_ip_per_hour: int = Field(default=5, gt=0)
    # Parsing runs in a worker thread. A file that takes longer is rejected.
    extraction_timeout_seconds: float = Field(default=60.0, gt=0)
    # Vercel overwrites X-Forwarded-For with the caller's address, so trust it only there.
    trust_forwarded_for: bool = Field(default_factory=running_on_vercel)
    # Groq free tier. Set actual prices for paid tiers.
    cost_per_million_input_tokens: float = Field(default=0.0, ge=0)
    cost_per_million_output_tokens: float = Field(default=0.0, ge=0)
    max_upload_mb: int = 10
    http_timeout_seconds: float = 30.0
    http_max_retries: int = 3
    database_timeout_seconds: float = Field(default=30.0, gt=0)
    # Comma-separated browser origins, for example the local and deployed frontends.
    cors_origins: str = "http://localhost:5173"

    @field_validator("jwt_secret")
    @classmethod
    def reject_weak_signing_key(cls, key: SecretStr) -> SecretStr:
        """Refuse to start with a short or public signing key. The value is never echoed."""

        value = key.get_secret_value()
        if value.strip() == EXAMPLE_SIGNING_KEY or len(value) < MIN_SIGNING_KEY_CHARS:
            raise ValueError(
                f"JWT_SECRET must be a private random value of at least {MIN_SIGNING_KEY_CHARS} "
                "characters, not the example from .env.example."
            )
        return key

    @property
    def signup_rate_limit(self) -> str:
        """Return the slowapi rule for MAX_SIGNUPS_PER_IP_PER_HOUR."""

        return f"{self.max_signups_per_ip_per_hour}/hour"

    @property
    def tavily_key(self) -> str | None:
        """Return the Tavily API key, or None when it is unset or blank."""

        if self.tavily_api_key is None:
            return None
        return self.tavily_api_key.get_secret_value().strip() or None

    @property
    def max_upload_bytes(self) -> int:
        """Return the configured upload limit in bytes."""

        return self.max_upload_mb * 1024 * 1024

    @property
    def cors_origin_list(self) -> list[str]:
        """Split the configured origins, ignoring blanks, trailing slashes, and wildcards.

        Only exact http(s) origins are allowed. A "*" entry is dropped, so a typo cannot open
        the API to every website.
        """

        origins = (origin.strip().rstrip("/") for origin in self.cors_origins.split(","))
        return [
            origin
            for origin in origins
            if origin.startswith(("https://", "http://")) and "*" not in origin
        ]

    @property
    def database(self) -> DatabaseTarget:
        """Return the normalized database URL and its driver arguments."""

        return parse_database_url(self.database_url)


def deployment_problems(settings: Settings) -> list[str]:
    """List settings that cannot work on Vercel, such as values copied from a local .env."""

    if not running_on_vercel():
        return []
    problems = []
    database_host = (urlsplit(settings.database.url).hostname or "").lower()
    if database_host in _LOCAL_HOSTS:
        problems.append(
            f"DATABASE_URL points to {database_host}, which a Vercel function cannot reach. "
            "Set it to the Neon connection string."
        )
    if settings.embed_provider == "ollama":
        problems.append(
            "EMBED_PROVIDER is ollama, which cannot run on Vercel. Set EMBED_PROVIDER=jina."
        )
    if settings.embed_provider == "jina" and settings.jina_api_key is None:
        problems.append("JINA_API_KEY is not set.")
    if settings.fallback_provider == "ollama":
        problems.append(
            "FALLBACK_PROVIDER is ollama, which cannot run on Vercel. Set FALLBACK_PROVIDER=groq."
        )
    if not settings.serverless:
        problems.append(
            "SERVERLESS is not true, so database connections are pooled across requests."
        )
    if settings.embed_provider == "jina" and settings.min_similarity != _JINA_MIN_SIMILARITY:
        problems.append(
            f"MIN_SIMILARITY is {settings.min_similarity}; "
            f"Jina embeddings need {_JINA_MIN_SIMILARITY} for an accurate low-match label."
        )
    if settings.web_search_enabled and settings.tavily_key is None:
        problems.append("TAVILY_API_KEY is not set, so the model cannot search the web.")
    if all(urlsplit(origin).hostname in _LOCAL_HOSTS for origin in settings.cors_origin_list):
        problems.append(
            "CORS_ORIGINS has no deployed frontend URL. Set it to the frontend address."
        )
    return problems


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings instance."""

    return Settings()
