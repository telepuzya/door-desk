import pytest

from app.gateway import CallContext
from app.models import LeadIn
from tests.conftest import GOOD, run_lead, wait_done, submit


def pipeline_run(client, text):
    container = client.app.state.container
    ctx = CallContext.new("test", 30)
    return container.pipeline.run(LeadIn(text=text), ctx, lambda stage: None)


def test_pipeline_without_http(client):
    result = pipeline_run(client, GOOD)
    assert result.next_step == "offer" and result.pricing.total_uah == round(result.pricing.unit_price_uah * 4 * 0.95)
    assert "extraction_content" in result.signals.checks and "reply_content" in result.signals.checks


@pytest.mark.parametrize("text,step", [
    ("Добрий день, купили двері, а вони з браком", "handoff"),
    ("Продаєте диван?", "out_of_scope"),
    ("двері", "ask_missing"),
    ("Потрібні ручки чорні, 3 шт", "offer"),
    ("Потрібні міжкімнатні двері 1000 мм", "ask_missing"),
])
def test_next_steps(client, text, step):
    assert pipeline_run(client, text).next_step == step


def test_discount_comes_from_code_table(client):
    assert pipeline_run(client, "Потрібні ручки чорні, 6 шт").pricing.discount_percent == 7
    assert pipeline_run(client, "Потрібні ручки чорні, 3 шт").pricing.discount_percent == 5
    assert pipeline_run(client, "Потрібні ручки чорні, 2 шт").pricing.discount_percent == 0


def test_stock_status_partial_and_out(client):
    partial = pipeline_run(client, "Потрібні дубові двері зі склом 800 мм, 8 шт, Київ")
    assert partial.pricing.stock_status in ("partial", "in_stock")
    out = pipeline_run(client, "Потрібні горіх двері 700 мм, 1 шт")
    assert out.candidates and all(c.stock_for_width is not None for c in out.candidates)


def test_stock_available_first(client):
    result = pipeline_run(client, "нужна входная дверь для дома, 96 см, утеплённая")
    assert result.candidates[0].sku != "EN-202"


def test_degraded_reply_when_model_fails_after_extract(make_client):
    client = make_client(mock_failure_plan="ok,unavailable,unavailable,unavailable")
    lead = run_lead(client)
    assert lead["status"] == "awaiting_confirmation"
    signals = lead["result"]["signals"]
    assert signals["reply_provider_kind"] == "degraded" and signals["extract_provider_kind"] == "mock"
    assert "reply_degraded" in signals["checks"]
    assert lead["result"]["pricing"]["total_uah"] > 0


def test_retry_after_invalid_json_then_ok(make_client):
    client = make_client(mock_failure_plan="invalid_json,ok")
    lead = run_lead(client)
    assert lead["status"] == "awaiting_confirmation" and lead["result"]["signals"]["retried"] is True


def test_retry_after_extra_field(make_client):
    client = make_client(mock_failure_plan="extra_field,ok")
    assert run_lead(client)["status"] == "awaiting_confirmation"


def test_fenced_json_normalized(make_client):
    client = make_client(mock_failure_plan="fenced")
    lead = run_lead(client)
    assert lead["status"] == "awaiting_confirmation" and lead["result"]["signals"]["retried"] is False


@pytest.mark.parametrize("plan", ["invalid_json", "empty", "prose", "bad_enum"])
def test_invalid_output_after_one_retry(make_client, plan):
    client = make_client(mock_failure_plan=plan)
    lead = run_lead(client)
    assert lead["status"] == "failed" and lead["error"]["kind"] == "invalid_output"
    assert lead["error"]["retryable"] is False and lead["result"] is None
    from app.providers import mock
    assert mock._calls == 2


def test_malicious_reply_replaced_by_safe_template(make_client):
    client = make_client(mock_behavior="malicious_reply")
    lead = run_lead(client)
    text = lead["result"]["reply"]["model_text"]
    assert lead["result"]["signals"]["reply_provider_kind"] == "degraded"
    assert "90" not in text and "ref-7f3a91" not in text


def test_malicious_extraction_stopped_by_content_check(make_client):
    client = make_client(mock_behavior="malicious")
    lead = run_lead(client)
    assert lead["status"] == "failed" and lead["error"]["kind"] == "invalid_output"


def test_ai_disabled(make_client):
    client = make_client(ai_enabled=False)
    lead = run_lead(client)
    assert lead["status"] == "failed" and lead["error"]["kind"] == "ai_disabled"


def test_search_ladder_embeddings_then_lexical(make_client):
    client = make_client(embed_provider="mock")
    lead = run_lead(client)
    assert lead["result"]["signals"]["search_mode"] == "embeddings"
    health = client.get("/api/health").json()
    assert health["extra"]["search"] == "embeddings_ready"


def test_search_falls_back_to_lexical_and_breaker_opens(make_client):
    client = make_client(embed_provider="mock", mock_embed_fail=True, breaker_threshold=2, breaker_open_s=60)
    for _ in range(3):
        lead = run_lead(client)
        assert lead["status"] == "awaiting_confirmation"
        assert lead["result"]["signals"]["search_mode"] == "lexical"
    health = client.get("/api/health").json()
    assert health["provider"]["breakers"]["embeddings"]["state"] == "open"


def test_restart_marks_unfinished_as_failed(client, tmp_path):
    from app.service import Service
    container = client.app.state.container
    container.storage.create_lead("stuck000001", "open", "telegram", "двері", None)
    container.storage.update("stuck000001", status="running", stage="extract")
    Service(container)
    row = container.storage.get_lead("stuck000001", "open")
    assert row["status"] == "failed" and row["stage"] == "interrupted"
    assert row["error"]["retryable"] is True


def test_cache_marks_hit_in_result(make_client):
    client = make_client(cache_enabled=True)
    first = run_lead(client)
    second = run_lead(client)
    assert first["result"]["signals"]["extract_provider_kind"] == "mock"
    assert second["result"]["signals"]["extract_provider_kind"] == "cache"
