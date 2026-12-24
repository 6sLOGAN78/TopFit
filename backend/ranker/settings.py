"""Typed application settings read from environment variables."""

from datetime import date
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    database_url: str
    session_secret: SecretStr
    cookie_secure: bool = True
    web_origin: str = ""
    public_hostname: str = ""
    embedder: Literal["fastembed", "fake"] = "fastembed"
    embed_model: str = "BAAI/bge-small-en-v1.5"
    # More threads spin between short calls and slow every search on a small server.
    embed_threads: int = 1
    log_level: str = "INFO"
    worker_heartbeat_seconds: float = 30.0
    task_poll_seconds: float = 2.0
    # Serves the worker's Prometheus metrics inside the Docker network. 0 = off.
    worker_metrics_port: int = Field(default=0, ge=0, le=65535)
    task_lease_seconds: int = 1800
    llm_provider: Literal["anthropic", "openrouter", "fake"] = "anthropic"
    anthropic_api_key: SecretStr | None = None
    openrouter_api_key: SecretStr | None = None
    openrouter_model: str = "nvidia/nemotron-3.5-super-vl:free"
    # Agent chat model on OpenRouter; must be a paid slug (chat refuses ":free" models).
    openrouter_agent_model: str = "anthropic/claude-sonnet-5.5"
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    llm_model_fast: str = "claude-haiku-5-5"
    llm_model_agent: str = "claude-sonnet-5-5"
    llm_monthly_budget_usd: float = 5.0
    llm_timeout_seconds: float = 30.0
    jev_enabled: bool = False
    jev_model: str = "typesafe/jev-router"
    jev_reserve_usd: float = 0.001
    # 3 s: Haiku via OpenRouter p95 2.8 s; 1.2 s cancelled 52/53 calls (docs/evals/query-parse.md)
    parse_fallback_timeout_seconds: float = 3.0
    search_projection: bool = True
    # How long search may use an index that jobs have changed since. 0 = never.
    search_index_max_stale_s: int = 300
    rate_limit_enabled: bool = True
    rate_limit_guest_per_hour: int = 60
    rate_limit_user_per_hour: int = 300
    rate_limit_ip_per_hour: int = 300
    rate_limit_job_ip_per_hour: int = 600
    rate_limit_impressions_per_hour: int = 120
    rate_limit_trust_xff: bool = False
    rate_limit_chat_guest_per_day: int = 20
    rate_limit_chat_user_per_day: int = 100
    rate_limit_chat_ip_per_day: int = 200
    # Attempts per 15 minutes, successful ones included.
    rate_limit_login_per_window: int = 10
    rate_limit_login_ip_per_window: int = 30
    rate_limit_login_email_per_window: int = 50
    rate_limit_register_ip_per_hour: int = 10
    # The request schema caps messages at 2,000 characters; this can only lower it.
    chat_max_message_chars: int = Field(default=2000, ge=1, le=2000)
    chat_max_user_messages: int = 50
    adzuna_app_id: SecretStr | None = None
    adzuna_app_key: SecretStr | None = None
    # Off by default: reading new HN comments spends LLM money.
    hn_enabled: bool = False
    admin_token: SecretStr | None = None
    sentry_dsn: SecretStr | None = None
    sentry_environment: str = "development"
    sentry_release: str | None = None
    # Real users are counted from this day. Unset until the site is shared.
    launch_date: date | None = None

    @field_validator("launch_date", mode="before")
    @classmethod
    def _empty_is_unset(cls, value: object) -> object:
        return None if value == "" else value


@lru_cache
def get_settings() -> Settings:
    return Settings()  # pyright: ignore[reportCallIssue]
