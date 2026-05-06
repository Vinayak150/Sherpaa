"""Application configuration from environment — no hardcoded secrets."""

from __future__ import annotations

import time
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_DIR = Path(__file__).resolve().parent.parent
_REPO_ROOT = _BACKEND_DIR.parent
_ENV_FILES = (str(_REPO_ROOT / ".env"), str(_BACKEND_DIR / ".env"), ".env")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILES,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    oracle_user: str = Field(default="", validation_alias="ORACLE_USER")
    oracle_password: str = Field(default="", validation_alias="ORACLE_PASSWORD")
    oracle_dsn: str = Field(default="", validation_alias="ORACLE_DSN")
    oracle_wallet_dir: str | None = Field(default=None, validation_alias="ORACLE_WALLET_DIR")
    oracle_wallet_password: str | None = Field(
        default=None, validation_alias="ORACLE_WALLET_PASSWORD"
    )
    oracle_strict_search_indexes: bool = Field(
        default=False, validation_alias="ORACLE_STRICT_SEARCH_INDEXES"
    )
    oracle_readiness_require_indexes: bool = Field(
        default=False, validation_alias="ORACLE_READINESS_REQUIRE_INDEXES"
    )
    oracle_connect_max_attempts: int = Field(
        default=5, validation_alias="ORACLE_CONNECT_MAX_ATTEMPTS"
    )
    oracle_connect_backoff_max_seconds: float = Field(
        default=8.0, validation_alias="ORACLE_CONNECT_BACKOFF_MAX_SECONDS"
    )

    embedding_model: str = Field(
        default="nomic-ai/CodeRankEmbed", validation_alias="EMBEDDING_MODEL"
    )
    embedding_device: str = Field(default="cpu", validation_alias="EMBEDDING_DEVICE")
    embedding_dimension: int = Field(default=768, validation_alias="EMBEDDING_DIMENSION")

    llm_provider: Literal["openai"] = Field(default="openai", validation_alias="LLM_PROVIDER")
    openai_api_key: str = Field(default="", validation_alias="OPENAI_API_KEY")
    openai_api_base: str | None = Field(default=None, validation_alias="OPENAI_API_BASE")
    llm_model: str = Field(default="gpt-4o-mini", validation_alias="LLM_MODEL")
    llm_temperature: float = Field(default=0.1, validation_alias="LLM_TEMPERATURE")

    local_mode: bool = Field(default=False, validation_alias="LOCAL_MODE")

    cors_origins: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173",
        validation_alias="CORS_ORIGINS",
    )
    api_host: str = Field(default="0.0.0.0", validation_alias="API_HOST")
    api_port: int = Field(default=8000, validation_alias="API_PORT")
    rate_limit_default: str = Field(default="200/minute", validation_alias="RATE_LIMIT_DEFAULT")

    ingestion_max_file_bytes: int = Field(
        default=2_097_152, validation_alias="INGESTION_MAX_FILE_BYTES"
    )
    ingestion_batch_embed: int = Field(default=32, validation_alias="INGESTION_BATCH_EMBED")
    ingestion_checkpoint_every_n_files: int = Field(
        default=3, validation_alias="INGESTION_CHECKPOINT_EVERY_N_FILES"
    )

    agent_max_iterations: int = Field(default=10, validation_alias="AGENT_MAX_ITERATIONS")
    agent_max_tool_calls: int = Field(default=32, validation_alias="AGENT_MAX_TOOL_CALLS")

    retrieval_vector_top_k: int = Field(default=12, validation_alias="RETRIEVAL_VECTOR_TOP_K")
    retrieval_text_top_k: int = Field(default=12, validation_alias="RETRIEVAL_TEXT_TOP_K")
    retrieval_min_similarity: float = Field(
        default=0.25, validation_alias="RETRIEVAL_MIN_SIMILARITY"
    )
    retrieval_merge_top_n: int = Field(default=20, validation_alias="RETRIEVAL_MERGE_TOP_N")
    retrieval_rrf_k: int = Field(default=60, validation_alias="RETRIEVAL_RRF_K")
    retrieval_explain_slow_ms: int = Field(
        default=500, validation_alias="RETRIEVAL_EXPLAIN_SLOW_MS"
    )
    retrieval_exact_identifier_boost: float = Field(
        default=3.0, validation_alias="RETRIEVAL_EXACT_IDENTIFIER_BOOST"
    )

    episodic_max_entries: int = Field(default=500, validation_alias="EPISODIC_MAX_ENTRIES")
    episodic_retention_days: int = Field(default=90, validation_alias="EPISODIC_RETENTION_DAYS")

    log_level: str = Field(default="INFO", validation_alias="LOG_LEVEL")
    log_json: bool = Field(default=False, validation_alias="LOG_JSON")
    app_expose_error_detail: bool = Field(default=False, validation_alias="APP_EXPOSE_ERROR_DETAIL")

    data_dir: str = Field(default="./data", validation_alias="DATA_DIR")

    @field_validator("cors_origins", mode="before")
    @classmethod
    def split_origins(cls, v: object) -> object:
        return v

    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def oracle_configured(self) -> bool:
        return bool(self.oracle_user and self.oracle_password and self.oracle_dsn)

    def llm_configured(self) -> bool:
        return bool(self.openai_api_key.strip()) and not self.local_mode


@lru_cache
def get_settings() -> Settings:
    return Settings()


def clear_settings_cache() -> None:
    get_settings.cache_clear()


def sleep_backoff(attempt: int, cap: float) -> None:
    delay = min(0.15 * (2**attempt), cap)
    if delay > 0:
        time.sleep(delay)
