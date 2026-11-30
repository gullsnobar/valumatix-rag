"""Centralize application settings. Deployment secrets come from the environment or .env."""

import os
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Final, Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import uuid4

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PUBLIC_OWNER_ID: Final = "public"
# libpq options that asyncpg rejects as unknown connection arguments.
_LIBPQ_ONLY_PARAMETERS: Final = frozenset({"sslmode", "channel_binding"})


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

    llm_provider: str = "groq"
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_api_key: SecretStr
    llm_model: str = "openai/gpt-oss-20b"
    judge_model: str = "qwen/qwen3.8-27b"
    guard_model: str = "meta-llama/llama-prompt-guard-2-86m"
    llm_max_tokens: int = 400
    jwt_secret: SecretStr
    jwt_algorithm: Literal["HS256"] = "HS256"
    jwt_expire_minutes: int = Field(default=720, gt=0)

    chunk_strategy: Literal["fixed", "structure"] = "structure"
    chunk_size_words: int = 120
    chunk_overlap_words: int = 25
    chunk_max_words: int = 200
    top_k: int = 4
    retrieval_mode: Literal["dense", "hybrid"] = "hybrid"
    candidate_k: int = Field(default=20, gt=0)
    rrf_k: int = Field(default=60, ge=0)
    min_similarity: float = Field(default=0.45, ge=-1, le=1)
    max_question_chars: int = Field(default=1000, gt=0)
    llm_temperature: float = 0.1
    rate_limit_ask: str = "20/minute"
    rate_limit_upload: str = "30/minute"
    rate_limit_login: str = "10/minute"
    # Signup hashes with bcrypt and samples spend embedding tokens, so both are throttled.
    rate_limit_signup: str = "5/minute;20/hour"
    rate_limit_samples: str = "3/minute;10/hour"
    # Vercel overwrites X-Forwarded-For with the caller's address, so trust it only there.
    trust_forwarded_for: bool = Field(default_factory=lambda: os.environ.get("VERCEL") == "1")
    # Groq free tier. Set actual prices for paid tiers.
    cost_per_million_input_tokens: float = Field(default=0.0, ge=0)
    cost_per_million_output_tokens: float = Field(default=0.0, ge=0)
    max_upload_mb: int = 10
    http_timeout_seconds: float = 30.0
    http_max_retries: int = 3
    database_timeout_seconds: float = Field(default=30.0, gt=0)
    # Comma-separated browser origins, for example the local and deployed frontends.
    cors_origins: str = "http://localhost:5173"

    @property
    def max_upload_bytes(self) -> int:
        """Return the configured upload limit in bytes."""

        return self.max_upload_mb * 1024 * 1024

    @property
    def cors_origin_list(self) -> list[str]:
        """Split the configured origins, ignoring blanks and trailing slashes."""

        return [
            origin.strip().rstrip("/") for origin in self.cors_origins.split(",") if origin.strip()
        ]

    @property
    def database(self) -> DatabaseTarget:
        """Return the normalized database URL and its driver arguments."""

        return parse_database_url(self.database_url)


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings instance."""

    return Settings()
