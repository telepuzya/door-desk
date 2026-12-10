import threading
import time

import pytest

from app.breaker import BreakerRegistry
from app.budget import Budget
from app.errors import AppError
from app.gateway import CallContext, Gateway, Target
from app.providers.base import ProviderError, Request, Result, Usage
from app.ratelimit import RateLimiter
from app.storage import Storage
from tests.conftest import make_settings


class Scripted:
    name = "openai"

    def __init__(self, outcomes, model="m1"):
        self.outcomes = list(outcomes)
        self.model = model
        self.calls = 0

    def complete(self, request, timeout):
        self.calls += 1
        outcome = self.outcomes[min(self.calls - 1, len(self.outcomes) - 1)]
        if isinstance(outcome, ProviderError):
            raise outcome
        return Result(text=outcome, provider=self.name, model=self.model, usage=Usage(1000, 500), provider_kind="main")


def build(tmp_path, outcomes, fallback_outcomes=None, **overrides):
    settings = make_settings(tmp_path, **overrides)
    storage = Storage(settings.database_path)
    budget = Budget(storage, settings.budget_daily_usd, 0)
    primary = Scripted(outcomes)
    targets = [Target("main", primary, "main", "m1")]
    fallback = None
    if fallback_outcomes is not None:
        fallback = Scripted(fallback_outcomes, "m2")
        targets.append(Target("fallback", fallback, "fallback", "m2"))
    gateway = Gateway(settings, targets, budget, BreakerRegistry(settings))
    return gateway, primary, fallback, budget


def req(text="a", temperature=0.0):
    return Request(messages=[{"role": "user", "content": text}], max_tokens=50, temperature=temperature,
                   stage="extract", schema_name="S@1", template="extract/v1")


def ctx(total=10.0, owner="o", **kw):
    return CallContext.new(owner, total, **kw)


def test_retries_only_transient_errors(tmp_path):
    gateway, primary, _, _ = build(tmp_path, [ProviderError("unavailable", "x"), ProviderError("timeout", "x"), "ok"])
    result = gateway.call(req(), ctx())
    assert result.text == "ok" and result.attempts == 3 and primary.calls == 3


@pytest.mark.parametrize("kind,app_kind", [("auth", "provider_auth"), ("bad_request", "provider_rejected")])
def test_non_retryable_called_once(tmp_path, kind, app_kind):
    gateway, primary, _, _ = build(tmp_path, [ProviderError(kind, "x")])
    with pytest.raises(AppError) as info:
        gateway.call(req(), ctx())
    assert info.value.kind == app_kind and primary.calls == 1


def test_max_attempts_respected(tmp_path):
    gateway, primary, _, _ = build(tmp_path, [ProviderError("timeout", "x")], llm_max_attempts=3)
    with pytest.raises(AppError) as info:
        gateway.call(req(), ctx())
    assert primary.calls == 3 and info.value.kind == "provider_timeout"


def test_total_calls_cap_per_request(tmp_path):
    gateway, primary, _, _ = build(tmp_path, [ProviderError("unavailable", "x")], llm_max_attempts=5,
                                   llm_max_calls_per_request=2, breaker_threshold=99)
    context = ctx()
    with pytest.raises(AppError):
        gateway.call(req(), context)
    assert primary.calls == 2


def test_rate_limit_retry_after_respected_or_given_up(tmp_path):
    gateway, primary, _, _ = build(tmp_path, [ProviderError("rate_limit", "x", retry_after=30)])
    started = time.monotonic()
    with pytest.raises(AppError) as info:
        gateway.call(req(), ctx(total=2.0))
    assert time.monotonic() - started < 1.5
    assert info.value.kind == "provider_busy" and info.value.retry_after == 30 and primary.calls == 1


def test_deadline_shared(tmp_path):
    gateway, primary, _, _ = build(tmp_path, [ProviderError("timeout", "x")])
    context = ctx(total=0.05)
    time.sleep(0.06)
    with pytest.raises(AppError) as info:
        gateway.call(req(), context)
    assert info.value.kind == "provider_timeout" and primary.calls == 0


def test_breaker_opens_and_blocks_calls(tmp_path):
    gateway, primary, _, _ = build(tmp_path, [ProviderError("unavailable", "x")], breaker_threshold=3,
                                   llm_max_attempts=1, breaker_open_s=60)
    for _ in range(3):
        with pytest.raises(AppError):
            gateway.call(req(), ctx())
    assert gateway.breakers.get("main").state == "open"
    before = primary.calls
    with pytest.raises(AppError) as info:
        gateway.call(req(), ctx())
    assert primary.calls == before and info.value.kind == "provider_unavailable"


def test_breaker_half_open_recovers(tmp_path):
    gateway, primary, _, _ = build(tmp_path, [ProviderError("unavailable", "x"), ProviderError("unavailable", "x"), "ok"],
                                   breaker_threshold=2, llm_max_attempts=1, breaker_open_s=0.05)
    for _ in range(2):
        with pytest.raises(AppError):
            gateway.call(req(), ctx())
    assert gateway.breakers.get("main").state == "open"
    time.sleep(0.08)
    assert gateway.call(req(), ctx()).text == "ok"
    assert gateway.breakers.get("main").state == "closed"


def test_breaker_ignores_request_errors(tmp_path):
    gateway, _, _, _ = build(tmp_path, [ProviderError("auth", "x")], breaker_threshold=2, llm_max_attempts=1)
    for _ in range(6):
        with pytest.raises(AppError):
            gateway.call(req(), ctx())
    assert gateway.breakers.get("main").state == "closed"


def test_fallback_used_and_marked(tmp_path):
    gateway, primary, fallback, _ = build(tmp_path, [ProviderError("unavailable", "x")], ["from-fallback"],
                                          llm_max_attempts=2)
    result = gateway.call(req(), ctx())
    assert result.text == "from-fallback" and result.provider_kind == "fallback" and fallback.calls == 1


def test_budget_blocks_after_limit(tmp_path):
    gateway, primary, _, budget = build(tmp_path, ["ok"], budget_daily_usd=0.001, cache_enabled=False)
    gateway.call(req("1"), ctx())
    assert budget.spent() > 0
    with pytest.raises(AppError) as info:
        gateway.call(req("2"), ctx())
    assert info.value.kind == "budget" and info.value.retry_after > 0 and primary.calls == 1


def test_cache_hit_owner_isolation_bypass(tmp_path):
    gateway, primary, _, _ = build(tmp_path, ["ok"], cache_enabled=True)
    first = gateway.call(req("same"), ctx(owner="a"))
    second = gateway.call(req("same"), ctx(owner="a"))
    assert second.cached and second.provider_kind == "cache" and primary.calls == 1
    gateway.call(req("same"), ctx(owner="b"))
    assert primary.calls == 2
    gateway.call(req("same"), ctx(owner="a", bypass_cache=True))
    assert primary.calls == 3
    assert not first.cached


def test_cache_key_depends_on_template_and_messages(tmp_path):
    gateway, primary, _, _ = build(tmp_path, ["ok"], cache_enabled=True)
    gateway.call(req("one"), ctx())
    gateway.call(req("two"), ctx())
    other = req("one")
    other.template = "extract/v2"
    gateway.call(other, ctx())
    assert primary.calls == 3


def test_errors_are_not_cached(tmp_path):
    gateway, primary, _, _ = build(tmp_path, [ProviderError("auth", "x"), "ok"], cache_enabled=True)
    with pytest.raises(AppError):
        gateway.call(req(), ctx())
    assert gateway.call(req(), ctx()).text == "ok" and primary.calls == 2


def test_abort_during_backoff(tmp_path):
    gateway, _, _, _ = build(tmp_path, [ProviderError("unavailable", "x")], llm_backoff_base_s=2, llm_backoff_max_s=2)
    context = ctx(total=20)
    threading.Timer(0.1, context.abort.set).start()
    started = time.monotonic()
    with pytest.raises(AppError) as info:
        gateway.call(req(), context)
    assert info.value.kind == "cancelled" and time.monotonic() - started < 1.5


def test_ai_disabled_blocks_before_provider(tmp_path):
    gateway, primary, _, _ = build(tmp_path, ["ok"], ai_enabled=False)
    with pytest.raises(AppError) as info:
        gateway.call(req(), ctx())
    assert info.value.kind == "ai_disabled" and primary.calls == 0


def test_rate_limiter_window():
    limiter = RateLimiter(2, window_s=60)
    assert limiter.check("k") is None and limiter.check("k") is None
    wait = limiter.check("k")
    assert wait is not None and wait > 0
    assert limiter.check("other") is None


def test_rate_limit_via_api(make_client):
    client = make_client(rate_limit_per_minute=2)
    for _ in range(2):
        assert client.post("/api/leads", json={"text": "двері"}).status_code == 202
    response = client.post("/api/leads", json={"text": "двері"})
    assert response.status_code == 429
    assert response.json()["error"]["kind"] == "rate_limited" and response.json()["error"]["retryable"] is True
    assert int(response.headers["Retry-After"]) >= 1
