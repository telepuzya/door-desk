import json
from pathlib import Path

import httpx
import openai
import pytest
from pydantic import ValidationError

from app.providers.base import ProviderError, Request, Result, Usage
from app.providers.openai_compat import translate
from app.providers.recorded import RecordedProvider, recording_key
from app.settings import Settings
from tests.conftest import make_settings


def sdk_response(status, headers=None):
    return httpx.Response(status, headers=headers or {}, request=httpx.Request("POST", "http://x/v1"))


def test_translate_sdk_exceptions():
    request = httpx.Request("POST", "http://x/v1")
    assert translate(openai.APITimeoutError(request)).kind == "timeout"
    assert translate(openai.APIConnectionError(request=request)).kind == "unavailable"
    rate = translate(openai.RateLimitError("x", response=sdk_response(429, {"retry-after": "7"}), body=None))
    assert rate.kind == "rate_limit" and rate.retry_after == 7.0 and rate.retryable
    assert translate(openai.AuthenticationError("x", response=sdk_response(401), body=None)).kind == "auth"
    assert translate(openai.BadRequestError("x", response=sdk_response(400), body=None)).kind == "bad_request"
    assert translate(openai.InternalServerError("x", response=sdk_response(503), body=None)).kind == "unavailable"
    assert translate(RuntimeError("секрет AIza123")).kind == "unavailable"
    assert "AIza" not in translate(RuntimeError("секрет AIza123")).message


def make_request(text="a"):
    return Request(messages=[{"role": "user", "content": text}], max_tokens=10, temperature=0.0, stage="extract",
                   schema_name="S@1", template="extract/v1")


class Inner:
    name = "openai"

    def __init__(self):
        self.calls = 0

    def complete(self, request, timeout):
        self.calls += 1
        return Result(text='{"a": 1} AIzaSyABCDEFGHIJKLMNOPQR', provider="openai", model="m-real",
                      usage=Usage(10, 5), provider_kind="main")


def test_recorded_replay_missing_is_controlled_error(tmp_path):
    provider = RecordedProvider(make_settings(tmp_path, recordings_dir=str(tmp_path / "rec")))
    with pytest.raises(ProviderError) as info:
        provider.complete(make_request(), 5)
    assert info.value.kind == "bad_request"


def test_recorded_record_then_replay_without_network(tmp_path):
    directory = str(tmp_path / "rec")
    inner = Inner()
    recorder = RecordedProvider(make_settings(tmp_path, recordings_dir=directory, record_mode="record"), inner=inner)
    first = recorder.complete(make_request("x"), 5)
    saved = list(Path(directory).rglob("*.json"))
    assert len(saved) == 1 and inner.calls == 1
    content = saved[0].read_text(encoding="utf-8")
    assert "AIzaSy" not in content and "***" in content
    replayer = RecordedProvider(make_settings(tmp_path, recordings_dir=directory, record_mode="replay"))
    second = replayer.complete(make_request("x"), 5)
    assert second.provider_kind == "recorded" and second.usage.prompt_tokens == 10 and inner.calls == 1
    assert first.text.startswith('{"a"')
    with pytest.raises(ProviderError):
        replayer.complete(make_request("changed"), 5)


def test_recording_key_depends_on_model_and_messages():
    base = recording_key(make_request("a"), "m1")
    assert base == recording_key(make_request("a"), "m1")
    assert base != recording_key(make_request("b"), "m1")
    assert base != recording_key(make_request("a"), "m2")


def test_openai_requires_key():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, llm_provider="openai")
    assert Settings(_env_file=None, llm_provider="openai", llm_api_key="k").llm_provider == "openai"


def test_embeddings_openai_requires_key():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, embed_provider="openai")


def test_production_requires_demo_token():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, app_env="production")
    assert Settings(_env_file=None, app_env="production", demo_token="t")


def test_bad_values_stop_startup():
    for bad in ({"llm_provider": "gpt"}, {"llm_max_attempts": 0}, {"llm_attempt_timeout_s": 0}, {"budget_daily_usd": -1}):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, **bad)


def test_env_example_matches_settings_and_has_no_secrets():
    lines = [l for l in Path(".env.example").read_text(encoding="utf-8").splitlines() if l.strip()]
    keys = {}
    for line in lines:
        assert not line.lstrip().startswith("#")
        key, _, value = line.partition("=")
        keys[key.strip().lower()] = value.strip()
    assert set(keys) <= set(Settings.model_fields)
    assert keys["llm_api_key"] == "" and keys.get("demo_token", "") == ""
    assert keys["llm_provider"] == "mock"
    for value in keys.values():
        assert not value.startswith(("AIza", "AQ.", "sk-", "ghp_"))


def test_env_example_loads_as_is():
    settings = Settings(_env_file=".env.example")
    assert settings.llm_provider == "mock" and settings.docs_on is True
    assert settings.llm_api_key.get_secret_value() == ""


def test_settings_secret_not_in_repr():
    s = Settings(_env_file=None, llm_api_key="AQ.verysecret123456", demo_token="tok123456")
    assert "verysecret" not in repr(s) and "tok123456" not in repr(s) and "verysecret" not in str(s.model_dump())


def test_requirements_pinned():
    for name in ("requirements.txt", "requirements-dev.txt"):
        for line in Path(name).read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.startswith("-r"):
                assert "==" in line, line


@pytest.mark.live
def test_live_provider_round_trip():
    from app.container import Container
    from app.gateway import CallContext
    from app.models import LeadIn
    settings = Settings()
    container = Container(settings)
    result = container.pipeline.run(LeadIn(text="Потрібні білі двері 800 мм, Київ"), CallContext.new("live", 60), lambda s: None)
    assert result.extraction.width_mm == 800
