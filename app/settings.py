import os
import subprocess
from typing import Literal

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: Literal["development", "production", "test"] = "development"
    app_version: str = ""
    ai_enabled: bool = True
    demo_token: SecretStr = SecretStr("")
    cors_origins: str = ""
    docs_enabled: bool | None = None
    jobs_workers: int = 2

    data_dir: str = "state"
    db_path: str = ""
    log_file: str = "logs/app.jsonl"
    log_level: str = "INFO"
    log_stdout: bool = True

    llm_provider: Literal["mock", "openai", "recorded"] = "mock"
    llm_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    llm_api_key: SecretStr = SecretStr("")
    llm_model: str = "gemini-3.8-flash"
    llm_fallback_model: str = ""
    llm_structured: Literal["json_schema", "json_object"] = "json_schema"

    llm_connect_timeout_s: float = 5.0
    llm_attempt_timeout_s: float = 20.0
    llm_total_deadline_s: float = 45.0
    llm_max_attempts: int = 3
    llm_backoff_base_s: float = 0.5
    llm_backoff_max_s: float = 8.0
    llm_max_concurrent: int = 2
    llm_queue_wait_s: float = 10.0
    llm_max_calls_per_request: int = 6

    embed_provider: Literal["lexical", "mock", "openai"] = "lexical"
    embed_model: str = "gemini-embedding-001"
    embed_timeout_s: float = 8.0

    breaker_threshold: int = 4
    breaker_window_s: float = 60.0
    breaker_open_s: float = 30.0

    rate_limit_per_minute: int = 10
    budget_daily_usd: float = 1.0
    budget_utc_offset_hours: int = 3
    price_input_per_1m: float = 0.30
    price_output_per_1m: float = 2.50
    token_chars_estimate: int = 3

    cache_enabled: bool = True
    cache_ttl_s: float = 3600.0
    cache_max_entries: int = 300

    record_mode: Literal["replay", "record", "passthrough"] = "replay"
    recordings_dir: str = "tests/recordings"

    mock_delay_ms: int = 0
    mock_failure_rate: float = 0.0
    mock_failure_kind: str = "unavailable"
    mock_failure_plan: str = ""
    mock_retry_after_s: float = 2.0
    mock_behavior: Literal["normal", "malicious", "malicious_reply"] = "normal"
    mock_embed_fail: bool = False

    @field_validator("docs_enabled", mode="before")
    @classmethod
    def empty_docs_flag(cls, value):
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @model_validator(mode="after")
    def check(self) -> "Settings":
        problems = []
        if self.llm_provider == "openai" and not self.llm_api_key.get_secret_value():
            problems.append("LLM_API_KEY потрібен, коли LLM_PROVIDER=openai")
        if self.embed_provider == "openai" and not self.llm_api_key.get_secret_value():
            problems.append("LLM_API_KEY потрібен, коли EMBED_PROVIDER=openai")
        if self.app_env == "production" and not self.demo_token.get_secret_value():
            problems.append("DEMO_TOKEN обовʼязковий у production")
        if self.llm_max_attempts < 1:
            problems.append("LLM_MAX_ATTEMPTS має бути не менше 1")
        if self.llm_total_deadline_s <= 0 or self.llm_attempt_timeout_s <= 0:
            problems.append("таймаути мають бути додатними")
        if self.budget_daily_usd < 0:
            problems.append("BUDGET_DAILY_USD не може бути відʼємним")
        if problems:
            raise ValueError("; ".join(problems))
        return self

    @property
    def docs_on(self) -> bool:
        if self.docs_enabled is None:
            return self.app_env != "production"
        return self.docs_enabled

    @property
    def database_path(self) -> str:
        return self.db_path or f"{self.data_dir}/app.db"

    @property
    def mode(self) -> str:
        return self.llm_provider

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def failure_plan(self) -> list[str]:
        return [p.strip() for p in self.mock_failure_plan.split(",") if p.strip()]

    def resolved_version(self) -> str:
        if self.app_version:
            return self.app_version
        platform_commit = os.environ.get("RENDER_GIT_COMMIT") or os.environ.get("SPACE_COMMIT") or ""
        if platform_commit:
            return platform_commit[:7]
        try:
            out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=2)
            if out.returncode == 0 and out.stdout.strip():
                return out.stdout.strip()
        except Exception:
            pass
        return "dev"


def load_settings(**overrides) -> Settings:
    return Settings(**overrides)
