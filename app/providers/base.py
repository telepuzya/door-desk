from dataclasses import dataclass, field
from typing import Protocol

RETRYABLE_KINDS = ("timeout", "rate_limit", "unavailable")
AVAILABILITY_KINDS = ("timeout", "rate_limit", "unavailable")


@dataclass
class Request:
    messages: list[dict]
    max_tokens: int
    temperature: float
    stage: str
    schema_name: str = ""
    json_schema: dict | None = None
    template: str = ""
    model: str | None = None
    metadata: dict = field(default_factory=dict)


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated: bool = False


@dataclass
class Result:
    text: str
    provider: str
    model: str
    usage: Usage | None = None
    finish_reason: str | None = None
    elapsed: float = 0.0
    attempts: int = 1
    provider_kind: str = "main"
    cost_usd: float = 0.0
    cached: bool = False


class ProviderError(Exception):
    def __init__(self, kind: str, message: str, *, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.retry_after = retry_after

    @property
    def retryable(self) -> bool:
        return self.kind in RETRYABLE_KINDS


class Provider(Protocol):
    name: str
    model: str

    def complete(self, request: Request, timeout: float) -> Result: ...
