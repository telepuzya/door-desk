import random
import threading
import time
from dataclasses import dataclass, field

from .breaker import BreakerRegistry
from .budget import Budget
from .cache import TTLCache, make_key
from .errors import PROVIDER_KIND_MAP, AppError
from .providers.base import AVAILABILITY_KINDS, ProviderError, Request, Result
from .telemetry import log_event


@dataclass
class Target:
    label: str
    provider: object
    kind: str
    model: str


@dataclass
class CallContext:
    owner: str
    deadline: float
    abort: threading.Event = field(default_factory=threading.Event)
    bypass_cache: bool = False
    calls: int = 0
    lead_id: str = ""

    @classmethod
    def new(cls, owner: str, total_s: float, abort: threading.Event | None = None, bypass_cache: bool = False,
            lead_id: str = "") -> "CallContext":
        return cls(owner=owner, deadline=time.monotonic() + total_s, abort=abort or threading.Event(),
                   bypass_cache=bypass_cache, lead_id=lead_id)

    def remaining(self) -> float:
        return self.deadline - time.monotonic()


def to_app_error(error: ProviderError) -> AppError:
    retry_after = error.retry_after
    return AppError(PROVIDER_KIND_MAP.get(error.kind, "provider_unavailable"), retry_after=retry_after)


class Gateway:
    def __init__(self, settings, targets: list[Target], budget: Budget, breakers: BreakerRegistry) -> None:
        self.settings = settings
        self.targets = targets
        self.budget = budget
        self.breakers = breakers
        self.cache = TTLCache(settings.cache_ttl_s, settings.cache_max_entries) if settings.cache_enabled else None
        self._semaphore = threading.BoundedSemaphore(max(1, settings.llm_max_concurrent))
        self.embedder = None

    @property
    def primary(self) -> Target:
        return self.targets[0]

    def _cost(self, result: Result) -> float:
        if result.usage is None or result.provider == "mock":
            return 0.0
        s = self.settings
        return (result.usage.prompt_tokens * s.price_input_per_1m + result.usage.completion_tokens * s.price_output_per_1m) / 1_000_000

    def _backoff(self, attempt: int, retry_after: float | None) -> float:
        s = self.settings
        base = min(s.llm_backoff_max_s, s.llm_backoff_base_s * (2 ** (attempt - 1)))
        wait = base * (0.5 + random.random() / 2)
        if retry_after:
            wait = max(wait, retry_after)
        return wait

    def call(self, request: Request, ctx: CallContext) -> Result:
        s = self.settings
        if not s.ai_enabled:
            raise AppError("ai_disabled")
        if ctx.abort.is_set():
            raise AppError("cancelled")
        if ctx.calls >= s.llm_max_calls_per_request:
            raise AppError("provider_unavailable", "Перевищено ліміт звертань до моделі на один запит.")

        key = None
        if self.cache is not None and request.temperature <= 0.5:
            key = make_key(model=self.primary.model, template=request.template, schema=request.schema_name,
                           messages=request.messages, temperature=request.temperature,
                           max_tokens=request.max_tokens, owner=ctx.owner)
            if not ctx.bypass_cache:
                hit = self.cache.get(key)
                if hit is not None:
                    log_event("model_call", stage=request.stage, provider=hit.provider, model=hit.model,
                              template=request.template, schema=request.schema_name, attempt=0, duration_ms=0,
                              status="ok", cached=True, provider_kind="cache", lead_id=ctx.lead_id)
                    return Result(text=hit.text, provider=hit.provider, model=hit.model, usage=hit.usage,
                                  finish_reason=hit.finish_reason, attempts=0, provider_kind="cache", cached=True)

        self.budget.check()
        last: ProviderError | None = None
        for target in self.targets:
            breaker = self.breakers.get(target.label)
            if not breaker.allow():
                log_event("breaker_skip", "WARNING", stage=request.stage, target=target.label, breaker="open")
                last = ProviderError("unavailable", "запобіжник розімкнений")
                continue
            for attempt in range(1, s.llm_max_attempts + 1):
                remaining = ctx.remaining()
                if remaining < 0.2:
                    last = ProviderError("timeout", "дедлайн запиту вичерпано")
                    break
                if ctx.abort.is_set():
                    raise AppError("cancelled")
                if ctx.calls >= s.llm_max_calls_per_request:
                    raise AppError("provider_unavailable", "Перевищено ліміт звертань до моделі на один запит.")
                waited = time.monotonic()
                if not self._semaphore.acquire(timeout=max(0.01, min(s.llm_queue_wait_s, remaining))):
                    last = ProviderError("rate_limit", "черга звертань переповнена")
                    log_event("model_call", "WARNING", stage=request.stage, target=target.label, attempt=attempt,
                              status="error", kind="queue_full")
                    break
                wait_ms = int((time.monotonic() - waited) * 1000)
                ctx.calls += 1
                started = time.monotonic()
                call_request = Request(**{**request.__dict__, "model": target.model})
                try:
                    result = target.provider.complete(call_request, timeout=min(s.llm_attempt_timeout_s, ctx.remaining()))
                except ProviderError as exc:
                    last = exc
                    if exc.kind in AVAILABILITY_KINDS:
                        breaker.failure()
                    log_event("model_call", "WARNING", stage=request.stage, provider=target.provider.name,
                              model=target.model, template=request.template, schema=request.schema_name,
                              attempt=attempt, duration_ms=int((time.monotonic() - started) * 1000), status="error",
                              kind=exc.kind, retryable=exc.retryable, breaker=breaker.state, target=target.label,
                              wait_ms=wait_ms, lead_id=ctx.lead_id)
                    if not exc.retryable:
                        raise to_app_error(exc) from None
                    pause = self._backoff(attempt, exc.retry_after)
                    if attempt >= s.llm_max_attempts or pause >= ctx.remaining() - 0.2:
                        break
                    if ctx.abort.wait(pause):
                        raise AppError("cancelled") from None
                    continue
                finally:
                    self._semaphore.release()
                breaker.success()
                result.attempts = attempt
                result.provider_kind = target.kind if result.provider_kind in ("main", "") else result.provider_kind
                if target.kind == "fallback":
                    result.provider_kind = "fallback"
                result.cost_usd = self._cost(result)
                self.budget.add(result.cost_usd)
                log_event("model_call", stage=request.stage, provider=result.provider, model=result.model,
                          template=request.template, schema=request.schema_name, attempt=attempt,
                          duration_ms=int((time.monotonic() - started) * 1000), status="ok", cached=False,
                          provider_kind=result.provider_kind, tokens_in=result.usage.prompt_tokens if result.usage else None,
                          tokens_out=result.usage.completion_tokens if result.usage else None,
                          cost_usd=round(result.cost_usd, 6), usage_estimated=bool(result.usage and result.usage.estimated),
                          breaker=breaker.state, target=target.label, wait_ms=wait_ms, lead_id=ctx.lead_id)
                if key is not None:
                    self.cache.set(key, result)
                return result
        raise to_app_error(last or ProviderError("unavailable", "немає доступних цілей"))

    def embed(self, texts: list[str], ctx: CallContext) -> list[list[float]]:
        if self.embedder is None:
            raise ProviderError("unavailable", "ембедінги не налаштовано")
        breaker = self.breakers.get("embeddings")
        if not breaker.allow():
            log_event("breaker_skip", "WARNING", stage="embed", target="embeddings", breaker="open")
            raise ProviderError("unavailable", "запобіжник ембедінгів розімкнений")
        timeout = min(self.settings.embed_timeout_s, max(0.2, ctx.remaining()))
        started = time.monotonic()
        try:
            vectors = self.embedder.embed(texts, timeout)
        except ProviderError as exc:
            if exc.kind in AVAILABILITY_KINDS:
                breaker.failure()
            log_event("model_call", "WARNING", stage="embed", provider=self.embedder.name, attempt=1,
                      duration_ms=int((time.monotonic() - started) * 1000), status="error", kind=exc.kind,
                      breaker=breaker.state, target="embeddings", lead_id=ctx.lead_id)
            raise
        breaker.success()
        log_event("model_call", stage="embed", provider=self.embedder.name, attempt=1,
                  duration_ms=int((time.monotonic() - started) * 1000), status="ok", breaker=breaker.state,
                  target="embeddings", lead_id=ctx.lead_id)
        return vectors
